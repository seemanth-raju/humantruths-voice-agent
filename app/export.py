"""Export a saved call record as JSON; latest session by default."""
import argparse
import json
import os
from app.storage import Store

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--db", default=os.getenv("DATABASE_PATH", "data/interviews.sqlite3"))
    parser.add_argument("--id")
    args = parser.parse_args()
    store = Store(args.db)
    record = store.read(args.id) if args.id else store.latest()
    if not record:
        parser.exit(1, "No call record found.\n")
    print(json.dumps(record, ensure_ascii=False, indent=2))

if __name__ == "__main__":
    main()
