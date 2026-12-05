"""Minimal stdlib web server for the transcription pipeline.

No FastAPI/Flask: fewer moving parts, works on a fresh Python 3.10+ install
with just `faster-whisper` in requirements.
"""

from __future__ import annotations

import json
import mimetypes
import os
import platform
import re
import sys
import time
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlparse

from . import glossary, pipeline, whispercpp

STATIC_DIR = Path(__file__).resolve().parent / "static"
HOME = Path.home()


def json_response(handler: BaseHTTPRequestHandler, payload, status: int = 200) -> None:
    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    handler.send_response(status)
    handler.send_header("Content-Type", "application/json; charset=utf-8")
    handler.send_header("Content-Length", str(len(body)))
    handler.send_header("Cache-Control", "no-store")
    handler.end_headers()
    handler.wfile.write(body)


def read_json(handler: BaseHTTPRequestHandler) -> dict:
    length = int(handler.headers.get("Content-Length") or 0)
    if not length:
        return {}
    raw = handler.rfile.read(length)
    try:
        return json.loads(raw.decode("utf-8"))
    except json.JSONDecodeError:
        return {}


def public_job(job: dict) -> dict:
    result = dict(job.get("result") or {})
    review = job.get("review") or {}
    return {
        "id": job["id"],
        "kind": job["kind"],
        "mode": job.get("mode", "qa"),
        "engine": job.get("engine", "cpu"),
        "status": job["status"],
        "stage": job["stage"],
        "progress": round(job["progress"], 3),
        "message": job["message"],
        "logs": job["logs"][-80:],
        "result": result,
        "corrections": job.get("corrections") or [],
        "review": review or None,
        "review_counts": review.get("counts"),
        "topics": job.get("topics") or None,
        "elapsed": round((job.get("finished") or time.time()) - job["started"], 1),
    }


def status_payload() -> dict:
    versions = {}
    for mod in ("faster_whisper", "ctranslate2", "av", "onnxruntime"):
        try:
            versions[mod] = __import__(mod).__version__
        except Exception:  # noqa: BLE001
            versions[mod] = None
    cache = Path(os.environ.get("HF_HOME", HOME / ".cache" / "huggingface")) / "hub"
    gpu_device = whispercpp.pick_device()
    return {
        "python": platform.python_version(),
        "os": f"{platform.system()} {platform.release()}",
        "cpu_count": os.cpu_count(),
        "versions": versions,
        "models": list(pipeline.MODELS),
        "cached": pipeline.cached_models("cpu"),
        "engines": {
            "cpu": {"available": True, "cached": pipeline.cached_models("cpu")},
            "vulkan": {
                "available": whispercpp.available(),
                "devices": whispercpp.devices(),
                "device": (gpu_device or {}).get("name"),
                "cached": pipeline.cached_models("vulkan"),
                "hint": whispercpp.hint(),
            },
        },
        "default_model": "large-v3-turbo",
        "output_dir": str(pipeline.OUTPUT_DIR),
        "hf_cache": str(cache),
        "glossary_size": len(glossary.load_glossary()),
    }


def list_dir(raw: str | None) -> dict:
    if not raw:
        if os.name == "nt":
            drives = [f"{d}:\\" for d in "CDEFGHIJKLMNOPQRSTUVWXYZ" if Path(f"{d}:\\").exists()]
            return {"path": "", "parent": None, "entries": [
                {"name": d, "path": d, "type": "dir"} for d in drives]}
        raw = str(HOME)
    path = Path(unquote(raw)).expanduser()
    if path.is_file():
        path = path.parent
    if not path.exists():
        return {"error": f"Нет такой папки: {path}"}
    entries = []
    try:
        for child in sorted(path.iterdir(), key=lambda p: (not p.is_dir(), p.name.lower())):
            if child.name.startswith("."):
                continue
            if child.is_dir():
                entries.append({"name": child.name, "path": str(child), "type": "dir"})
            elif child.suffix.lower() in pipeline.AUDIO_EXT:
                entries.append({"name": child.name, "path": str(child), "type": "audio",
                                "size": child.stat().st_size})
    except PermissionError:
        return {"error": f"Нет доступа: {path}"}
    parent = None if path == path.parent else str(path.parent)
    return {"path": str(path), "parent": parent, "entries": entries[:500]}


class Handler(BaseHTTPRequestHandler):
    server_version = "QATranscriber/1.0"

    def log_message(self, fmt: str, *args) -> None:  # quieter console
        if "/api/jobs/" not in (args[0] if args else ""):
            sys.stderr.write("%s - %s\n" % (self.address_string(), fmt % args))

    # ---------------------------------------------------------------- helpers
    def send_file(self, path: Path, cache: bool = True) -> None:
        if not path.is_file():
            self.send_error(HTTPStatus.NOT_FOUND)
            return
        ctype = mimetypes.guess_type(str(path))[0] or "application/octet-stream"
        if path.suffix == ".js":
            ctype = "text/javascript; charset=utf-8"
        elif path.suffix in (".html", ".css"):
            ctype = f"{ctype}; charset=utf-8"
        body = path.read_bytes()
        self.send_response(HTTPStatus.OK)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-cache" if not cache else "max-age=300")
        self.end_headers()
        self.wfile.write(body)

    # ---------------------------------------------------------------- GET
    def do_GET(self) -> None:  # noqa: N802
        url = urlparse(self.path)
        path = url.path
        query = parse_qs(url.query)

        if path in ("/", "/index.html"):
            self.send_file(STATIC_DIR / "index.html")
            return
        if path.startswith("/static/"):
            rel = unquote(path[len("/static/"):])
            target = (STATIC_DIR / rel).resolve()
            if STATIC_DIR.resolve() not in target.parents and target != STATIC_DIR.resolve():
                self.send_error(HTTPStatus.FORBIDDEN)
                return
            self.send_file(target)
            return
        if path == "/api/status":
            json_response(self, status_payload())
            return
        if path == "/api/files":
            json_response(self, list_dir((query.get("path") or [None])[0]))
            return
        if path == "/api/glossary":
            json_response(self, {"terms": glossary.load_glossary()})
            return
        if path == "/api/artifacts":
            raw = (query.get("path") or [""])[0]
            target = Path(unquote(raw)).resolve()
            out = pipeline.OUTPUT_DIR.resolve()
            if out not in target.parents:
                json_response(self, {"error": "Только файлы из output/"}, 403)
                return
            if not target.is_file():
                json_response(self, {"error": "Файл не найден"}, 404)
                return
            json_response(self, {"path": str(target),
                                 "content": target.read_text(encoding="utf-8", errors="replace")})
            return
        if path.startswith("/api/jobs/"):
            job_id = path.split("/")[3]
            job = pipeline.get_job(job_id)
            if not job:
                json_response(self, {"error": "Задача не найдена"}, 404)
                return
            json_response(self, public_job(job))
            return
        self.send_error(HTTPStatus.NOT_FOUND)

    # ---------------------------------------------------------------- POST
    def do_POST(self) -> None:  # noqa: N802
        url = urlparse(self.path)
        path = url.path
        body = read_json(self)

        if path == "/api/models/install":
            name = body.get("model") or "large-v3-turbo"
            engine = body.get("engine") or "cpu"
            if engine not in ("cpu", "vulkan"):
                json_response(self, {"error": "engine: ожидается 'cpu' или 'vulkan'"}, 400)
                return
            job = pipeline.create_job("model")
            job["engine"] = engine
            pipeline.run_in_thread(job, pipeline.install, name, engine)
            json_response(self, public_job(job))
            return

        if path == "/api/jobs":
            file = body.get("file") or ""
            model = body.get("model") or "large-v3-turbo"
            language = body.get("language") or "ru"
            mode = body.get("mode") or "qa"
            engine = body.get("engine") or "cpu"
            if mode not in ("qa", "dialog"):
                json_response(self, {"error": "mode: ожидается 'qa' или 'dialog'"}, 400)
                return
            if engine not in ("cpu", "vulkan"):
                json_response(self, {"error": "engine: ожидается 'cpu' или 'vulkan'"}, 400)
                return
            if not Path(file).expanduser().is_file():
                json_response(self, {"error": f"Файл не найден: {file}"}, 400)
                return
            job = pipeline.create_job("transcribe")
            job["mode"] = mode
            job["engine"] = engine
            pipeline.run_in_thread(job, pipeline.transcribe_all, file, model, language, mode, engine)
            json_response(self, public_job(job))
            return

        match = re.match(r"^/api/jobs/([0-9a-f]+)/(correct|analyze|open)$", path)
        if match:
            job_id, action = match.groups()
            job = pipeline.get_job(job_id)
            if not job:
                json_response(self, {"error": "Задача не найдена"}, 404)
                return
            if action == "correct":
                terms = body.get("terms")
                pipeline.run_in_thread(job, pipeline.reprocess, terms)
                json_response(self, public_job(job))
                return
            if action == "analyze":
                pipeline.run_in_thread(job, pipeline.review)
                json_response(self, public_job(job))
                return
            if action == "open":
                out = job.get("out_dir")
                if out and Path(out).is_dir():
                    if os.name == "nt":
                        os.startfile(out)  # noqa: S606
                    else:
                        import subprocess
                        subprocess.Popen(["xdg-open", out])  # noqa: S603,S607
                    json_response(self, {"opened": out})
                else:
                    json_response(self, {"error": "Папка ещё не создана"}, 400)
                return

        if path == "/api/glossary":
            terms = body.get("terms")
            if not isinstance(terms, list):
                json_response(self, {"error": "Ожидается {'terms': [...]}"}, 400)
                return
            glossary.save_glossary(terms)
            json_response(self, {"terms": glossary.load_glossary()})
            return

        self.send_error(HTTPStatus.NOT_FOUND)


def main() -> None:
    port = int(os.environ.get("PORT", "8777"))
    pipeline.OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    server = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    print(f"QA Interview Transcriber -> http://127.0.0.1:{port}")
    print(f"Output: {pipeline.OUTPUT_DIR}")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
