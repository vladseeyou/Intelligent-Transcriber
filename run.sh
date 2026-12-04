#!/usr/bin/env sh
set -eu
cd "$(dirname "$0")"

PYTHON="${PYTHON:-python3}"
command -v "$PYTHON" >/dev/null 2>&1 || {
  echo "Python 3.10+ not found. Set PYTHON=/path/to/python and retry." >&2
  exit 1
}

if [ ! -d .venv ]; then
  echo "Creating virtual environment..."
  "$PYTHON" -m venv .venv
fi

# shellcheck disable=SC1091
. .venv/bin/activate
python -m pip install --upgrade pip >/dev/null
python -m pip install -r requirements.txt

echo
echo "QA Interview Transcriber: http://127.0.0.1:8777"
echo "Press Ctrl+C to stop."
echo
exec python -m app.server
