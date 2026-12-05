"""Transcription pipeline: model -> audio -> markdown -> correction -> review."""

from __future__ import annotations

import json
import os
import re
import threading
import time
import traceback
import uuid
from datetime import datetime
from pathlib import Path

from . import analysis, glossary, whispercpp

REPO_ROOT = Path(__file__).resolve().parent.parent
OUTPUT_DIR = REPO_ROOT / "output"

# alias -> Hugging Face repo. Explicit repos make it possible to tell whether
# a model is already on disk without loading it.
MODELS = {
    "tiny": "Systran/faster-whisper-tiny",
    "base": "Systran/faster-whisper-base",
    "small": "Systran/faster-whisper-small",
    "medium": "Systran/faster-whisper-medium",
    "large-v3": "Systran/faster-whisper-large-v3",
    "large-v3-turbo": "deepdml/faster-whisper-large-v3-turbo-ct2",
}

AUDIO_EXT = {".mp3", ".wav", ".m4a", ".aac", ".amr", ".flac", ".ogg", ".opus",
             ".wma", ".mp4", ".m4b", ".webm", ".aiff", ".aif"}

_JOBS: dict[str, dict] = {}
_MODELS: dict[str, object] = {}
_LOCK = threading.Lock()


# --------------------------------------------------------------------------- jobs

def create_job(kind: str) -> dict:
    job = {
        "id": uuid.uuid4().hex[:12],
        "kind": kind,
        "status": "running",
        "stage": "start",
        "progress": 0.0,
        "message": "Запуск…",
        "logs": [],
        "result": {},
        "started": time.time(),
        "finished": None,
    }
    with _LOCK:
        _JOBS[job["id"]] = job
    return job


def get_job(job_id: str) -> dict | None:
    return _JOBS.get(job_id)


def log(job: dict, message: str) -> None:
    job["logs"].append(f"{time.strftime('%H:%M:%S')}  {message}")
    job["logs"] = job["logs"][-400:]
    job["message"] = message


def progress(job: dict, value: float, message: str | None = None) -> None:
    job["progress"] = max(0.0, min(1.0, value))
    if message:
        job["message"] = message


def fail(job: dict, exc: BaseException) -> None:
    job["status"] = "error"
    job["stage"] = "error"
    job["message"] = f"{type(exc).__name__}: {exc}"
    job["logs"].append(traceback.format_exc(limit=6))
    job["finished"] = time.time()


def run_in_thread(job: dict, target, *args) -> None:
    # Mark the job running *before* the thread starts. Otherwise a follow-up
    # stage (correct/review) on an already-finished job is briefly still
    # "done", and the UI's poller resolves before the work has begun.
    job["status"] = "running"
    job["stage"] = "start"
    job["progress"] = 0.0
    job["finished"] = None

    def wrapper() -> None:
        try:
            target(job, *args)
            job["status"] = "done"
            job["stage"] = "done"
            job["progress"] = 1.0
            job["finished"] = time.time()
        except BaseException as exc:  # noqa: BLE001 - report anything to the UI
            fail(job, exc)

    threading.Thread(target=wrapper, daemon=True).start()


# --------------------------------------------------------------------------- models

def get_model(name: str):
    repo = MODELS.get(name, name)
    with _LOCK:
        if repo in _MODELS:
            return _MODELS[repo]
    from faster_whisper import WhisperModel

    model = WhisperModel(repo, device="cpu", compute_type="int8")
    with _LOCK:
        _MODELS[repo] = model
    return model


def _hub_dir() -> Path:
    base = Path(os.environ.get("HF_HOME") or (Path.home() / ".cache" / "huggingface"))
    return base / "hub"


def cached_models(engine: str = "cpu") -> list[str]:
    """Models present on disk (not in RAM) for the requested engine."""
    if engine == "vulkan":
        return whispercpp.cached_models()
    hub = _hub_dir()
    found = []
    for alias, repo in MODELS.items():
        folder = hub / ("models--" + repo.replace("/", "--"))
        if (folder / "snapshots").is_dir():
            found.append(alias)
    with _LOCK:
        for alias, repo in MODELS.items():
            if repo in _MODELS and alias not in found:
                found.append(alias)
    return found


def install(job: dict, name: str, engine: str = "cpu") -> None:
    job["stage"] = "model"
    if engine == "vulkan":
        log(job, f"Модель {name}: GGML для whisper.cpp (Vulkan)…")
        progress(job, 0.05)
        whispercpp.model_path(
            name,
            on_progress=lambda value, message: progress(job, 0.05 + 0.85 * value, message),
        )
        progress(job, 0.95, "Модель загружена")
        log(job, f"Модель {name} готова")
        job["result"] = {"model": name, "engine": engine, "cached": cached_models(engine)}
        return

    log(job, f"Модель {name}: загрузка весов (при первом запуске — скачивание с Hugging Face)…")
    progress(job, 0.2)
    model = get_model(name)
    progress(job, 0.9, "Модель загружена, проверяю…")
    del model
    log(job, f"Модель {name} готова")
    job["result"] = {"model": name, "engine": engine, "cached": cached_models(engine)}


# --------------------------------------------------------------------------- helpers

def _slug(name: str) -> str:
    slug = re.sub(r"[^\w\-]+", "-", name, flags=re.UNICODE).strip("-")
    return slug[:60] or "audio"


def _ts(seconds: float, sep: str = ":") -> str:
    seconds = max(0.0, float(seconds))
    h, rem = divmod(int(seconds), 3600)
    m, s = divmod(rem, 60)
    if sep == ",":
        ms = int(round((seconds - int(seconds)) * 1000))
        return f"{h:02d}:{m:02d}:{s:02d},{ms:03d}"
    return f"{h:02d}:{m:02d}:{s:02d}"


def probe(path: Path) -> float:
    import av

    with av.open(str(path)) as container:
        return float(container.duration or 0) / 1_000_000


def write_srt(segments: list[dict], path: Path) -> None:
    blocks = []
    for i, seg in enumerate(segments, 1):
        blocks.append(f"{i}\n{_ts(seg['start'], ',')} --> {_ts(seg['end'], ',')}\n{seg['text'].strip()}\n")
    path.write_text("\n".join(blocks), encoding="utf-8")


def render_md(segments: list[dict], meta: dict) -> str:
    probability = meta.get("language_probability")
    language = meta.get("language") or "?"
    lang_line = f"{language} ({probability:.0%})" if probability else language
    lines = [
        f"# {meta.get('title') or 'Транскрипт'}",
        "",
        f"**Файл:** `{meta.get('file') or '—'}`  ",
        f"**Длительность:** {_ts(meta.get('duration') or 0)}  ",
        f"**Модель:** {meta.get('model') or '—'}  ",
        f"**Язык:** {lang_line}  ",
        f"**Дата:** {meta.get('date') or '—'}",
        "",
        "## Транскрипт",
        "",
    ]
    for seg in segments:
        lines.append(f"- `{_ts(seg['start'])}` {seg['text'].strip()}")
    return "\n".join(lines) + "\n"


# --------------------------------------------------------------------------- pipeline

def transcribe(job: dict, file: str, model_name: str, language: str,
               span: tuple[float, float] = (0.0, 1.0), engine: str = "cpu") -> None:
    lo, hi = span

    def at(value: float) -> float:
        return lo + (hi - lo) * value

    src = Path(file).expanduser()
    if not src.is_file():
        raise FileNotFoundError(f"Файл не найден: {src}")
    if src.suffix.lower() not in AUDIO_EXT:
        raise ValueError(f"Неподдерживаемое расширение: {src.suffix}")

    duration = probe(src)
    job["stage"] = "transcribing"
    job["engine"] = engine
    log(job, f"Файл {src.name}: {_ts(duration)}, {src.stat().st_size / 1e6:.1f} МБ")
    progress(job, at(0.02), "Загрузка модели…")

    language_probability = None
    device = None
    if engine == "vulkan":
        log(job, f"Модель {model_name}: whisper.cpp / Vulkan")
        result = whispercpp.transcribe(
            src,
            model_name,
            language,
            on_progress=lambda value, message: progress(job, at(value), message),
            on_log=lambda message: log(job, message),
        )
        segments = result["segments"]
        duration = result["duration"]
        language_out = result["language"]
        device = (result.get("device") or {}).get("name")
    else:
        model = get_model(model_name)
        log(job, f"Модель {model_name} готова, начинаю распознавание")

        lang = None if language in ("", "auto") else language
        segments_iter, info = model.transcribe(
            str(src),
            language=lang,
            beam_size=5,
            vad_filter=True,
            vad_parameters={"min_silence_duration_ms": 500},
            condition_on_previous_text=False,
        )

        segments = []
        for seg in segments_iter:
            text = seg.text.strip()
            if not text:
                continue
            segments.append({"start": round(seg.start, 2), "end": round(seg.end, 2), "text": text})
            ratio = (seg.end / duration) if duration else 0.0
            progress(job, at(0.05 + 0.9 * ratio),
                     f"{len(segments)} фрагментов · {_ts(seg.end)} / {_ts(duration)}")
        language_out = info.language
        language_probability = info.language_probability

    if not segments:
        raise RuntimeError("Речь не распознана: пустой результат")

    out_dir = OUTPUT_DIR / f"{_slug(src.stem)}-{datetime.now():%Y%m%d-%H%M%S}"
    out_dir.mkdir(parents=True, exist_ok=True)

    meta = {
        "title": src.stem,
        "file": src.name,
        "duration": duration,
        "model": model_name,
        "engine": engine,
        "device": device,
        "language": language_out,
        "language_probability": language_probability,
        "date": datetime.now().strftime("%Y-%m-%d %H:%M"),
    }
    md_path = out_dir / "transcript.md"
    md_path.write_text(render_md(segments, meta), encoding="utf-8")
    write_srt(segments, out_dir / "transcript.srt")
    (out_dir / "transcript.json").write_text(json.dumps(
        {"meta": meta, "segments": segments}, ensure_ascii=False, indent=2), encoding="utf-8")

    job["segments"] = segments
    job["meta"] = meta
    job["out_dir"] = str(out_dir)
    job["result"] = {
        "dir": str(out_dir),
        "transcript": str(md_path),
        "srt": str(out_dir / "transcript.srt"),
        "segments": len(segments),
        "duration": duration,
        "language": language_out,
        "engine": engine,
    }
    log(job, f"Готово: {md_path}")


def transcribe_all(job: dict, file: str, model_name: str, language: str,
                   mode: str = "qa", engine: str = "cpu") -> None:
    """One-click conveyor: transcribe, correct terms, then either review
    answers (QA interview) or highlight topics (work dialogue)."""
    job["mode"] = mode
    job["engine"] = engine
    transcribe(job, file, model_name, language, span=(0.0, 0.86), engine=engine)
    log(job, "Автоматическая коррекция терминов…")
    correct(job, span=(0.86, 0.93))
    if mode == "dialog":
        log(job, "Автоматическое выделение важных тем…")
        topics(job, span=(0.93, 1.0))
    else:
        log(job, "Автоматический разбор ответов…")
        review(job, span=(0.93, 1.0))


def correct(job: dict, terms: list[dict] | None = None,
            span: tuple[float, float] = (0.0, 1.0)) -> None:
    lo, hi = span

    def at(value: float) -> float:
        return lo + (hi - lo) * value

    segments = job.get("segments")
    if not segments:
        raise RuntimeError("Сначала нужно распознать аудио")
    out_dir = Path(job["out_dir"])
    job["stage"] = "correcting"
    progress(job, at(0.1), "Применяю глоссарий…")

    terms = terms if terms is not None else glossary.load_glossary()
    corrected: list[dict] = []
    total: list[dict] = []
    for i, seg in enumerate(segments):
        text, found = glossary.apply_glossary(seg["text"], terms)
        corrected.append({**seg, "text": text})
        total.extend(found)
        progress(job, at(0.1 + 0.8 * (i + 1) / len(segments)))

    merged: dict[tuple[str, str], int] = {}
    for item in total:
        key = (item["term"], item["variant"])
        merged[key] = merged.get(key, 0) + item["count"]
    corrections = [{"term": t, "variant": v, "count": c} for (t, v), c in merged.items()]

    path = out_dir / "corrected.md"
    path.write_text(render_md(corrected, job["meta"]), encoding="utf-8")
    (out_dir / "corrected.json").write_text(
        json.dumps({"meta": job["meta"], "segments": corrected},
                   ensure_ascii=False, indent=2), encoding="utf-8")
    (out_dir / "corrections.json").write_text(
        json.dumps(corrections, ensure_ascii=False, indent=2), encoding="utf-8")

    job["corrected_segments"] = corrected
    job["corrections"] = corrections
    job["result"]["corrected"] = str(path)
    log(job, f"Исправлено вхождений: {sum(c['count'] for c in corrections)} "
             f"({len(corrections)} правил) -> {path.name}")
    progress(job, hi, "Коррекция завершена")


def review(job: dict, span: tuple[float, float] = (0.0, 1.0)) -> None:
    lo, hi = span

    def at(value: float) -> float:
        return lo + (hi - lo) * value

    segments = job.get("corrected_segments") or job.get("segments")
    if not segments:
        raise RuntimeError("Сначала нужно распознать аудио")
    out_dir = Path(job["out_dir"])
    job["stage"] = "analyzing"
    progress(job, at(0.2), "Ищу вопросы и оцениваю ответы…")

    result = analysis.analyse(segments, source=job["meta"]["file"])
    report = analysis.render_report(result, title=f"Разбор ответов — {job['meta']['title']}")
    path = out_dir / "review.md"
    path.write_text(report, encoding="utf-8")
    (out_dir / "review.json").write_text(
        json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")

    job["review"] = result
    job["result"]["review"] = str(path)
    log(job, f"Найдено вопросов: {len(result['questions'])} "
             f"(сильных {result['counts']['сильный']}, слабых {result['counts']['слабый']})")
    progress(job, hi, "Разбор готов")


def topics(job: dict, span: tuple[float, float] = (0.0, 1.0)) -> None:
    lo, hi = span

    def at(value: float) -> float:
        return lo + (hi - lo) * value

    segments = job.get("corrected_segments") or job.get("segments")
    if not segments:
        raise RuntimeError("Сначала нужно распознать аудио")
    out_dir = Path(job["out_dir"])
    job["stage"] = "topics"
    progress(job, at(0.2), "Выделяю важные темы…")

    result = analysis.analyse_topics(segments, source=job["meta"]["file"])
    report = analysis.render_topics(result, title=f"Важные темы — {job['meta']['title']}")
    path = out_dir / "topics.md"
    path.write_text(report, encoding="utf-8")
    (out_dir / "topics.json").write_text(
        json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")

    job["topics"] = result
    job["result"]["topics"] = str(path)
    log(job, f"Тем найдено: {len(result['topics'])}")
    progress(job, hi, "Темы готовы")


def reprocess(job: dict, terms: list[dict] | None = None) -> None:
    """Re-apply the glossary and refresh whichever stage follows it."""
    correct(job, terms, span=(0.0, 0.7))
    if job.get("mode") == "dialog":
        topics(job, span=(0.7, 1.0))
    else:
        review(job, span=(0.7, 1.0))
