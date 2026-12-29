#!/usr/bin/env python3
"""本机停机升级，所有旧程序必须已停止，全部预留必须已独立核清。

--data-dir 为原 0700 目录。--approval 为目录外、独立 0700 目录内的 0600 JSON。
仅含 dataDir（原绝对路径）、identity（原标记）、ledgerSha256（独立留存的
停机结清版 account.sqlite3 文件 SHA-256）、offline 和 reconciled（均为 true）。
管理员对独立凭据的来源和时效负责。严禁现场用待核账本生成批准文件。
中途断电后保持停机，保留原账与凭据，原命令重跑。完成后重复申请会拒绝。
"""
import argparse
from contextlib import closing, contextmanager
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import sqlite3
import stat
import sys
import tempfile

if __name__ == "__main__" and sys.flags.isolated:
    sys.path.insert(0, str(Path(__file__).resolve().parent))

from durable_files import sync_directory
import spend_account as account
import spend_history as history
from spend_limits import BudgetError


def _private(path, *, directory=False, legacy=False):
    info = path.lstat()
    modes = (0o700,) if directory else (0o600, 0o640, 0o644) if legacy else (0o600,)
    if (path.resolve(strict=True) != path or info.st_uid != os.getuid()
            or stat.S_IMODE(info.st_mode) not in modes
            or not (stat.S_ISDIR(info.st_mode) if directory else
                    stat.S_ISREG(info.st_mode) and info.st_nlink == 1)):
        raise BudgetError("private local files required")
    return info


def _unique(pairs):
    obj = dict(pairs)
    if len(obj) != len(pairs):
        raise BudgetError("duplicate approval key")
    return obj


def _approval(root, path):
    _private(path.parent, directory=True)
    if path.is_relative_to(root) or _private(path).st_size > 8192:
        raise BudgetError("independent approval required")
    raw = path.read_bytes()
    data = json.loads(raw.decode("utf8"), object_pairs_hook=_unique)
    if (not isinstance(data, dict)
            or set(data) != {"dataDir", "identity", "ledgerSha256", "offline", "reconciled"}
            or data["offline"] is not True or data["reconciled"] is not True
            or data["dataDir"] != str(root)
            or not re.fullmatch("[0-9a-f]{32}", data["identity"])
            or not re.fullmatch("[0-9a-f]{64}", data["ledgerSha256"])):
        raise BudgetError("explicit offline reconciliation required")
    return data, "upgrading:" + data["identity"] + ":" + hashlib.sha256(raw).hexdigest()


def _closed(path):
    if any(os.path.lexists(str(path) + suffix) for suffix in ("-wal", "-shm", "-journal")):
        raise BudgetError("incomplete offline snapshot")


def _state(root, approved):
    data, guard = approved
    marker = root / account.MARKER
    info = _private(marker, legacy=True)
    if info.st_size not in (32, len(guard)):
        raise BudgetError("not a legacy account")
    text = marker.read_text(encoding="ascii")
    witness = root / history.FILE
    _closed(witness)
    if text == data["identity"] and not os.path.lexists(witness):
        return "legacy"
    if text != guard or stat.S_IMODE(info.st_mode) != 0o600:
        raise BudgetError("unapproved generation")
    if os.path.lexists(witness):
        _private(witness)
        return "published"
    return "blocked"


def _schema(db, published):
    version = db.execute("PRAGMA user_version").fetchone()[0]
    if version not in (1, 2, 3):
        raise BudgetError("unsupported legacy version")
    # Reuse the shipped migrations to check constraints, indexes and triggers.
    with closing(sqlite3.connect(":memory:")) as expected:
        expected.executescript(account.SCHEMA)
        if version >= 2:
            account.limits.install(expected, dict(requests={}, projects={}, rules={"x": "{}"} if version == 3 else {}))
        query = "SELECT type,name,tbl_name,sql FROM main.sqlite_schema ORDER BY type,name"
        if list(map(tuple, db.execute(query))) != list(expected.execute(query)):
            raise BudgetError("incomplete legacy schema")
        if published:
            expected.execute("ATTACH ':memory:' AS witness")
            history.create(expected)
            query = query.replace("main.", "witness.")
            if (list(map(tuple, db.execute(query))) != list(expected.execute(query))
                    or db.execute("PRAGMA witness.integrity_check").fetchone()[0] != "ok"):
                raise BudgetError("invalid witness schema")
    if (db.execute("PRAGMA main.integrity_check").fetchone()[0] != "ok"
            or db.execute("PRAGMA main.foreign_key_check").fetchone()
            or not 1 <= db.execute("SELECT count(*) FROM prices").fetchone()[0] <= 4096):
        raise BudgetError("invalid ledger")


def _checked(db, data, published):
    _schema(db, published)
    row = account._balance(db)
    if (row["identity"] != data["identity"] or row["held"] != 0
            or row["cap"] > account.MAX_AMOUNT
            or db.execute("SELECT coalesce(sum(actual),0) FROM charges").fetchone()[0] != row["spent"]):
        raise BudgetError("balance mismatch")
    for charge in db.execute("SELECT * FROM charges"):
        if (charge["actual"] is None or not re.fullmatch("[0-9a-f]{64}", charge["evidence"])
                or not 1 <= charge["revision"] <= row["revision"]
                or max(charge["actual"], charge["reserved"]) > account.MAX_AMOUNT):
            raise BudgetError("unconfirmed settlement")
    return row


def _replace(root, work, text):
    path = work / "marker"
    with path.open("xb") as target:
        os.fchmod(target.fileno(), 0o600)
        target.write(text.encode("ascii"))
        target.flush()
        os.fsync(target.fileno())
    os.replace(path, root / account.MARKER)
    sync_directory(root)


@contextmanager
def _locked(root, approval, approved, state, witness):
    ledger = root / account.ACCOUNT / "account.sqlite3"
    history.require_local((root, _private(root, directory=True)),
                          (ledger.parent, _private(ledger.parent, directory=True)),
                          (ledger, _private(ledger, legacy=True)), (witness, _private(witness)))
    _closed(ledger)
    # Keep the raw descriptor open until SQLite closes. Closing any descriptor
    # for this inode would drop the process's POSIX database locks.
    with ledger.open("rb") as raw, closing(sqlite3.connect(
            ledger.as_uri() + "?mode=rw", uri=True, isolation_level=None, timeout=0)) as db:
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA trusted_schema=OFF")
        db.execute("ATTACH DATABASE ? AS witness", (witness.as_uri() + "?mode=rw",))
        for name in ("main", "witness"):
            if db.execute(f"PRAGMA {name}.journal_mode").fetchone()[0] != "delete":
                raise BudgetError("local rollback journals required")
            db.execute(f"PRAGMA {name}.synchronous=FULL")
        db.execute("BEGIN EXCLUSIVE")
        if (not os.path.samestat(os.fstat(raw.fileno()), _private(ledger, legacy=True))
                or _approval(root, approval) != approved or _state(root, approved) != state
                or hashlib.file_digest(raw, "sha256").hexdigest() != approved[0]["ledgerSha256"]):
            raise BudgetError("offline evidence changed")
        row = _checked(db, approved[0], state == "published")
        yield db, row
        db.commit()


def upgrade(root, approval):
    if any(key in os.environ for key in ("SSH_CONNECTION", "SSH_CLIENT", "SSH_TTY", "SSH_ORIGINAL_COMMAND")):
        raise BudgetError("local administration only")
    root, approval = Path(root), Path(approval)
    _private(root, directory=True)
    fd = os.open(root, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        approved = _approval(root, approval)
        state = _state(root, approved)
        with tempfile.TemporaryDirectory(prefix=".upgrade-", dir=root) as tmp:
            work = Path(tmp)
            final = root / history.FILE
            if state != "published":
                staged = work / history.FILE
                staged.touch(mode=0o600, exist_ok=False)
                with _locked(root, approval, approved, state, staged) as (db, row):
                    history.create(db)
                    history.policy(db)
                    for invocation, in db.execute("SELECT invocation FROM main.charges"):
                        history.reserve(db, invocation)
                    history.require(db, row)
                    if state == "legacy":
                        _replace(root, work, approved[1])
                # No old/new client accepts the guard. Only publish committed
                # data, then independently reopen and verify before activation.
                if os.path.lexists(final):
                    raise BudgetError("unexpected witness")
                os.rename(staged, final)
                sync_directory(root)
            with _locked(root, approval, approved, "published", final) as (db, row):
                history.require(db, row)
                _replace(root, work, history.PREFIX + row["identity"])
    finally:
        os.close(fd)


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--data-dir", required=True)
    parser.add_argument("--approval", required=True)
    args = parser.parse_args()
    try:
        upgrade(args.data_dir, args.approval)
    except (ValueError, OSError, sqlite3.Error, TypeError, RecursionError, OverflowError):
        print('{"state":"unconfirmed"}')
        return 1
    print('{"state":"upgraded"}')
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
