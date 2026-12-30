"""Owner-only local Feishu registration. No environment, credentials or network."""
from contextlib import contextmanager
from hashlib import sha256
import importlib.util
import os
from pathlib import Path
import re
from secrets import token_hex
from threading import Lock
import time
import weakref

from batch2_protocol import digest, Refusal
from .dialogue_store import check, Conflict
from .snapshot_selection import _owner

_IDS = "请同时提供格式正确的飞书应用编号和群编号，或同时留空。"
_BAD = "请核对登记时长、群标签和操作。"
_STALE = "飞书登记已有变化或操作已过期，请刷新后重新核对。"
_BUSY = "绑定记录正忙，请稍后重试。"
_INVALID = "请核对本机飞书目录权限和原始绑定记录。"
_DIR = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_NONBLOCK
_ERRORS = (OSError, ValueError, TypeError, KeyError, RuntimeError, OverflowError)


def _load_binding():
    root = Path(__file__).resolve().parents[2]
    path = root / ("tools" if (root / "start.py").is_file() else "scripts") / "zhan_feishu_binding.py"
    if path.resolve(strict=True) != path or not path.is_file():
        raise ImportError("无法加载本机飞书登记工具。")
    spec = importlib.util.spec_from_file_location("_zhan_feishu_binding", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.Binding


_Binding = _load_binding()


class _Config:
    def __init__(self, path, target):
        self.path = path
        self.target = target
        self.epoch = token_hex(32)
        self._previous = None
        self._gate = Lock()
        self._fd = os.open(path, _DIR)
        self._close = weakref.finalize(self, os.close, self._fd)

    def close(self):
        with self._gate:
            self._close()

    @contextmanager
    def journal(self, write=False):
        check(self._gate.acquire(blocking=False), _BUSY)
        try:
            check(self._close.alive, _INVALID)
            # A fresh open description for flock, rooted at the original inode.
            # dup() would share a lock with overlapping requests.
            fd = os.open(".", _DIR, dir_fd=self._fd)
            try:
                journal = _Binding(self.path, fd)
                with journal.locked(write=write, wait=False):
                    yield journal
            finally:
                os.close(fd)
        finally:
            self._gate.release()

    def read(self, journal):
        record, info, raw = journal.read_locked()
        directory = journal.check_directory()
        if info is None:
            check(self._previous is None, _INVALID)
            stamp = [self.epoch, directory.st_ctime_ns]
        else:
            # Accept CLI appends only. Do not silently adopt a replacement,
            # a truncated log, or a prior history with the same last record.
            if self._previous:
                dev, ino, size, prefix = self._previous
                check((info.st_dev, info.st_ino) == (dev, ino) and len(raw) >= size
                      and sha256(raw[:size]).hexdigest() == prefix, _INVALID)
            self._previous = [info.st_dev, info.st_ino, len(raw), sha256(raw).hexdigest()]
            stamp = [self.epoch, info.st_ctime_ns, *self._previous]
        return record, info, stamp


def configure(path, app=None, chat=None):
    """Pin an existing private directory. Retain only digests of optional IDs."""
    app, chat = ("" if value is None else value for value in (app, chat))
    target = None
    if type(app) is not str or type(chat) is not str:
        raise ValueError(_IDS)
    if app or chat:
        if not (re.fullmatch(r"cli_[a-zA-Z0-9_-]{1,128}", app)
                and re.fullmatch(r"oc_[a-zA-Z0-9_-]{1,128}", chat)):
            raise ValueError(_IDS)
        target = (sha256(app.encode()).hexdigest(), sha256(chat.encode()).hexdigest())
    if path is None and target is None:
        return None
    config = None
    try:
        path = Path(path)
        if not path.is_absolute() or path.resolve(strict=True) != path:
            raise ValueError
        config = _Config(path, target)
        with config.journal() as journal:
            record, _, _ = config.read(journal)
            journal.projection(record, int(time.time()))
        return config
    except _ERRORS as error:
        if config:
            config.close()
        raise ValueError(_BUSY if isinstance(error, BlockingIOError) else _INVALID) from None


def _validate(body):
    check(type(body) is dict and body.get("op") == "feishu", _BAD)
    if set(body) == {"op"}:
        return None
    action = body.get("action")
    check(type(body.get("expected")) is str and re.fullmatch("[0-9a-f]{64}", body["expected"]), _BAD)
    if action == "prepare":
        check(set(body) == {"op", "action", "expected", "minutes", "chatTag"}
              and type(body["minutes"]) is int and 1 <= body["minutes"] <= 1440
              and type(body["chatTag"]) is str and re.fullmatch("[0-9a-f]{12}", body["chatTag"]), _BAD)
    else:
        check(action == "revoke" and set(body) == {"op", "action", "expected"}, _BAD)
    return action


def _view(service, owner, config, record=None, stamp=None):
    host, wb, book, binding = _owner(service)
    if host is not owner[0] or wb is not owner[1] or book is not owner[2] or binding != owner[3]:
        raise Refusal("DISCUSSION_GRANT_REVOKED")
    check(getattr(wb, "feishu_config", None) is config, _STALE)
    snapshot = _Binding.projection(record, int(time.time())) if config else None
    target = None
    if config and config.target:
        target = dict(appTag=config.target[0][:12], chatTag=config.target[1][:12])
    # 'checkedAt' changes every second. Rotate on actual state/session changes
    # and after five minutes even if no other window has written anything.
    state = digest([binding, wb.session, service.revision, stamp, snapshot and snapshot["status"],
                    list(config.target) if target else None])
    now = time.monotonic()
    previous, issued, token = getattr(service, "_feishu_ticket", (None, 0, None))
    if state != previous or not issued <= now < issued + 300:
        token = token_hex(32)
        service._feishu_ticket = (state, now, token)
    return dict(version=1, liveDispatch=False, actionAllowed=False, connected=config is not None,
                revision=token, record=snapshot, target=target)


def _handle(service, body):
    owner = _owner(service)
    action = _validate(body)
    if not hasattr(service, "_feishu_owner"):
        service._feishu_owner = owner
    config = getattr(owner[1], "feishu_config", None)
    if config is None:
        check(not action, "尚未接入本机飞书记录。")
        return _view(service, service._feishu_owner, None)
    check(type(config) is _Config, _INVALID)
    with config.journal(write=bool(action)) as journal:
        record, info, stamp = config.read(journal)
        view = _view(service, service._feishu_owner, config, record, stamp)
        if not action:
            return view
        check(body["expected"] == view["revision"], _STALE)
        status, now = view["record"]["status"], view["record"]["checkedAt"]
        if action == "prepare":
            check(config.target and body["chatTag"] == view["target"]["chatTag"], _BAD)
            check(status in ("unbound", "expired", "revoked"), _STALE)
            journal.prepare_locked(record, info, *config.target, body["minutes"], now)
        else:
            check(status in ("pending", "verified"), _STALE)
            journal.revoke_locked(record, info, now)
        record, _, stamp = config.read(journal)
        return _view(service, service._feishu_owner, config, record, stamp)


def handle(service, body):
    check(service.lock.acquire(blocking=False), _BUSY)
    try:
        return _handle(service, body)
    except Refusal:
        service._feishu_ticket = (None, 0, None)
        raise
    except Conflict:
        raise
    except BlockingIOError:
        raise Conflict(_BUSY) from None
    except _ERRORS:
        raise Conflict(_INVALID) from None
    finally:
        service.lock.release()
