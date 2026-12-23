#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
.venv/bin/python -m pytest -q
.venv/bin/python -m simulations.text --scenario all > /dev/null
printf 'All deterministic scenarios passed.\n'
