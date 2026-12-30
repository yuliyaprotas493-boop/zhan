"""Owner-only, offline Feishu binding journal. No credentials, tokens or network."""
from contextlib import contextmanager
import fcntl
from hashlib import sha256
import json
import os
import re
import secrets
import stat
import time


FILE = "feishu-binding-v1.jsonl"
MAX_SIZE = 128 * 1024


def require(ok):
    if not ok:
        raise ValueError("invalid binding")


def unique(pairs):
    data = dict(pairs)
    require(len(data) == len(pairs))
    return data


def digest(value):
    return sha256(value.encode()).hexdigest()


def transition(previous, event):
    at = event["at"]
    require(type(at) is int and 0 < at <= 253402300799)
    if previous:
        require(at >= previous["at"])
    if event["op"] == "prepare":
        require(not previous or previous["op"] == "revoke" or previous["until"] <= at)
        require(set(event) == {"op", "at", "until", "app", "chat", "generation"}
                and type(event["until"]) is int and at < event["until"] <= at+86400
                and re.fullmatch("[0-9a-f]{32}", event["generation"])
                and all(re.fullmatch("[0-9a-f]{64}", event[k]) for k in ("app", "chat")))
        return dict(event, prepared=at, verified=None, revoked=None)
    require(set(event) == {"op", "at"} and previous and previous["op"] != "revoke")
    if event["op"] == "verify":
        require(previous["op"] == "prepare" and at < previous["until"])
        return dict(previous, **event, verified=at)
    require(event["op"] == "revoke")
    return dict(previous, **event, revoked=at)


def status(record, now):
    if not record:
        return "unbound"
    require(record["at"] <= now)
    if record["revoked"] is not None:
        return "revoked"
    if now >= record["until"]:
        return "expired"
    return "verified" if record["verified"] else "pending"


class Binding:
    def __init__(self, path, directory):
        self.path = path
        self.fd = directory

    def check_directory(self):
        info = os.fstat(self.fd)
        require(self.path.is_absolute() and self.path.resolve(strict=True) == self.path
                and os.path.samestat(self.path.lstat(), info) and stat.S_ISDIR(info.st_mode)
                and info.st_uid == os.geteuid() and stat.S_IMODE(info.st_mode) == 0o700)
        return info

    @contextmanager
    def locked(self, *, write=False, wait=True):
        lock = fcntl.LOCK_EX if write else fcntl.LOCK_SH
        fcntl.flock(self.fd, lock if wait else lock | fcntl.LOCK_NB)
        try:
            self.check_directory()
            yield
        finally:
            fcntl.flock(self.fd, fcntl.LOCK_UN)

    def _read(self):
        return self.read_locked()[:2]

    def read_locked(self):
        """Caller holds the directory lock. Preserve bytes for revision checks."""
        try:
            before = os.stat(FILE, dir_fd=self.fd, follow_symlinks=False)
        except FileNotFoundError:
            return None, None, b""
        require(stat.S_ISREG(before.st_mode) and before.st_uid == os.geteuid()
                and stat.S_IMODE(before.st_mode) == 0o600 and before.st_nlink == 1
                and 0 < before.st_size <= MAX_SIZE)
        fd = os.open(FILE, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=self.fd)
        with os.fdopen(fd, "rb") as f:
            require(os.path.samestat(before, os.fstat(fd)))
            raw = f.read(MAX_SIZE+1)
        after = os.stat(FILE, dir_fd=self.fd, follow_symlinks=False)
        require(os.path.samestat(before, after) and before.st_ctime_ns == after.st_ctime_ns
                and len(raw) == before.st_size and raw.endswith(b"\n"))
        record = None
        for line in raw.splitlines():
            record = transition(record, json.loads(line.decode("ascii"), object_pairs_hook=unique))
        return record, before, raw

    def _append(self, previous, info, event):
        current = transition(previous, event)
        data = (json.dumps(event, separators=(",", ":")) + "\n").encode()
        # Leave space to verify and revoke this registration at the cap.
        size = info.st_size if info else 0
        require(size + len(data) + (256 if event["op"] == "prepare" else 0) <= MAX_SIZE)
        flags = os.O_WRONLY | os.O_NOFOLLOW | os.O_APPEND | os.O_NONBLOCK
        if info is None:
            flags |= os.O_CREAT | os.O_EXCL
        self.check_directory()
        fd = os.open(FILE, flags, 0o600, dir_fd=self.fd)
        try:
            if info:
                require(os.path.samestat(info, os.fstat(fd)) and info.st_ctime_ns == os.fstat(fd).st_ctime_ns)
            require(os.write(fd, data) == len(data))
            os.fsync(fd)
            os.fsync(self.fd)
        finally:
            os.close(fd)
        self.check_directory()
        require(self._read()[0] == current)

    def prepare_locked(self, previous, info, app_digest, chat_digest, minutes, now):
        require(type(minutes) is int and 1 <= minutes <= 1440)
        self._append(previous, info, dict(op="prepare", at=now, until=now+60*minutes,
                                          app=app_digest, chat=chat_digest, generation=secrets.token_hex(16)))

    def prepare(self, app, chat, minutes):
        with self.locked(write=True):
            self.prepare_locked(*self._read(), digest(app), digest(chat), minutes, int(time.time()))

    def revoke_locked(self, previous, info, now):
        if not previous or previous["op"] == "revoke":
            return False
        self._append(previous, info, dict(op="revoke", at=now))
        return True

    def revoke(self):
        with self.locked(write=True):
            return self.revoke_locked(*self._read(), int(time.time()))

    @staticmethod
    def projection(r, now):
        return dict(schema="zhan.feishu-binding/v1", checkedAt=now, status=status(r, now),
                    appTag=r["app"][:12] if r else None, chatTag=r["chat"][:12] if r else None,
                    preparedAt=r and r["prepared"], expiresAt=r and r["until"],
                    verifiedAt=r and r["verified"], revokedAt=r and r["revoked"])

    def snapshot(self):
        with self.locked():
            return self.projection(self._read()[0], int(time.time()))

    def match(self, app, chat, expected):
        with self.locked():
            record, _ = self._read()
            if (status(record, time.time()) == expected and record
                    and record["app"] == digest(app) and record["chat"] == digest(chat)):
                return record

    @contextmanager
    def guard(self, record):
        """Check before TLS and again around the request, never across a response wait."""
        with self.locked():
            current, _ = self._read()
            require(current == record and status(current, time.time()) in ("pending", "verified"))
            yield

    def confirm(self, record):
        with self.locked(write=True):
            current, info = self._read()
            require(current == record)
            self._append(current, info, dict(op="verify", at=int(time.time())))
