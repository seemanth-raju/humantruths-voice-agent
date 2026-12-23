#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
while [[ $# -gt 0 ]]; do
  case "$1" in
    --record) export DEMO_RECORD_AUDIO=1; echo "Local demo recording enabled. Use only your own consenting test audio." ;;
    --english) export INTERVIEW_LANGUAGE=en ;;
    *) echo "Usage: scripts/run.sh [--record] [--english]" >&2; exit 2 ;;
  esac
  shift
done
PORT="${PORT:-7860}"
echo "Pipecat playground: http://127.0.0.1:${PORT}/client/"
echo "Live audio-file test: http://127.0.0.1:${PORT}/test/"
echo "English mic test: http://127.0.0.1:${PORT}/english"
exec .venv/bin/python -m uvicorn app.server:app --host 127.0.0.1 --port "$PORT"
