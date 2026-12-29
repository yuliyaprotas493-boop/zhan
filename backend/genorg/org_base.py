"""生成式组织：契约常量、输入校验/摘要、进程存活探测、宿主内存事实与唯一账本存储（状态文件 + 追加事件日志，flock + 原子写）。"""
from __future__ import annotations

import contextlib
import fcntl
import hashlib
import json
import os
import re
import signal
import sys
import time
from pathlib import Path

SCHEMA = "genorg.organization.v1"
CONTRACT = "genorg.org.contract.v1"

_COLLECTOR = Path(__file__).resolve().parent.parent / "collector"
if str(_COLLECTOR) not in sys.path:
    sys.path.insert(0, str(_COLLECTOR))

STATION_STATES = ("proposed", "active", "waiting", "needs_reconcile",
                  "handed_off", "done", "failed", "revoked", "expired", "rejected")
LIVE_STATES = ("active", "waiting", "needs_reconcile")
TERMINAL_STATES = ("handed_off", "done", "failed", "revoked", "expired", "rejected")
REVIEW_ACTIONS = frozenset({"review", "reject", "verify", "compliance"})
RELATIONS = ("depends_on", "reviews", "shares_context", "relays_to")
BOARD_KINDS = ("fact", "artifact", "decision", "question", "progress", "warning")
USER_ONLY_SCOPES = frozenset({"pay", "publish", "external_send", "delete_irreversible",
                              "grant_authority", "deploy", "cross_project_share"})

DEFAULT_LIMITS = {
    "memoryBudgetMb": 6144,       # 8GB 单机：为系统/浏览器/宿主预留约 2GB
    "maxConcurrentStations": 8,   # 同时持有容量槽的工位数上限
    "maxStationsPerGoal": 32,     # 单目标累计工位上限（防制度膨胀）
    "leaseTtlSec": 1800,          # 无心跳超期回收
    "contextBudgetBytes": 3072,   # 与 Context Compiler ≤3KB 注入一致
    "allowPaid": False,           # 额外付费支出 $0
    "boardWindow": 2000,          # 共享板保留条数上限（防膨胀）
    "reportGraceSec": 30,         # 进程退出后留给宿主收取结果的宽限；超期才判结果不明
}

_ID = re.compile(r"^\w[\w.:-]{0,79}$")  # Unicode 字母数字（含中文）与 . _ : -；禁路径分隔符与空白
_SECRET = re.compile(
    r"(sk-[A-Za-z0-9_-]{16,}|gh[pousr]_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,}"
    r"|AKIA[0-9A-Z]{16}|xox[baprs]-[A-Za-z0-9-]{10,}|-----BEGIN [A-Z ]*PRIVATE KEY-----"
    r"|(?i:bearer)\s+[A-Za-z0-9._~+/=-]{20,})")


class OrgError(Exception):
    """Rejected operation; carries a stable machine reason."""

    def __init__(self, reason, **detail):
        super().__init__(reason)
        self.reason = reason
        self.detail = detail

    def as_dict(self):
        return {"ok": False, "reason": self.reason, **self.detail}


# ---------------------------------------------------------------- helpers

def _formal_seats():
    """D 阶段正式席位表与权限判定：唯一来源 backend/collector/organization.py。

    按文件路径加载，避免与本模块同名冲突。席位表只读；权限判定优先走其
    生产路径（Rust 单判定），判定核二进制不存在时退回同文件的 Python 原判定
    （矩阵 oracle），不自造权限规则。
    """
    global _FORMAL
    if _FORMAL is None:
        import importlib.util
        spec = importlib.util.spec_from_file_location("genorg_formal_organization", _COLLECTOR / "organization.py")
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        _FORMAL = mod
    return _FORMAL


_FORMAL = None


def formal_permits(seat_id, action, author_seat=None):
    org = _formal_seats()
    if seat_id not in org.SEATS:
        return False
    if os.environ.get("ORG_RUST_CHECK", "").strip() == "0" or not org._console_core_bin().exists():
        return bool(org._permits_python(seat_id, action, author_seat=author_seat))
    return bool(org.permits(seat_id, action, author_seat=author_seat))


def formal_seat_ids():
    return tuple(_formal_seats().SEATS.keys())


def _str(v, limit=400):
    return isinstance(v, str) and bool(v.strip()) and len(v) <= limit


def _id(v):
    return isinstance(v, str) and bool(_ID.match(v))


def _norm_path(p):
    """工作区相对路径规范化；拒绝绝对路径、.. 逃逸、空段与符号特殊写法。"""
    if not _str(p, 300) or p.startswith(("/", "~")) or "\\" in p or "\0" in p:
        raise OrgError("unsafe-path", path=p)
    parts = [x for x in p.split("/") if x not in ("", ".")]
    if not parts or any(x == ".." for x in parts):
        raise OrgError("unsafe-path", path=p)
    return "/".join(parts)


def _overlap(a, b):
    return a == b or a.startswith(b + "/") or b.startswith(a + "/")


def _digest(obj):
    return hashlib.sha256(json.dumps(obj, ensure_ascii=False, sort_keys=True,
                                     separators=(",", ":")).encode("utf-8")).hexdigest()


def _contains_secret(obj):
    return bool(_SECRET.search(json.dumps(obj, ensure_ascii=False)))


def pid_alive(pid, start_token=None):
    if not isinstance(pid, int) or pid <= 0:
        return False
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        pass
    if start_token is not None:
        return proc_start_token(pid) == start_token
    return True


def proc_start_token(pid):
    """/proc/<pid>/stat 第 22 字段 starttime：防止 PID 复用误判为存活。"""
    try:
        data = Path(f"/proc/{pid}/stat").read_text()
        return data.rsplit(")", 1)[1].split()[19]
    except Exception:
        return None


def host_memory():
    """返回 (MemTotal MB, MemAvailable MB)；读不到时 None。"""
    try:
        info = {}
        for line in Path("/proc/meminfo").read_text().splitlines():
            k, v = line.split(":", 1)
            info[k] = int(v.split()[0]) // 1024
        return info.get("MemTotal"), info.get("MemAvailable")
    except Exception:
        return None, None


# ---------------------------------------------------------------- store

class _Store:
    def __init__(self, root):
        self.root = Path(root)
        self.state = self.root / "organization-state.json"
        self.events = self.root / "organization-events.jsonl"
        self.lock = self.root / ".organization.lock"

    @contextlib.contextmanager
    def locked(self):
        self.root.mkdir(parents=True, exist_ok=True)
        fd = os.open(self.lock, os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX)
            yield
        finally:
            fcntl.flock(fd, fcntl.LOCK_UN)
            os.close(fd)

    def load(self):
        if self.state.is_symlink():
            raise OrgError("unsafe-state-path")
        if not self.state.exists():
            return {"schema": SCHEMA, "revision": 0, "goals": {}, "stations": {},
                    "relations": [], "board": [], "handoffs": {}, "resources": [],
                    "limits": dict(DEFAULT_LIMITS), "seq": 0}
        doc = json.loads(self.state.read_text(encoding="utf-8"))
        if doc.get("schema") != SCHEMA:
            raise OrgError("unsupported-schema", schema=doc.get("schema"))
        return doc

    def save(self, doc, new_events):
        doc["revision"] = int(doc.get("revision", 0)) + 1
        tmp = self.state.with_name(self.state.name + f".tmp{os.getpid()}")
        with open(tmp, "w", encoding="utf-8") as f:
            f.write(json.dumps(doc, ensure_ascii=False, indent=1, sort_keys=True))
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, self.state)
        if new_events:
            with open(self.events, "a", encoding="utf-8") as f:
                for e in new_events:
                    f.write(json.dumps(e, ensure_ascii=False, sort_keys=True) + "\n")
                f.flush()
                os.fsync(f.fileno())


def _emit(doc, events, kind, now, **fields):
    doc["seq"] = int(doc.get("seq", 0)) + 1
    events.append({"seq": doc["seq"], "at": round(now, 3), "kind": kind, **fields})


# ---------------------------------------------------------------- orchestrator

