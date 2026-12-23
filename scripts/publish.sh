#!/usr/bin/env bash
# Run in your own terminal after reviewing the files. Does not publish publicly.
set -euo pipefail
cd "$(dirname "$0")/.."
if ! git rev-parse --is-inside-work-tree >/dev/null 2>&1; then
  git init -b main
fi
if git remote get-url origin >/dev/null 2>&1; then
  echo "An origin already exists; inspect it with git remote -v and push manually." >&2
  exit 1
fi
for path in .env .env.local data/interviews.sqlite3 data/simulations/test.wav .venv/bin/python; do
  git check-ignore -q -- "$path" || { echo "Expected ignored path: $path" >&2; exit 1; }
done
test -s examples/walkthrough.mp4 || echo "Note: no examples/walkthrough.mp4; link the walkthrough video in the README instead." >&2
.venv/bin/python scripts/check_submission.py
git add -- .gitignore .dockerignore .env.example README.md Dockerfile compose.yaml bot.py requirements.txt requirements-dev.txt pytest.ini app simulations scripts tests docs examples web
.venv/bin/python scripts/check_submission.py --staged
git status --short
read -r -p "Commit and create a PRIVATE GitHub repository? [y/N] " answer
[[ "$answer" == y || "$answer" == Y ]] || exit 1
git commit -m "Complete Pipecat multilingual research interview take-home"
gh repo create humantruths-voice-agent --private --source=. --remote=origin --push
