"""One atomic JSON snapshot per interview, persisted in SQLite."""
import json
import sqlite3
from contextlib import contextmanager
from pathlib import Path


class Store:
    def __init__(self, path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.connect() as db:
            db.execute("PRAGMA journal_mode=WAL")
            db.execute("""CREATE TABLE IF NOT EXISTS interviews (
                id TEXT PRIMARY KEY, status TEXT NOT NULL, record TEXT NOT NULL
            )""")

    @contextmanager
    def connect(self):
        db = sqlite3.connect(self.path, timeout=5)
        try:
            with db:
                yield db
        finally:
            db.close()

    def save(self, interview):
        with self.connect() as db:
            db.execute("""INSERT INTO interviews VALUES (?, ?, ?)
                        ON CONFLICT(id) DO UPDATE SET status=excluded.status, record=excluded.record""",
                       (interview.id, interview.status, json.dumps(interview.record(), ensure_ascii=False)))

    def read(self, session_id):
        with self.connect() as db:
            row = db.execute("SELECT record FROM interviews WHERE id=?", (session_id,)).fetchone()
        return json.loads(row[0]) if row else None

    def latest(self):
        with self.connect() as db:
            row = db.execute("SELECT record FROM interviews ORDER BY rowid DESC LIMIT 1").fetchone()
        return json.loads(row[0]) if row else None
