#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
PYTHON="${PYTHON:-python3.11}"
[[ -d .venv ]] || "$PYTHON" -m venv .venv
if command -v uv >/dev/null 2>&1; then
  uv pip install --python .venv/bin/python -r requirements-dev.txt
else
  .venv/bin/python -m pip --version >/dev/null 2>&1 || .venv/bin/python -m ensurepip
  .venv/bin/python -m pip install -r requirements-dev.txt
fi
if [[ ! -e .env ]]; then
  (umask 077; cp .env.example .env)
fi
chmod 600 .env
printf '\nSetup complete. Add provider credentials to .env for live tests.\n'
