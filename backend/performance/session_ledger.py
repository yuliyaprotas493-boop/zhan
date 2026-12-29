"""Isolated transport for the *original* BudgetLedger SQL and accounting rules.

One instance per private, stable local database. No cross-fork connection use.
An owner must call detach() after draining handlers. Never copy a live DB file.
"""
from contextlib import contextmanager
import os
import sqlite3
import stat
from threading import RLock

from miniswe_adapter.budget_ledger import BudgetLedger
from performance.wakeup_proxy import WakeBudgetProxy


class SessionLedger(BudgetLedger):
    """One connection, serialized transactions. No transaction spans two operations."""
    reuse_snapshots = False

    def __init__(self, *args, **kwargs):
        self._guard = RLock()
        self._pid = os.getpid()
        self._db = self._identity = self._cached = None
        self._detached = self._broken = False
        self.hits = 0
        try:
            super().__init__(*args, **kwargs)
        except BaseException:
            self.detach()
            raise

    def _owner(self):
        if self._pid != os.getpid():
            raise RuntimeError("ledger cannot be inherited by another process")

    def _check(self):
        if self._broken:
            raise RuntimeError("ledger requires reconciliation")
        s = os.stat(self.path, follow_symlinks=False)
        if not stat.S_ISREG(s.st_mode) or s.st_nlink != 1:
            raise RuntimeError("not a private regular ledger")
        identity = s.st_dev, s.st_ino
        if self._identity is not None and self._identity != identity:
            raise RuntimeError("ledger replaced")
        self._identity = identity

    def _open(self):
        if sqlite3.threadsafety == 0:
            raise RuntimeError("SQLite does not support threaded use")
        if os.path.lexists(self.path):
            self._check()
        db = self._db = sqlite3.connect(self.path, timeout=30, isolation_level=None,
                                        check_same_thread=False)
        self._check()
        db.row_factory = sqlite3.Row
        if db.execute("PRAGMA journal_mode=WAL").fetchone()[0].lower() != "wal":
            raise RuntimeError("WAL unavailable")
        db.execute("PRAGMA synchronous=FULL")
        if db.execute("PRAGMA synchronous").fetchone()[0] != 2:
            raise RuntimeError("FULL sync unavailable")

    @contextmanager
    def _transaction(self, *, init=False, read=False):
        self._owner()
        with self._guard:
            if init:
                self._open()
            else:
                self._check()
            if self._detached:
                # Late receipts and final verification go through the original,
                # fresh-connection implementation even after proxy shutdown.
                with super()._transaction(read=read) as db:
                    yield db
                return
            db = self._db
            if not read:
                self._cached = None
            db.execute("BEGIN" if read else "BEGIN IMMEDIATE")
            try:
                yield db
                db.commit()
            except BaseException:
                self._cached = None
                try:
                    db.rollback()
                except BaseException:
                    self._broken = True
                    raise
                raise

    def snapshot(self):
        if not self.reuse_snapshots:
            return super().snapshot()
        self._owner()
        with self._guard:
            if self._detached:
                return super().snapshot()
            self._check()
            # Compare on this same connection *before* the read. An external
            # commit racing a miss can cause an extra miss, never label an old
            # result with a newer version. All local writes invalidate above.
            version = self._db.execute("PRAGMA data_version").fetchone()[0]
            if self._cached is not None and self._cached[0] == version:
                self.hits += 1
                return self._cached[1].copy()
            result = super().snapshot()
            self._cached = version, result.copy()
            return result

    def detach(self):
        self._owner()
        with self._guard:
            self._cached = None
            if self._db is not None:
                self._db.close()
                self._db = None
            self._detached = True


class VersionLedger(SessionLedger):
    """Optional observation reuse only. Reserve/settle never consult this cache."""
    reuse_snapshots = True


class SessionProxy(WakeBudgetProxy):
    """Host must supply SessionLedger at the BudgetProxy ledger creation site."""

    def _detach(self):
        if isinstance(getattr(self, "ledger", None), SessionLedger):
            self.ledger.detach()

    def __init__(self, *args, **kwargs):
        try:
            super().__init__(*args, **kwargs)
        except BaseException:
            self._detach()
            raise

    def start(self):
        try:
            return super().start()
        except BaseException:
            if self._closed:
                self._detach()
            raise

    def _snapshot_after_drain(self):
        self._detach()
        return super()._snapshot_after_drain()

    def stop(self):
        try:
            super().stop()
        finally:
            if self._closed:
                self._detach()
