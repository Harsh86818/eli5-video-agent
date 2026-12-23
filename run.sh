#!/usr/bin/env bash
set -e

echo "========================================"
echo "  ELI5 Explainer Video Agent Launcher"
echo "========================================"

if ! command -v python3 >/dev/null 2>&1; then
  echo "[ERROR] Python 3 is required. Install Python 3.10+ first."
  exit 1
fi

if ! command -v ffmpeg >/dev/null 2>&1; then
  echo "[WARNING] FFmpeg not found. Install it (e.g., brew install ffmpeg / sudo apt install ffmpeg)."
fi

if [ ! -d ".venv" ]; then
  echo "Creating private virtual environment..."
  python3 -m venv .venv
fi

source .venv/bin/activate
pip install -q -r requirements.txt

echo "Open http://127.0.0.1:8000 in your browser"
uvicorn app:app --host 127.0.0.1 --port 8000
