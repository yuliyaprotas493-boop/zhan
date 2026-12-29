"""Continuity witness for the local account, outside its restore directory.

Charges remain authoritative. The attached file never grants a hold and is
never rebuilt by reading a damaged account. Each intentional transition writes
both files in one SQLite rollback-journal transaction on one local filesystem.
Restoring both files and the marker together cannot be detected locally.
"""
import os
from pathlib import Path
import re
import stat

from durable_files import sync_directory
from spend_limits import BudgetError

FILE = ".spend-history.sqlite3"
PREFIX = "h1:"


def identity(root, marker_name, account_name):
    root = Path(root)
    path = root / marker_name
    try:
        info = path.lstat()
    except FileNotFoundError:
        if any(os.path.lexists(root / name) for name in (account_name, FILE)):
            raise BudgetError("missing budget marker") from None
        return None
    if not stat.S_ISREG(info.st_mode) or info.st_size not in (32, 32 + len(PREFIX)):
        raise BudgetError("invalid budget marker")
    text = path.read_text(encoding="ascii")
    value = text.removeprefix(PREFIX)
    if not re.fullmatch("[0-9a-f]{32}", value):
        raise BudgetError("invalid budget identity")
    if text == value and os.path.lexists(root / FILE):
        raise BudgetError("inconsistent budget generation")
    return value


def _mount_id(path, expected):
    # Linux O_PATH avoids opening a second data handle whose close could
    # release this process's SQLite record locks.
    fd = os.open(path, os.O_PATH | os.O_NOFOLLOW)
    try:
        if not os.path.samestat(os.fstat(fd), expected):
            raise BudgetError("account path changed")
        info = Path(f"/proc/self/fdinfo/{fd}").read_text(encoding="ascii")
        match = re.search(r"^mnt_id:[ \t]+([0-9]+)$", info, re.MULTILINE)
        if not match:
            raise BudgetError("account mount unavailable")
        return int(match[1])
    finally:
        os.close(fd)


def require_local(*entries):
    # OverlayFS can report distinct devices for directories and regular
    # files. In that case require affirmative proof of one kernel mount.
    if len({meta.st_dev for _, meta in entries}) == 1:
        return
    try:
        if hasattr(os, "O_PATH") and len({_mount_id(*entry) for entry in entries}) == 1:
            return
    except OSError as exc:
        raise BudgetError("account mount unavailable") from exc
    raise BudgetError("one local filesystem required")


def attach(db, directory, marker, mode):
    root = directory.parent
    modern = (root / marker).read_text(encoding="ascii").startswith(PREFIX)
    if not modern:
        # A pre-witness ledger is readable for reconciliation, never
        # silently endorsed on the basis of a possibly old account file.
        if mode != "ro":
            raise BudgetError("legacy account requires reconciliation")
        return
    path = root / FILE
    if mode == "rwc":
        path.touch(mode=0o600, exist_ok=False)
        sync_directory(root)
    meta = path.lstat()
    if (not stat.S_ISREG(meta.st_mode) or meta.st_uid != os.getuid() or meta.st_nlink != 1
            or meta.st_mode & 0o077):
        raise BudgetError("private account witness required")
    ledger = directory / "account.sqlite3"
    require_local((directory, directory.stat()), (root, root.stat()),
                  (ledger, ledger.lstat()), (path, meta))
    db.execute("ATTACH DATABASE ? AS witness", (path.as_uri() + "?mode=" + mode,))
    for schema in ("main", "witness"):
        if db.execute(f"PRAGMA {schema}.journal_mode").fetchone()[0] != "delete":
            raise BudgetError("atomic local journals required")
    db.execute("PRAGMA witness.synchronous=FULL")


def create(db):
    db.execute("""CREATE TABLE witness.authority (
        id INTEGER PRIMARY KEY CHECK(id=1), identity TEXT NOT NULL,
        revision INTEGER NOT NULL, unit TEXT NOT NULL, cap INTEGER NOT NULL) STRICT""")
    db.execute("""CREATE TABLE witness.events (
        invocation TEXT PRIMARY KEY, scope TEXT, stage TEXT, step TEXT, published INTEGER,
        fingerprint TEXT NOT NULL, route TEXT NOT NULL, revision INTEGER NOT NULL,
        reserved INTEGER NOT NULL, created INTEGER NOT NULL,
        actual INTEGER, evidence TEXT, settled INTEGER) STRICT""")


def policy(db):
    db.execute("""INSERT OR REPLACE INTO witness.authority
                  SELECT id, identity, revision, unit, cap FROM main.balance""")


def _fields(db):
    version = db.execute("PRAGMA user_version").fetchone()[0]
    return dict(scope="c.scope", stage="c.stage" if version >= 3 else "NULL",
                step="c.step" if version >= 3 else "NULL", published="c.published" if version >= 2 else "NULL",
                fingerprint="c.fingerprint", route="c.route", revision="c.revision", reserved="c.reserved",
                created="c.created", actual="c.actual", evidence="c.evidence", settled="c.settled")


def reserve(db, invocation):
    fields = _fields(db)
    result = db.execute(f"""INSERT INTO witness.events (invocation,{','.join(fields)})
        SELECT c.invocation,{','.join(fields.values())} FROM main.charges c WHERE c.invocation=?""", (invocation,))
    if result.rowcount != 1:
        raise BudgetError("missing original reservation")


def publish(db, invocation):
    result = db.execute("UPDATE witness.events SET published=1 WHERE invocation=? AND published=0", (invocation,))
    if result.rowcount != 1:
        raise BudgetError("unconfirmed budget publication")


def withdraw(db, invocation):
    result = db.execute("""DELETE FROM witness.events WHERE invocation=? AND actual IS NULL
                           AND published IS NOT 1""", (invocation,))
    if result.rowcount != 1:
        raise BudgetError("missing original reservation")


def settle(db, invocation):
    result = db.execute("""UPDATE witness.events SET (actual,evidence,settled) =
        (SELECT actual,evidence,settled FROM main.charges WHERE invocation=?)
        WHERE invocation=? AND actual IS NULL""", (invocation, invocation))
    if result.rowcount != 1:
        raise BudgetError("unconfirmed settlement")


def matches(db, balance):
    if "witness" not in {row[1] for row in db.execute("PRAGMA database_list")}:
        return False
    held, spent = db.execute("""SELECT COALESCE(SUM(CASE WHEN actual IS NULL THEN reserved ELSE 0 END),0),
                                       COALESCE(SUM(actual),0) FROM main.charges""").fetchone()
    if held != balance["held"] or spent != balance["spent"]:
        return False
    state = db.execute("SELECT identity,revision,unit,cap FROM witness.authority WHERE id=1").fetchone()
    if not state or tuple(state) != tuple(balance[name] for name in ("identity", "revision", "unit", "cap")):
        return False
    if db.execute("SELECT (SELECT count(*) FROM main.charges) <> (SELECT count(*) FROM witness.events)").fetchone()[0]:
        return False
    changed = " OR ".join(f"w.{key} IS NOT {field}" for key, field in _fields(db).items())
    return not db.execute(f"""SELECT 1 FROM main.charges c LEFT JOIN witness.events w USING(invocation)
                              WHERE w.invocation IS NULL OR {changed} LIMIT 1""").fetchone()


def require(db, balance):
    if not matches(db, balance):
        raise BudgetError("account history requires reconciliation")
