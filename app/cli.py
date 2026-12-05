"""Command-line entry points.

The web UI is the main interface, but every stage is also usable from a
terminal — useful for scripting and for checking a single step.

    python -m app.cli transcribe audio.mp3 --model large-v3-turbo
    python -m app.cli correct output/<job>/transcript.json
    python -m app.cli review  output/<job>/transcript.json
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from . import analysis, glossary, pipeline


def _load(path: Path) -> dict:
    data = json.loads(path.read_text(encoding="utf-8"))
    if "segments" not in data:
        raise SystemExit(f"{path}: ожидается transcript.json с полем 'segments'")
    return data


def _meta(data: dict, src: Path) -> dict:
    """Accept both the app format ({meta, segments}) and the legacy
    transcribe.py format ({file, language, duration, segments})."""
    meta = dict(data.get("meta") or {})
    segments = data.get("segments") or []
    meta.setdefault("title", src.stem)
    meta.setdefault("file", data.get("file") or src.name)
    meta.setdefault("duration", data.get("duration")
                    or (segments[-1].get("end", 0.0) if segments else 0.0))
    meta.setdefault("model", "—")
    meta.setdefault("language", data.get("language") or "?")
    meta.setdefault("language_probability", 0.0)
    meta.setdefault("date", "")
    return meta


def cmd_transcribe(args: argparse.Namespace) -> int:
    job = pipeline.create_job("transcribe")
    pipeline.transcribe(job, args.file, args.model, args.language, engine=args.engine)
    print(job["message"])
    for key in ("transcript", "srt"):
        if job["result"].get(key):
            print(f"  {key}: {job['result'][key]}")
    return 0


def cmd_pipeline(args: argparse.Namespace) -> int:
    job = pipeline.create_job("transcribe")
    job["mode"] = args.mode
    job["engine"] = args.engine
    pipeline.transcribe_all(job, args.file, args.model, args.language, args.mode, args.engine)
    print(job["message"])
    for key in ("transcript", "corrected", "review", "topics"):
        if job["result"].get(key):
            print(f"  {key}: {job['result'][key]}")
    if job["result"].get("review"):
        counts = job["review"]["counts"]
        print(f"  вопросов: {len(job['review']['questions'])} "
              f"(сильных {counts['сильный']}, средних {counts['средний']}, "
              f"слабых {counts['слабый']})")
    if job["result"].get("topics"):
        print(f"  тем: {len(job['topics']['topics'])}")
    return 0


def cmd_correct(args: argparse.Namespace) -> int:
    src = Path(args.transcript).expanduser().resolve()
    data = _load(src)
    job = {
        "id": "cli",
        "kind": "transcribe",
        "status": "done",
        "stage": "correcting",
        "progress": 0.0,
        "message": "",
        "logs": [],
        "result": {},
        "started": 0.0,
        "finished": None,
        "segments": data["segments"],
        "meta": _meta(data, src),
        "out_dir": str(src.parent),
    }
    terms = None
    if args.glossary:
        terms = json.loads(Path(args.glossary).read_text(encoding="utf-8"))
    pipeline.correct(job, terms)
    print(f"исправлено вхождений: {sum(c['count'] for c in job['corrections'])}")
    print(f"  {job['result']['corrected']}")
    return 0


def cmd_review(args: argparse.Namespace) -> int:
    src = Path(args.transcript).expanduser().resolve()
    data = _load(src)
    corrected = src.parent / "corrected.json"
    segments = data["segments"]
    if corrected.is_file() and not args.raw:
        segments = json.loads(corrected.read_text(encoding="utf-8"))["segments"]
    job = {
        "id": "cli",
        "kind": "transcribe",
        "status": "done",
        "stage": "analyzing",
        "progress": 0.0,
        "message": "",
        "logs": [],
        "result": {},
        "started": 0.0,
        "finished": None,
        "segments": data["segments"],
        "corrected_segments": segments if corrected.is_file() else None,
        "meta": _meta(data, src),
        "out_dir": str(src.parent),
    }
    pipeline.review(job)
    counts = job["review"]["counts"]
    print(f"вопросов: {len(job['review']['questions'])} "
          f"(сильных {counts['сильный']}, средних {counts['средний']}, слабых {counts['слабый']})")
    print(f"  {job['result']['review']}")
    return 0


def cmd_glossary(args: argparse.Namespace) -> int:
    terms = glossary.load_glossary()
    print(f"{len(terms)} терминов")
    for entry in terms:
        print(f"  {entry['term']:<14} <- {', '.join(entry.get('variants', []))}")
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="python -m app.cli",
                                     description="QA interview transcription pipeline")
    sub = parser.add_subparsers(dest="command", required=True)

    p = sub.add_parser("transcribe", help="распознать аудио в markdown/srt/json")
    p.add_argument("file")
    p.add_argument("--model", default="large-v3-turbo", choices=list(pipeline.MODELS))
    p.add_argument("--language", default="ru")
    p.add_argument("--engine", default="cpu", choices=["cpu", "vulkan"],
                   help="cpu — faster-whisper; vulkan — whisper.cpp на GPU")
    p.set_defaults(func=cmd_transcribe)

    p = sub.add_parser("pipeline", help="полный конвейер: распознавание + коррекция + разбор/темы")
    p.add_argument("file")
    p.add_argument("--model", default="large-v3-turbo", choices=list(pipeline.MODELS))
    p.add_argument("--language", default="ru")
    p.add_argument("--engine", default="cpu", choices=["cpu", "vulkan"],
                   help="cpu — faster-whisper; vulkan — whisper.cpp на GPU")
    p.add_argument("--mode", default="qa", choices=["qa", "dialog"],
                   help="qa — вопросы и оценка ответов; dialog — важные темы")
    p.set_defaults(func=cmd_pipeline)

    p = sub.add_parser("correct", help="применить глоссарий к transcript.json")
    p.add_argument("transcript")
    p.add_argument("--glossary", help="свой JSON-глоссарий")
    p.set_defaults(func=cmd_correct)

    p = sub.add_parser("review", help="найти вопросы и оценить ответы")
    p.add_argument("transcript")
    p.add_argument("--raw", action="store_true", help="игнорировать corrected.json")
    p.set_defaults(func=cmd_review)

    p = sub.add_parser("glossary", help="показать текущий глоссарий")
    p.set_defaults(func=cmd_glossary)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
