#!/usr/bin/env python3
"""Accept a live bridge event only for a turn already recorded by the memory hook."""
import json
import sqlite3
import sys
from contextlib import closing
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from lib.common import HISTORY_FILE, append_history_entries
from lib.telegram_history import completed_entries


def main():
    event = json.load(sys.stdin)
    index = HISTORY_FILE.with_name("telegram-receipts.sqlite3")
    if not index.is_file():
        return
    with closing(sqlite3.connect(index.as_uri() + "?mode=ro", uri=True)) as db:
        registered = db.execute("SELECT 1 FROM receipts WHERE thread=? AND turn=? AND saved=1 LIMIT 1",
                                (event["thread_id"], event["turn_id"])).fetchone()
    if registered:
        entries = completed_entries(event["item"])
        for entry in entries:
            entry["timestamp"] = event["timestamp"]
        append_history_entries(entries, event)


if __name__ == "__main__":
    main()
