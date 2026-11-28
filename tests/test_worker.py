"""Real spawned subprocesses: progress relay, error transport, OOM flag, cancel, crash detection."""
from __future__ import annotations

import os
import sys
import threading
import time

import pytest

import lisan_test_helpers as H
from lisan.core import gpu
from lisan.core.worker import WorkerError, _explain_exit, run_in_subprocess
from lisan.progress import CallbackReporter, Cancelled, CancelToken


class Rec:
    def __init__(self):
        self.events = []
        self.reporter = CallbackReporter(lambda k, p: self.events.append((k, p)))

    def kinds(self, kind):
        return [p for k, p in self.events if k == kind]


def test_result_and_progress_relay():
    rec = Rec()
    out = run_in_subprocess(H.toy_square, (7, 4), rec.reporter, CancelToken(), "Toy")
    assert out["value"] == 49
    assert out["pid"] != os.getpid()
    assert any("squaring 7" in p["message"] for p in rec.kinds("log"))
    fractions = [p["fraction"] for p in rec.kinds("progress")]
    assert fractions and fractions[-1] == pytest.approx(1.0)
    assert fractions == sorted(fractions)


def test_exception_transport():
    rec = Rec()
    with pytest.raises(WorkerError) as ei:
        run_in_subprocess(H.toy_raise, ("broken thing",), rec.reporter, CancelToken(), "Toy")
    e = ei.value
    assert "ValueError" in str(e) and "broken thing" in str(e)
    assert "toy_raise" in e.traceback_text
    assert e.is_oom is False and e.crashed is False
    assert any(p["level"] == "warning" for p in rec.kinds("log"))   # events before the error arrive


def test_oom_flag():
    with pytest.raises(WorkerError) as ei:
        run_in_subprocess(H.toy_oom, (), Rec().reporter, CancelToken(), "Toy")
    assert ei.value.is_oom is True


def test_cancel_kills_sleeping_child():
    token = CancelToken()
    threading.Timer(0.8, token.cancel).start()
    t0 = time.monotonic()
    with pytest.raises(Cancelled):
        run_in_subprocess(H.toy_sleep, (60,), Rec().reporter, token, "Sleeper")
    assert time.monotonic() - t0 < 10


def test_already_cancelled_does_not_start():
    token = CancelToken()
    token.cancel()
    with pytest.raises(Cancelled):
        run_in_subprocess(H.toy_sleep, (60,), Rec().reporter, token, "Sleeper")


def test_crashing_child_detected():
    with pytest.raises(WorkerError) as ei:
        run_in_subprocess(H.toy_exit, (3,), Rec().reporter, CancelToken(), "Crashy")
    e = ei.value
    assert e.crashed and e.exitcode == 3
    assert "exit code 3" in str(e)
    assert not e.native_crash
    assert WorkerError("x", exitcode=-11, crashed=True).native_crash
    assert WorkerError("x", exitcode=0xC0000409, crashed=True).native_crash


@pytest.mark.skipif(sys.platform == "win32", reason="POSIX signals")
def test_killed_child_reports_memory_hint():
    with pytest.raises(WorkerError) as ei:
        run_in_subprocess(H.toy_sigkill, (), Rec().reporter, CancelToken(), "Whisper")
    e = ei.value
    assert e.crashed and e.is_oom
    assert "ran out of RAM" in str(e)


@pytest.mark.skipif(not sys.platform.startswith("linux"), reason="Linux-only setting")
def test_child_env_alloc_conf():
    out = run_in_subprocess(H.toy_env, (), Rec().reporter, CancelToken(), "Env")
    assert out["PYTORCH_CUDA_ALLOC_CONF"] == "expandable_segments:True"


def test_explain_exit_windows_codes():
    assert "DLL" in _explain_exit(0xC0000135, "X")
    assert "0xC0000005" in _explain_exit(-1073741819, "X")   # signed form of 0xC0000005


def test_oom_and_cuda_error_classification():
    assert gpu.is_oom_error("CUDA out of memory. Tried to allocate 20.00 MiB")
    assert gpu.is_oom_error(RuntimeError("CUBLAS_STATUS_ALLOC_FAILED when calling cublasCreate"))
    assert gpu.is_oom_error("torch.OutOfMemoryError: ...")
    assert gpu.is_oom_error("cudaErrorMemoryAllocation")
    assert not gpu.is_oom_error("ValueError: bad value")
    assert gpu.is_cuda_lib_error("Could not load library cudnn_ops_infer64_8.dll. Error code 126")
    assert gpu.is_cuda_lib_error("Library cublas64_12.dll is not found or cannot be loaded")
    assert not gpu.is_cuda_lib_error("CUBLAS_STATUS_ALLOC_FAILED")   # that one is OOM
    assert gpu.describe_cuda_lib_error("Unable to load any of {libcudnn_ops.so.9}") == "cuDNN not found"


def test_detect_devices_shape():
    d = gpu.detect_devices()
    assert set(d) == {"cuda", "gpus", "mps"}
    assert isinstance(d["gpus"], list)
    assert "torch" not in sys.modules


def test_prepare_cuda_env_is_idempotent():
    a = gpu.prepare_cuda_env()
    b = gpu.prepare_cuda_env()
    assert a == b
    if sys.platform.startswith("linux") and a:
        parts = os.environ["LD_LIBRARY_PATH"].split(os.pathsep)
        assert all(parts.count(d) == 1 for d in a)


def test_params_from_name():
    assert gpu.params_from_name("Qwen/Qwen3-14B") == 14
    assert gpu.params_from_name("CohereLabs/aya-expanse-8b") == 8
    assert gpu.params_from_name("facebook/nllb-200-distilled-600M") == pytest.approx(0.6)
    assert gpu.params_from_name("Qwen/Qwen2.5-7B-Instruct") == 7


def test_transcription_retries_on_cpu_after_silent_gpu_crash(monkeypatch, tmp_path):
    """cuDNN's loader can print 'Could not locate cudnn_ops64_9.dll' and exit(1): no exception,
    no signal. The pipeline must still retry on the CPU (but not after an OOM kill)."""
    from lisan.config import JobConfig
    from lisan.core import pipeline
    from lisan.progress import CancelToken, NullReporter
    calls = []

    def fake_run(fn, args, reporter, cancel, label, log_path=None):
        calls.append(args[1]["device"])
        if len(calls) == 1:
            raise WorkerError("exited (code 1)", exitcode=1, crashed=True)
        return {"words": [], "device": args[1]["device"]}

    monkeypatch.setattr(pipeline, "run_in_subprocess", fake_run)
    out = pipeline._run_transcription("a.wav", JobConfig(), NullReporter(), CancelToken(), tmp_path)
    assert calls == ["auto", "cpu"] and out["device"] == "cpu"

    calls.clear()

    def oom_run(fn, args, reporter, cancel, label, log_path=None):
        calls.append(args[1]["device"])
        raise WorkerError("killed", exitcode=-9, crashed=True, is_oom=True)

    monkeypatch.setattr(pipeline, "run_in_subprocess", oom_run)
    with pytest.raises(WorkerError):
        pipeline._run_transcription("a.wav", JobConfig(), NullReporter(), CancelToken(), tmp_path)
    assert calls == ["auto"]


def test_hub_snapshot_complete_detects_missing_shards(tmp_path):
    import json
    from lisan.core.hub import snapshot_complete
    (tmp_path / "config.json").write_text("{}")
    assert not snapshot_complete(str(tmp_path), ["config.json"], need_weights=True)   # no weights
    (tmp_path / "model.safetensors.index.json").write_text(json.dumps(
        {"weight_map": {"a": "model-00001-of-00002.safetensors", "b": "model-00002-of-00002.safetensors"}}))
    (tmp_path / "model-00001-of-00002.safetensors").write_bytes(b"x")
    assert not snapshot_complete(str(tmp_path), ["config.json"], need_weights=True)   # shard 2 missing
    (tmp_path / "model-00002-of-00002.safetensors").write_bytes(b"x")
    assert snapshot_complete(str(tmp_path), ["config.json"], need_weights=True)
    assert snapshot_complete(str(tmp_path), None)
