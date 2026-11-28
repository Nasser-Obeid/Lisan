"""Command-line interface:  lisan-cli VIDEO [VIDEO...] --to ar,fr  (or: python -m lisan cli ...)"""
from __future__ import annotations

import argparse
import copy
import signal
import sys
from pathlib import Path

from . import __version__, catalog, languages
from .config import JobConfig, resolve_output_dir, work_dir
from .progress import CancelToken, Cancelled, PrintReporter


def _split(s: str | None) -> list[str]:
    return [x.strip() for x in (s or "").replace(";", ",").split(",") if x.strip()]


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="lisan-cli",
        description="Lisan: accurate subtitles for any video, translated into many languages, on your own GPU.",
        epilog="Examples:\n"
               "  lisan-cli talk.mp4 --to ar,fr\n"
               "  lisan-cli talk.mp4 --to ar --burn ar --embed --container mp4\n"
               "  lisan-cli talk.mp4 --transcribe-only      (then edit the .txt)\n"
               "  lisan-cli talk.mp4 --from-transcript \"talk - subtitles/talk.en.txt\" --to ar\n"
               "  lisan-cli talk.mp4 --from-srt talk.ar.srt  (re-burn an edited SRT)\n",
        formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("videos", nargs="*", metavar="VIDEO", help="video or audio file(s)")
    p.add_argument("--version", action="version", version=f"Lisan {__version__}")
    g = p.add_argument_group("languages")
    g.add_argument("--to", help="target languages, comma separated ISO codes (e.g. ar,fr,es)")
    g.add_argument("--from", dest="from_lang", help="spoken language code, or 'auto' (default)")
    g = p.add_argument_group("transcription")
    g.add_argument("--whisper", help="Whisper model: large-v3, large-v3-turbo, medium, ... or a folder")
    g.add_argument("--device", choices=["auto", "cuda", "cpu"])
    g.add_argument("--terms", help="names and terms that appear in the video (helps recognition)")
    g.add_argument("--punctuation", choices=["auto", "always", "off"])
    g = p.add_argument_group("translation")
    g.add_argument("--translator", choices=["ollama", "openai", "transformers", "nllb", "none"])
    g.add_argument("--model", help="translation model (e.g. qwen3:8b, gpt-4.1-mini, Qwen/Qwen3-8B)")
    g.add_argument("--base-url", help="server URL (Ollama or OpenAI-compatible)")
    g.add_argument("--api-key", help="API key for OpenAI-compatible services (or set OPENAI_API_KEY)")
    g.add_argument("--context", help="what the video is about (helps the translator)")
    g.add_argument("--glossary", metavar="FILE", help="text file with lines 'source term = translation'")
    g.add_argument("--instructions", help="extra instructions for the translator")
    g.add_argument("--refine", action="store_true", default=None, help="second proofreading pass")
    g = p.add_argument_group("output")
    g.add_argument("--no-srt", action="store_true", help="do not write .srt files")
    g.add_argument("--vtt", action="store_true", help="also write .vtt files")
    g.add_argument("--ass", action="store_true", help="also write styled .ass files")
    g.add_argument("--burn", metavar="LANGS", help="burn these languages into a video copy ('src' = original)")
    g.add_argument("--embed", action="store_true", help="embed all languages as selectable tracks")
    g.add_argument("--container", choices=["mkv", "mp4"], help="container for --embed (default mkv)")
    g.add_argument("--out", metavar="DIR", help="output folder (default: '<video> - subtitles' next to it)")
    g = p.add_argument_group("workflow")
    g.add_argument("--config", metavar="FILE", help="load settings from a job JSON file (flags override it)")
    g.add_argument("--save-config", metavar="FILE", help="save the resulting settings to a JSON file")
    g.add_argument("--transcribe-only", action="store_true",
                   help="write the editable transcript .txt and the original-language SRT, then stop")
    g.add_argument("--from-transcript", metavar="FILE",
                   help="use an edited transcript (.txt from --transcribe-only, or .lisan/transcript.json)")
    g.add_argument("--from-srt", metavar="FILE", help="burn this SRT into the video (no AI steps)")
    g.add_argument("--burn-lang", help="language of the --from-srt file (default: from its file name)")
    g.add_argument("--no-cache", action="store_true", help="ignore saved transcripts and translations")
    g.add_argument("--list-models", action="store_true", help="list suggested and installed models")
    g.add_argument("--check", action="store_true", help="check the system and print a report")
    return p


def config_from_args(args: argparse.Namespace) -> JobConfig:
    cfg = JobConfig.load(args.config) if args.config else JobConfig()
    t, tr, o = cfg.transcription, cfg.translation, cfg.output
    if args.to is not None:
        tr.target_languages = _split(args.to)
    if args.from_lang:
        t.language = args.from_lang
    if args.whisper:
        t.model = args.whisper
    if args.device:
        t.device = args.device
    if args.terms is not None:
        t.names_and_terms = args.terms
    if args.punctuation:
        t.punctuation = args.punctuation
    if args.translator:
        if args.translator != tr.backend and not args.model:
            tr.model = catalog.engine(args.translator)["default_model"]
            tr.base_url = ""
        tr.backend = args.translator
    if args.model:
        tr.model = args.model
    if args.base_url:
        tr.base_url = args.base_url
    if args.api_key:
        tr.api_key = args.api_key
    if args.context is not None:
        tr.video_context = args.context
    if args.glossary:
        tr.glossary = Path(args.glossary).read_text(encoding="utf-8-sig")
    if args.instructions is not None:
        tr.custom_instructions = args.instructions
    if args.refine:
        tr.refine = True
    if args.no_srt:
        o.write_srt = False
    if args.vtt:
        o.write_vtt = True
    if args.ass:
        o.write_ass = True
    if args.burn:
        o.burn = True
        o.burn_languages = _split(args.burn)
    if args.embed:
        o.embed = True
    if args.container:
        o.embed_container = args.container
    if args.out:
        o.output_dir = args.out
    return cfg


def _list_models() -> None:
    print("Whisper models (transcription):")
    for m in catalog.WHISPER_MODELS:
        print(f"  {m['id']:<22} {m['label']}  (~{m['vram_gb']} GB VRAM)")
    for e in catalog.TRANSLATION_ENGINES:
        if e["id"] == "none":
            continue
        print(f"\n{e['label']}  [--translator {e['id']}]")
        for m in e.get("models", []):
            print(f"  {m['id']:<34} {m['label']}")
        if e["id"] == "openai":
            for pr in catalog.OPENAI_PRESETS:
                if pr["base_url"]:
                    print(f"  {pr['label']:<34} --base-url {pr['base_url']}  " + ", ".join(pr["models"]))
    try:
        from .translate import ollama
        if ollama.is_running(None, timeout=1.5):
            models = ollama.list_models(None)
            print("\nInstalled in Ollama: " + (", ".join(models) if models else "(none yet)"))
        else:
            print("\nOllama is not running.")
    except Exception:
        pass
    print("\nLanguages: " + ", ".join(f"{l.code}={l.name}" for l in languages.LANGUAGES))


def _print_result(res) -> None:
    if res.success:
        print(f"\nDone. Files in: {res.output_dir}")
        for f in res.files:
            print(f"  {Path(f).name}")
    else:
        print(f"\nFAILED: {res.error}", file=sys.stderr)
    for w in res.warnings:
        print(f"  warning: {w}")


def _process(video: str, cfg: JobConfig, args, reporter, cancel) -> bool:
    from .core import pipeline
    from .models import Transcript
    if args.no_cache:
        pipeline.clear_cache(video, cfg)

    if args.from_srt:
        path = pipeline.burn_existing(video, args.from_srt, cfg, reporter, cancel, lang=args.burn_lang)
        print(f"\nDone: {path}")
        return True

    if args.transcribe_only:
        transcript = pipeline.transcribe_video(video, cfg, reporter, cancel)
        out_dir = resolve_output_dir(video, cfg.output)
        txt = out_dir / f"{Path(video).stem}.{transcript.language}.txt"
        pipeline.export_transcript_txt(transcript, txt)
        c2 = copy.deepcopy(cfg)
        c2.translation.backend = "none"
        c2.translation.target_languages = []
        c2.output.burn = c2.output.embed = False
        c2.output.write_srt, c2.output.include_source = True, True
        res = pipeline.produce_outputs(video, transcript, c2, reporter, cancel)
        print(f"\nTranscript written to: {txt}\nFix any mistakes (keep the 'time --> time | text' format), "
              f"then run again with:\n  --from-transcript \"{txt}\"")
        _print_result(res)
        return res.success

    if args.from_transcript:
        warnings = pipeline.validate(video, cfg)
        for w in warnings:
            reporter.log(w, "warning")
        wd = work_dir(resolve_output_dir(video, cfg.output))
        base = None
        if (wd / "transcript.json").exists():
            try:
                base = Transcript.load(wd / "transcript.json")
            except Exception:
                base = None
        if base is None:
            lang = cfg.transcription.language if cfg.transcription.language != "auto" else None
            if not lang:
                parts = Path(args.from_transcript).name.split(".")
                lang = next((p for p in reversed(parts[1:-1]) if p in languages.BY_CODE), "en")
            from .core import audio
            dur = float(audio.probe(video).get("duration") or 0.0)
            base = Transcript(language=lang, duration=dur, source_path=str(Path(video).resolve()))
        if Path(args.from_transcript).suffix.lower() == ".json":
            transcript = pipeline.import_transcript_json(args.from_transcript)
        else:
            transcript = pipeline.import_transcript_txt(args.from_transcript, base)
        if not transcript.sentences:
            print(f"No transcript lines found in {args.from_transcript}", file=sys.stderr)
            return False
        if cfg.transcription.language not in ("", "auto"):
            transcript.language = cfg.transcription.language
        pipeline.save_transcript(video, cfg, transcript)
        reporter.log(f"Loaded {len(transcript.sentences)} sentences from {Path(args.from_transcript).name}")
        res = pipeline.produce_outputs(video, transcript, cfg, reporter, cancel)
        res.warnings = warnings + res.warnings
        _print_result(res)
        return res.success

    res = pipeline.run_job(video, cfg, reporter, cancel)
    _print_result(res)
    return res.success


def main(argv: list[str] | None = None) -> int:
    import multiprocessing
    multiprocessing.freeze_support()
    parser = build_parser()
    args = parser.parse_args(argv)

    if args.check:
        from .core import doctor
        rep = doctor.system_report()
        print(doctor.format_report(rep))
        return 0 if rep.get("overall") != "fail" else 1
    if args.list_models:
        _list_models()
        return 0

    try:
        cfg = config_from_args(args)
    except (OSError, ValueError) as e:
        print(f"Error: {e}", file=sys.stderr)
        return 2
    for code in cfg.translation.target_languages:
        if code not in languages.BY_CODE and languages.get(code).iso639_2 == "und":
            print(f"Warning: '{code}' is not a known language code (see --list-models).", file=sys.stderr)
    if args.save_config:
        cfg.save(args.save_config)
        print(f"Settings saved to {args.save_config}")
        if not args.videos:
            return 0
    if not args.videos:
        parser.print_usage(sys.stderr)
        print("Error: give at least one VIDEO (or use --check / --list-models).", file=sys.stderr)
        return 2
    if args.from_srt and len(args.videos) != 1:
        print("Error: --from-srt works with exactly one video.", file=sys.stderr)
        return 2

    cancel = CancelToken()
    presses = {"n": 0}

    def on_sigint(_sig, _frame):
        presses["n"] += 1
        if presses["n"] == 1:
            print("\nCancelling... (press Ctrl+C again to force quit)", file=sys.stderr, flush=True)
            cancel.cancel()
        else:
            raise KeyboardInterrupt

    old = signal.signal(signal.SIGINT, on_sigint)
    reporter = PrintReporter()
    ok_all = True
    try:
        for i, video in enumerate(args.videos, 1):
            if len(args.videos) > 1:
                print(f"\n=== [{i}/{len(args.videos)}] {video}")
            try:
                ok = _process(video, cfg, args, reporter, cancel)
            except Cancelled:
                print("\nCancelled.", file=sys.stderr)
                return 130
            except Exception as e:  # noqa: BLE001
                msg = getattr(e, "message", None) or str(e) or type(e).__name__
                print(f"\nERROR: {msg}", file=sys.stderr)
                tb = getattr(e, "traceback_text", "")
                if tb:
                    print(tb, file=sys.stderr)
                ok = False
            ok_all = ok_all and ok
    except KeyboardInterrupt:
        print("\nAborted.", file=sys.stderr)
        return 130
    finally:
        signal.signal(signal.SIGINT, old)
    return 0 if ok_all else 1


if __name__ == "__main__":
    sys.exit(main())
