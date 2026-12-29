"""Experimental single-file organization snapshot + append journal. No budget data.

Use only in a fresh, exclusive, host-owned scratch root. A new format requires
explicit reader migration. Never open the legacy state in this module.
"""
import io
import json
from pathlib import Path
import sqlite3

from genorg.org_base import SCHEMA


class StateJournal:
    def __init__(self, root, formatter):
        self.path = Path(root)/"experiment.sqlite3"
        if self.path.is_symlink() or (Path(root)/"organization-state.json").exists():
            raise ValueError("isolated journal root required")
        self.formatter = formatter
        self.db = sqlite3.connect(self.path,isolation_level=None,timeout=5)
        try:
            if self.db.execute("PRAGMA journal_mode=WAL").fetchone()[0]!="wal":
                raise RuntimeError("WAL required")
            self.db.execute("PRAGMA synchronous=FULL")
            if self.db.execute("PRAGMA synchronous").fetchone()!=(2,):
                raise RuntimeError("FULL required")
            self.db.executescript("""
              BEGIN IMMEDIATE;
              CREATE TABLE IF NOT EXISTS state(id INTEGER PRIMARY KEY CHECK(id=1),
                revision INTEGER NOT NULL, seq INTEGER NOT NULL, raw BLOB NOT NULL);
              CREATE TABLE IF NOT EXISTS events(seq INTEGER PRIMARY KEY, raw BLOB NOT NULL);
              COMMIT;
            """)
        except BaseException:
            self.db.close()
            raise

    def close(self):
        self.db.close()

    def load(self):
        row = self.db.execute("SELECT revision,seq,raw FROM state WHERE id=1").fetchone()
        if not row:
            return None
        doc = json.loads(row[2])
        if (doc["schema"],doc["revision"],doc["seq"])!=(SCHEMA,*row[:2]):
            raise ValueError("invalid checkpoint")
        return doc

    def save(self, doc, events):
        # Never mutate the caller's revision on rollback or ambiguous commit.
        if doc["schema"]!=SCHEMA or type(doc["revision"]) is not int or type(doc["seq"]) is not int:
            raise ValueError("schema")
        # Freeze the exact bytes before taking the single SQLite writer slot.
        # A concurrent commit during encoding is rejected by the in-tx CAS.
        expected, end = doc["revision"], doc["seq"]
        start = end - len(events)
        snapshot = dict(doc, revision=expected + 1)
        options = dict(ensure_ascii=False, indent=1, sort_keys=True)
        encode = getattr(self.formatter, "encode_checkpoint", None)
        if encode is not None:
            checkpoint = encode(snapshot, **options)
        else:
            buffer = io.StringIO()
            self.formatter.dump(snapshot, buffer, **options)
            checkpoint = buffer.getvalue().encode()
        rows = []
        for i, event in enumerate(events, start + 1):
            if type(event["seq"]) is not int or event["seq"] != i:
                raise ValueError("event gap")
            rows.append((i, (json.dumps(event, ensure_ascii=False, sort_keys=True)+"\n").encode()))
        cursor = self.db.cursor()
        cursor.execute("BEGIN IMMEDIATE")
        try:
            rev, seq = cursor.execute("SELECT revision,seq FROM state WHERE id=1").fetchone() or (0, 0)
            if (rev, seq) != (expected, start):
                raise ValueError("stale revision or missing event")
            cursor.execute("INSERT OR REPLACE INTO state VALUES(1,?,?,?)",
                           (rev + 1, end, checkpoint))
            cursor.executemany("INSERT INTO events VALUES(?,?)", rows)
            self.db.commit()
        except BaseException:
            self.db.rollback()
            raise
        doc["revision"] = rev+1

    def evidence(self):
        self.db.execute("BEGIN")
        try:
            if self.db.execute("PRAGMA integrity_check").fetchall()!=[("ok",)]:
                raise ValueError("invalid database")
            doc = self.load()
            state = self.db.execute("SELECT raw FROM state WHERE id=1").fetchone()
            rows = list(self.db.execute("SELECT seq,raw FROM events ORDER BY seq"))
            if (len(rows)!=(doc["seq"] if doc else 0)
                    or any(k!=i or json.loads(raw)["seq"]!=i for i,(k,raw) in enumerate(rows,1))):
                raise ValueError("incomplete journal")
            return (state[0] if state else b""),b"".join(r[1] for r in rows)
        finally:
            self.db.rollback()
