#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
MODE="${1:-text}"
if [[ $# -gt 0 ]]; then shift; fi
case "$MODE" in
  text|frames|live|audio|converse|voice_converse|pauses) exec .venv/bin/python -m "simulations.$MODE" "$@" ;;
  *) echo "Usage: scripts/simulate.sh {text|frames|live|audio|converse|voice_converse|pauses} [options]" >&2; exit 2 ;;
esac
