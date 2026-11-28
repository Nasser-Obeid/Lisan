"""JobRunner: processes the video queue in a background QThread.

Threading model
---------------
* ``JobRunner.run()`` executes in the worker thread. It never touches widgets.
* Engine progress arrives through ``progress.CallbackReporter``; its callback only *emits Qt
  signals*. The JobRunner object itself lives in the GUI thread, and MainWindow connects the
  signals to its own methods with an explicit QueuedConnection, so every slot runs on the GUI
  thread.
* For the transcript review, the worker emits ``review_requested`` and blocks on a
  ``threading.Event`` (polling the cancel token) until the GUI calls ``submit_review``.
* ``cancel()`` may be called from the GUI thread at any time: it trips the CancelToken (which
  kills running engine subprocesses) and wakes a pending review wait.
"""
from __future__ import annotations

import copy
import threading
import traceback
from typing import Any, Optional

from PySide6.QtCore import QThread, Signal

from ..config import JobConfig, resolve_output_dir
from ..progress import CallbackReporter, CancelToken, Cancelled
from . import logic


def _is_translator_fatal(e: BaseException) -> bool:
    """TranslatorFatalError raised here, or inside a worker subprocess (then a WorkerError
    whose message starts with the original exception's class name)."""
    try:
        from ..translate.base import TranslatorFatalError
        if isinstance(e, TranslatorFatalError):
            return True
    except Exception:  # noqa: BLE001
        pass
    return str(getattr(e, "message", "") or e).startswith("TranslatorFatalError")


class JobRunner(QThread):
    # index, path
    video_started = Signal(int, str)
    # index, kind ("stage" | "progress" | "log" | "phase"), payload dict
    video_event = Signal(int, str, object)
    # index, info dict (see _process)
    video_finished = Signal(int, object)
    # index, Transcript
    review_requested = Signal(int, object)
    # list of info dicts
    queue_finished = Signal(object)

    def __init__(self, videos: list[str], cfg: JobConfig) -> None:
        super().__init__(None)
        self._videos = list(videos)
        self._lock = threading.Lock()
        self._cfg_dict = cfg.to_dict()
        self.cancel_token = CancelToken()
        self._review_event = threading.Event()
        self._review_result: Optional[Any] = None
        self._results: list[dict] = []

    # ------------------------------------------------------------------ GUI-thread API
    def add_video(self, path: str) -> int:
        """Append a video to the running queue (thread-safe). Returns its index."""
        with self._lock:
            self._videos.append(path)
            return len(self._videos) - 1

    def remove_pending(self, path: str, current_index: int) -> bool:
        """Drop a not-yet-started video. Returns True if it was removed."""
        with self._lock:
            for i in range(len(self._videos) - 1, current_index, -1):
                if self._videos[i] == path:
                    self._videos.pop(i)
                    return True
        return False

    def videos(self) -> list[str]:
        with self._lock:
            return list(self._videos)

    def total(self) -> int:
        with self._lock:
            return len(self._videos)

    def cancel(self) -> None:
        self.cancel_token.cancel()
        self._review_event.set()

    def submit_review(self, transcript: Optional[Any]) -> None:
        """Called by the GUI when the review dialog closes. ``None`` cancels the job."""
        self._review_result = transcript
        self._review_event.set()

    # ------------------------------------------------------------------ worker thread
    def run(self) -> None:  # noqa: D401 - Qt override
        i = 0
        try:
            while True:
                with self._lock:
                    if i >= len(self._videos):
                        break
                    video = self._videos[i]
                if self.cancel_token.cancelled:
                    break
                self.video_started.emit(i, video)
                info = self._process(i, video)
                self._results.append(info)
                self.video_finished.emit(i, info)
                if info["status"] == logic.STATUS_CANCELLED:
                    break
                i += 1
        except BaseException:  # pragma: no cover - last resort, keep the GUI consistent
            self._results.append({"index": i, "video": "", "status": logic.STATUS_FAILED,
                                  "error": "Internal error in the job runner.",
                                  "details": traceback.format_exc(), "is_oom": False,
                                  "files": [], "warnings": [], "output_dir": ""})
        finally:
            self.queue_finished.emit(list(self._results))

    def _process(self, index: int, video: str) -> dict:
        cfg = JobConfig.from_dict(copy.deepcopy(self._cfg_dict))
        info: dict = {"index": index, "video": video, "status": logic.STATUS_FAILED, "error": "",
                      "details": "", "is_oom": False, "files": [], "warnings": [],
                      "output_dir": ""}
        try:
            info["output_dir"] = str(resolve_output_dir(video, cfg.output))
        except Exception:
            pass
        if logic.is_audio(video) and (cfg.output.burn or cfg.output.embed):
            cfg.output.burn = False
            cfg.output.embed = False
            if not (cfg.output.write_srt or cfg.output.write_vtt or cfg.output.write_ass):
                cfg.output.write_srt = True
            info["warnings"].append("Audio file: subtitle files only (nothing to burn or embed).")

        phase = {"name": "transcribe"}

        def on_event(kind: str, payload: dict) -> None:
            p = dict(payload or {})
            p["phase"] = phase["name"]
            self.video_event.emit(index, kind, p)

        reporter = CallbackReporter(on_event)
        token = self.cancel_token
        try:
            from ..core import pipeline  # lazy: the GUI must start even if the engine is broken

            self.video_event.emit(index, "phase", {"phase": "transcribe"})
            transcript = pipeline.transcribe_video(video, cfg, reporter, token)
            token.raise_if_cancelled()

            if cfg.review_transcript:
                self._review_event.clear()
                self._review_result = None
                n_before = len(transcript.sentences)
                self.video_event.emit(index, "phase", {"phase": "review"})
                self.review_requested.emit(index, transcript)
                while not self._review_event.wait(0.2):
                    if token.cancelled:
                        break
                token.raise_if_cancelled()
                if self._review_result is None:
                    raise Cancelled("Cancelled during transcript review")
                transcript = self._review_result
                if (len(transcript.sentences) != n_before
                        and not any(getattr(s, "edited", False) for s in transcript.sentences)):
                    # only lines were removed: produce_outputs saves edited transcripts itself,
                    # so save this one here or the removed lines come back on the next run
                    try:
                        pipeline.save_transcript(video, cfg, transcript)
                    except Exception:  # noqa: BLE001 - the cache is a convenience
                        pass

            phase["name"] = "outputs"
            self.video_event.emit(index, "phase", {"phase": "outputs"})
            result = pipeline.produce_outputs(video, transcript, cfg, reporter, token)
            info["files"] = list(getattr(result, "files", []) or [])
            info["warnings"] += list(getattr(result, "warnings", []) or [])
            if getattr(result, "output_dir", ""):
                info["output_dir"] = str(result.output_dir)
            if getattr(result, "success", True):
                info["status"] = logic.STATUS_DONE
            else:
                info["status"] = logic.STATUS_FAILED
                info["error"] = getattr(result, "error", "") or "The job did not finish."
        except Cancelled:
            info["status"] = logic.STATUS_CANCELLED
        except Exception as e:  # one failed video doesn't stop the others
            if token.cancelled:
                info["status"] = logic.STATUS_CANCELLED
            else:
                info["status"] = logic.STATUS_FAILED
                info["error"] = str(e) or e.__class__.__name__
                info["is_oom"] = bool(getattr(e, "is_oom", False))
                info["translation_fatal"] = _is_translator_fatal(e)
                if info["translation_fatal"]:
                    info["error"] = info["error"].replace("TranslatorFatalError: ", "", 1)
                tb_child = getattr(e, "traceback_text", "") or ""
                info["details"] = (tb_child + "\n" if tb_child else "") + traceback.format_exc()
        return info
