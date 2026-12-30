"""One explicitly mounted, read-only receipt store. No queue client or export file."""
from contextlib import ExitStack
from hashlib import sha256
from importlib.util import module_from_spec, spec_from_file_location
import os
from pathlib import Path
from secrets import token_bytes
from threading import Lock
import time

from batch2_protocol import Refusal
from verification.review_sources import HEX
from .dialogue_store import Conflict, check
from .snapshot_selection import _owner

_UNAVAILABLE = "无法核对工单。请检查本机收件库、授权期限和文件权限。"
_CHANGED = "工单收件已变化，请从第一页重新读取。"


def _exporter():
    root = Path(__file__).resolve().parents[2]
    path = root / ("tools" if (root / "start.py").is_file() else "scripts") / "zhan_intake_export.py"
    if path.resolve(strict=True) != path:
        raise ValueError
    spec = spec_from_file_location("_zhan_intake_export", path)
    module = module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class _Config:
    def __init__(self, path, files):
        self.files = files
        self.lock = Lock()
        self.closed = False
        self.binding = None
        self.nonce = token_bytes(32)
        self.reader = reader = _exporter()
        self.path = path

        def pin(target, directory=False):
            info = reader.private(target, directory)
            flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK
            fd = os.open(target, flags | (os.O_DIRECTORY if directory else 0))
            files.callback(os.close, fd)
            reader.require(os.path.samestat(info, os.fstat(fd)))
            return fd

        # Keep the original inodes alive even across unlink/recreate. Only
        # the contents of the existing receipt DB may change between reads.
        self.policy_fd = pin(path)
        self.policy_ctime = os.fstat(self.policy_fd).st_ctime_ns
        self.policy = reader.policy(path, False)
        self.root = Path(self.policy["store"])
        self.root_fd = pin(self.root, True)
        self.db_fd = pin(self.root / reader.DB)

    def close(self):
        with self.lock:
            self.closed = True
            self.files.close()

    def _revision(self, session):
        reader = self.reader
        reader.require(os.path.samestat(reader.private(self.path), os.fstat(self.policy_fd))
                       and os.fstat(self.policy_fd).st_ctime_ns == self.policy_ctime
                       and reader.policy(self.path, False) == self.policy)
        root = reader.private(self.root, True)
        db = reader.private(self.root / reader.DB)
        reader.require(os.path.samestat(root, os.fstat(self.root_fd))
                       and os.path.samestat(db, os.fstat(self.db_fd)))
        # Include SQLite's header change counter even on filesystems with
        # coarse timestamps. An ACK can change without adding any receipt.
        stamp = (session, root.st_ctime_ns, db.st_ctime_ns, db.st_mtime_ns, db.st_size)
        return sha256(self.nonce + repr(stamp).encode() + os.pread(self.db_fd, 100, 0)).hexdigest()

    def read(self, page, expected, session, service=None):
        reader = self.reader
        revision = self._revision(session)
        check(expected is None or revision == expected, _CHANGED)
        with reader.read_store(self.policy, pinned=self.db_fd) as (db, directory):
            reader.require(os.path.samestat(os.fstat(directory), os.fstat(self.root_fd)))
            doc, more = reader.project_page(db, self.policy, page, confirmations=True)
            if doc and self.policy["schema"] == reader.LOCAL:
                reader.require(all(row["queue"] is not None for row in doc["items"]))
            if service is not None:
                _session(service)
            check(revision == self._revision(session), _CHANGED)
            expires = self.policy["expiresAt"] * 1000
            now = int(time.time() * 1000)
            reader.require(now < expires)
            return dict(document=doc, more=more, revision=revision, validUntil=min(expires, now+900000))


def configure(path):
    """Validate an existing private store at startup. The launcher owns close()."""
    files = ExitStack()
    try:
        path = Path(path)
        if not path.is_absolute():
            raise ValueError
        config = _Config(path, files)
        config.read(1, None, "")
        return config
    except Exception:
        files.close()
        raise ValueError(_UNAVAILABLE) from None


def _session(service):
    host, wb, book, binding = _owner(service)
    config = getattr(wb, "issue_config", None)
    current = host, wb, book, binding, wb.session, config
    witness = getattr(service, "_issue_owner", current)
    if (any(a is not b for a, b in zip(current[:3], witness[:3]))
            or witness[3:5] != current[3:5] or witness[5] is not config):
        raise Refusal("DISCUSSION_GRANT_REVOKED")
    service._issue_owner = current
    return binding, wb.session, config


def handle(service, body):
    with service.lock:
        binding, session, config = _session(service)
        check(type(body) is dict and body.get("op") == "issues"
              and type(body.get("page")) is int and 1 <= body["page"] <= 1000000
              and (set(body) == {"op", "page"} and body["page"] == 1 or
                   set(body) == {"op", "page", "revision"} and type(body["revision"]) is str
                   and HEX.fullmatch(body["revision"])), "请核对工单页码和收件版本。")
        result = dict(version=1, liveDispatch=False, actionAllowed=False,
                      connected=config is not None, page=body["page"])
        if config is None:
            return dict(result, more=False, revision=None, validUntil=None, document=None)
        check(type(config) is _Config, _UNAVAILABLE)
        with config.lock:
            check(not config.closed, _UNAVAILABLE)
            if config.binding is None:
                config.binding = binding
            if config.binding != binding:
                raise Refusal("DISCUSSION_GRANT_REVOKED")
            try:
                view = config.read(body["page"], body.get("revision"), session, service)
            except (Refusal, Conflict):
                raise
            except Exception:
                raise Conflict(_UNAVAILABLE) from None
            return dict(result, **view)
