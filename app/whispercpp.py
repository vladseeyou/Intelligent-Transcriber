"""Optional whisper.cpp backend for AMD GPUs through Vulkan.

faster-whisper/CTranslate2 only speaks CUDA on Windows. whisper.cpp has a
Vulkan backend that works on AMD, Intel and NVIDIA cards, so the app can use a
discrete Radeon without ROCm. The backend is intentionally a thin subprocess
wrapper: the CLI owns the model format and GPU selection, we only convert the
audio to 16 kHz mono WAV and parse its JSON.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import tempfile
import threading
import time
import urllib.request
import wave
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
TOOLS_DIR = Path(os.environ.get("WHISPER_CPP_DIR") or (REPO_ROOT / "tools" / "whisper-vulkan"))
MODELS_DIR = Path(os.environ.get("WHISPER_CPP_MODELS") or (REPO_ROOT / "models" / "ggml"))

# alias -> file in https://huggingface.co/ggerganov/whisper.cpp
MODELS = {
    "tiny": "ggml-tiny.bin",
    "base": "ggml-base.bin",
    "small": "ggml-small.bin",
    "medium": "ggml-medium.bin",
    "large-v3": "ggml-large-v3.bin",
    "large-v3-turbo": "ggml-large-v3-turbo.bin",
}

MODEL_URL = "https://huggingface.co/ggerganov/whisper.cpp/resolve/main/{name}?download=true"

_BINARY_NAMES = ("whisper-cli.exe", "whisper-cli", "main.exe")
_PROGRESS = re.compile(r"progress\s*=\s*(\d+)\s*%")
_DEVICE = re.compile(r"ggml_vulkan:\s*(\d+)\s*=\s*(.+)")

_LOCK = threading.Lock()
_BINARY: str | None = None
_DEVICES: list[dict] | None = None
_DOWNLOAD_LOCK = threading.Lock()


# --------------------------------------------------------------------------- binary

def find_binary() -> str | None:
    """Locate whisper-cli: explicit env var, repo tools dir, then PATH."""
    global _BINARY
    with _LOCK:
        if _BINARY and Path(_BINARY).is_file():
            return _BINARY

    candidates: list[Path] = []
    explicit = os.environ.get("WHISPER_CPP_CLI")
    if explicit:
        candidates.append(Path(explicit))
    candidates += [TOOLS_DIR / name for name in _BINARY_NAMES]
    for name in _BINARY_NAMES:
        found = shutil.which(name)
        if found:
            candidates.append(Path(found))

    for path in candidates:
        if path.is_file():
            with _LOCK:
                _BINARY = str(path)
            return str(path)
    return None


def _parse_devices(text: str) -> list[dict]:
    devices = []
    for line in text.splitlines():
        match = _DEVICE.match(line.strip())
        if not match:
            continue
        index = int(match.group(1))
        rest = match.group(2)
        name = rest.split(" (")[0].strip()
        uma = bool(re.search(r"uma:\s*1\b", rest))
        devices.append({"index": index, "name": name, "uma": uma})
    return devices


def devices() -> list[dict]:
    """Vulkan devices reported by whisper-cli (cached for the process)."""
    global _DEVICES
    with _LOCK:
        if _DEVICES is not None:
            return _DEVICES

    cli = find_binary()
    if not cli:
        return []
    try:
        proc = subprocess.run(
            [cli, "--help"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=20,
        )
    except (OSError, subprocess.SubprocessError):
        return []
    found = _parse_devices((proc.stdout or "") + "\n" + (proc.stderr or ""))
    with _LOCK:
        _DEVICES = found
    return found


def pick_device(found: list[dict] | None = None) -> dict | None:
    """Prefer a discrete GPU (uma: 0); allow an explicit index via env."""
    found = devices() if found is None else found
    if not found:
        return None
    override = os.environ.get("WHISPER_CPP_DEVICE")
    if override:
        try:
            index = int(override)
        except ValueError:
            index = -1
        for device in found:
            if device["index"] == index:
                return device
    for device in found:
        if not device["uma"]:
            return device
    return found[0]


def available() -> bool:
    return bool(find_binary()) and bool(devices())


def hint() -> str:
    if not find_binary():
        return ("whisper-cli не найден. Запустите scripts/install-whisper-vulkan.ps1 "
                "или укажите WHISPER_CPP_CLI.")
    if not devices():
        return "whisper-cli найден, но Vulkan-устройства не обнаружены."
    return ""


# --------------------------------------------------------------------------- models

def model_path(name: str, on_progress=None) -> Path:
    """Return the local GGML model, downloading it on first use."""
    filename = MODELS.get(name, name if name.endswith(".bin") else "")
    if not filename:
        raise ValueError(f"Неизвестная модель: {name}")
    path = MODELS_DIR / filename
    if path.is_file() and path.stat().st_size > 0:
        return path

    MODELS_DIR.mkdir(parents=True, exist_ok=True)
    with _DOWNLOAD_LOCK:
        if path.is_file() and path.stat().st_size > 0:
            return path
        url = MODEL_URL.format(name=filename)
        part = path.with_suffix(path.suffix + ".part")
        request = urllib.request.Request(url, headers={"User-Agent": "excel-transcriber"})
        with urllib.request.urlopen(request, timeout=120) as response, \
                open(part, "wb") as handle:
            total = int(response.headers.get("Content-Length") or 0)
            done = 0
            while True:
                chunk = response.read(1 << 20)
                if not chunk:
                    break
                handle.write(chunk)
                done += len(chunk)
                if on_progress and total:
                    on_progress(min(done / total, 0.99),
                                f"Скачивание {filename}: {done / 1e6:.0f} / {total / 1e6:.0f} МБ")
        os.replace(part, path)
    return path


def cached_models() -> list[str]:
    if not MODELS_DIR.is_dir():
        return []
    names = {filename: alias for alias, filename in MODELS.items()}
    found = []
    for path in MODELS_DIR.glob("ggml-*.bin"):
        alias = names.get(path.name)
        if alias and path.stat().st_size > 0:
            found.append(alias)
    return found


# --------------------------------------------------------------------------- audio

def to_wav16k(src: Path, dst: Path) -> float:
    """Decode any supported container with PyAV and write 16 kHz mono s16 WAV."""
    import av

    container = av.open(str(src))
    stream = container.streams.audio[0]
    resampler = av.AudioResampler(format="s16", layout="mono", rate=16000)
    chunks: list[bytes] = []
    frames = 0
    for frame in container.decode(stream):
        for resampled in resampler.resample(frame):
            chunks.append(resampled.to_ndarray().tobytes())
            frames += resampled.samples
    for resampled in resampler.resample(None):
        chunks.append(resampled.to_ndarray().tobytes())
        frames += resampled.samples
    container.close()

    with wave.open(str(dst), "wb") as handle:
        handle.setnchannels(1)
        handle.setsampwidth(2)
        handle.setframerate(16000)
        handle.writeframes(b"".join(chunks))
    return frames / 16000 if frames else 0.0


# --------------------------------------------------------------------------- transcribe

def parse_json(data: dict) -> list[dict]:
    """Convert whisper.cpp JSON into the pipeline's segment format."""
    segments = []
    for item in data.get("transcription") or []:
        text = (item.get("text") or "").strip()
        if not text:
            continue
        offsets = item.get("offsets") or {}
        start = float(offsets.get("from", 0)) / 1000
        end = float(offsets.get("to", start * 1000)) / 1000
        segments.append({"start": round(start, 2), "end": round(end, 2), "text": text})
    return segments


def transcribe(src: Path, model_name: str, language: str, on_progress=None,
               on_log=None) -> dict:
    cli = find_binary()
    if not cli:
        raise RuntimeError(hint())
    found = devices()
    device = pick_device(found)
    if not device:
        raise RuntimeError(hint())

    if on_log:
        on_log(f"Vulkan: {device['name']} (устройство {device['index']})")
    model = model_path(
        model_name,
        on_progress=lambda value, message: on_progress(0.25 * value, message)
        if on_progress else None,
    )

    with tempfile.TemporaryDirectory(prefix="whispercpp-") as tmp:
        wav = Path(tmp) / "audio.wav"
        duration = to_wav16k(src, wav)
        prefix = Path(tmp) / "out"
        lang = "auto" if language in ("", "auto") else language
        cmd = [
            cli,
            "-m", str(model),
            "-f", str(wav),
            "-l", lang,
            "-dev", str(device["index"]),
            "-oj",
            "-of", str(prefix),
            "-pp",
            "-np",
        ]
        started = time.time()
        proc = subprocess.Popen(
            cmd,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            errors="replace",
            bufsize=1,
        )
        tail: list[str] = []
        assert proc.stderr is not None
        for line in proc.stderr:
            tail.append(line.rstrip())
            tail = tail[-20:]
            match = _PROGRESS.search(line)
            if match and on_progress:
                percent = int(match.group(1))
                on_progress(0.25 + 0.75 * percent / 100, f"Vulkan · {percent}%")
        code = proc.wait()
        if code != 0:
            detail = "\n".join(tail[-6:]) or f"код {code}"
            raise RuntimeError(f"whisper-cli завершился с ошибкой: {detail}")

        result_path = prefix.with_suffix(".json")
        if not result_path.is_file():
            raise RuntimeError("whisper-cli не создал JSON с результатом")
        data = json.loads(result_path.read_text(encoding="utf-8"))

    segments = parse_json(data)
    if not segments:
        raise RuntimeError("Речь не распознана: пустой результат")
    elapsed = time.time() - started
    if on_log:
        factor = duration / elapsed if elapsed else 0
        on_log(f"Распознано {len(segments)} фрагментов за {elapsed:.1f} с "
               f"({factor:.1f}× реального времени)")
    return {
        "segments": segments,
        "duration": duration,
        "language": (data.get("result") or {}).get("language") or lang,
        "device": device,
        "elapsed": elapsed,
    }
