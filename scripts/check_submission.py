"""Check the intended submission (or actual Git index) for common secret leaks.

Never prints secret values. The staged check requires a user-created Git repo.
"""
from pathlib import Path
import re
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
ALLOW = ("app", "simulations", "scripts", "tests", "docs", "examples", "web")
TOP = {"README.md", "Dockerfile", "compose.yaml", "bot.py", ".env.example", ".gitignore",
       ".dockerignore", "requirements.txt", "requirements-dev.txt", "pytest.ini"}
BLOCKED_SUFFIX = {".wav", ".mp3", ".sqlite", ".sqlite3", ".db", ".pyc", ".zip", ".log"}


def allowed(p):
    return (p.as_posix() in TOP or p.parts[0] in ALLOW) and not (
        any(x.startswith(".") or x == "__pycache__" for x in p.parts[1:])
        or p.suffix in BLOCKED_SUFFIX or p.name.startswith(".env") and p.name != ".env.example"
    )


def secrets():
    for file in ROOT.glob(".env*"):
        if file.name == ".env.example" or not file.is_file():
            continue
        for line in file.read_text().splitlines():
            match = re.match(r"^\s*(?:export\s+)?([\w]+)\s*=\s*(.+)$", line)
            if match and re.search(r"KEY|TOKEN|PASSWORD|SECRET", match[1], re.I):
                value = match[2].strip().strip("'\"")
                if len(value) >= 8:
                    yield value.encode()


def main():
    staged = "--staged" in sys.argv
    if staged:
        files = [Path(s) for s in subprocess.check_output(
            ["git", "ls-files", "-z"], cwd=ROOT).decode().split("\0") if s]
    else:
        files = [p.relative_to(ROOT) for p in ROOT.rglob("*") if p.is_file()
                 and allowed(p.relative_to(ROOT))]
    values = list(secrets())
    issues = []
    for p in files:
        if not allowed(p):
            issues.append(f"Unexpected tracked path: {p}")
            continue
        # For publishing, inspect the index, not just the working tree.
        data = (subprocess.check_output(["git", "show", f":{p.as_posix()}"], cwd=ROOT)
                if staged else (ROOT / p).read_bytes())
        if any(value in data for value in values):
            issues.append(f"Local secret found in {p}")
        if len(data) > 35 * 1024 * 1024:
            issues.append(f"Unexpected file over 35 MiB: {p}")
    if issues:
        print("\n".join(issues))
        raise SystemExit(1)
    print(f"Checked {len(files)} {'tracked/index' if staged else 'submission'} files: no known local secret values or disallowed paths found.")


if __name__ == "__main__":
    main()
