"""Private durable queue for signed proposal events; never enrolls goals.

判定单源 Rust（加速Rust25，工部施工待刑部独立审）：
_valid_inbox_summary 摘要有效性判定唯一来源 console-core
issue-inbox-summary-check --stdin
（backend/core-rust/src/issue_inbox_summary.rs）。本模块只
提取布尔/枚举事实并保 oracle 访问/短路顺序（短路后字段标
None）：value/title/reference/url/kind/source/id 原文、
路径、密钥不入 stdin，env 仅 PATH。原判定留
_valid_inbox_summary_python 作 oracle/回滚
（ISSUE_INBOX_SUMMARY_RUST_CHECK=0 纯 Python 降级非等价
明标，只许限时应急）；二进制缺失/超时/畸形/假 verdict
全事实 expected 严格比对拒绝时 fail-closed 返回 False
（绝不放行无效摘要展示），记 LAST_RUST_ERROR，不造绿。
_safe_source_url 解析/正则、linear UUID 正则、队列
IO/锁/签名校验/摘要组装留 Python 明标未迁。
"""
import base64
import fcntl
import hashlib
import heapq
import json
import math
import os
import re
from pathlib import Path
import stat
import subprocess
import tempfile
import time
from contextlib import contextmanager
from urllib.parse import urlsplit

import goal_intake
import issue_event
from channel_tasks import BlockedError

RETRY_DELAYS = (5, 30, 120, 600, 1800)
MAX_PENDING = 100
INBOX_MAX_ITEMS = 100
LINEAR_UUID_PATTERN = r"[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}"


class EventConflict(ValueError):
    """A signed object identity was already accepted with different content."""


class EventRejected(ValueError):
    """A correctly signed event is outside the configured freshness window."""


def _layout(path):
    root = Path(path)
    if not root.is_absolute():
        raise ValueError("absolute queue path required")
    root.mkdir(mode=0o700, parents=True, exist_ok=True)
    if root.is_symlink() or not stat.S_ISDIR(root.lstat().st_mode) or root.stat().st_mode & 0o077:
        raise ValueError("private queue directory required")
    dirs = {}
    for name in ("pending", "processing", "processed", "failed"):
        folder = root / name
        folder.mkdir(mode=0o700, exist_ok=True)
        if folder.is_symlink() or not stat.S_ISDIR(folder.lstat().st_mode) or folder.stat().st_mode & 0o077:
            raise ValueError("private queue subdirectory required")
        dirs[name] = folder
    return root, dirs


def initialize(path):
    return _layout(path)[0]


def status(path):
    """Return only safe per-state counts; never read or expose event contents."""
    root = Path(path)
    if not root.is_absolute():
        raise ValueError("absolute queue path required")
    flags = os.O_RDONLY | getattr(os, "O_DIRECTORY", 0) | getattr(os, "O_NOFOLLOW", 0)
    root_fd = os.open(root, flags)
    try:
        if not stat.S_ISDIR(os.fstat(root_fd).st_mode) or os.fstat(root_fd).st_mode & 0o077:
            raise ValueError("private queue directory required")
        counts = {}
        for name in ("pending", "processing", "processed", "failed"):
            folder_fd = os.open(name, flags, dir_fd=root_fd)
            try:
                mode = os.fstat(folder_fd).st_mode
                if not stat.S_ISDIR(mode) or mode & 0o077:
                    raise ValueError("private queue subdirectory required")
                count = 0
                with os.scandir(folder_fd) as entries:
                    for entry in entries:
                        item = os.stat(entry.name, dir_fd=folder_fd, follow_symlinks=False)
                        if not stat.S_ISREG(item.st_mode) or item.st_mode & 0o077:
                            raise ValueError("private queue record required")
                        if entry.name.startswith(".pending-"):
                            continue
                        key = entry.name[:-5] if entry.name.endswith(".json") else ""
                        if (len(key) != 64 or any(c not in "0123456789abcdef" for c in key)):
                            raise ValueError("invalid queue record name")
                        count += 1
                counts[name] = count
            finally:
                os.close(folder_fd)
        return counts
    finally:
        os.close(root_fd)


@contextmanager
def _lock(root, name, nonblocking=False):
    path = root / name
    fd = os.open(path, os.O_CREAT | os.O_RDWR | getattr(os, "O_NOFOLLOW", 0), 0o600)
    try:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            raise ValueError("regular queue lock required")
        with os.fdopen(fd, "a+") as stream:
            fd = -1
            fcntl.flock(stream, fcntl.LOCK_EX | (fcntl.LOCK_NB if nonblocking else 0))
            yield
    finally:
        if fd >= 0:
            os.close(fd)


def _read(path):
    if path.is_symlink() or not stat.S_ISREG(path.lstat().st_mode) or path.stat().st_mode & 0o077:
        raise ValueError("private queue record required")
    return json.loads(path.read_text())


def _valid_digest(value):
    return (isinstance(value, str) and len(value) == 64
            and all(char in "0123456789abcdef" for char in value))


def _valid_proposal_request(value):
    return _valid_digest(value)


def _decoded_body(payload):
    body = payload.get("body") if isinstance(payload, dict) else None
    if not isinstance(body, str):
        return None
    try:
        return base64.b64decode(body, validate=True)
    except ValueError:
        return None


def _valid_pending_metadata(payload):
    if not isinstance(payload, dict) or not _valid_digest(payload.get("digest")):
        return False
    raw = _decoded_body(payload)
    if raw is None or hashlib.sha256(raw).hexdigest() != payload["digest"]:
        return False
    if (type(payload.get("version")) is not int or payload.get("version") != 1
            or type(payload.get("attempts")) is not int
            or not 0 <= payload["attempts"] <= len(RETRY_DELAYS)):
        return False
    next_attempt = payload.get("nextAttemptAt", 0)
    received_at = payload.get("receivedAt")
    return (type(next_attempt) in (int, float) and next_attempt >= 0
            and (type(next_attempt) is not float or math.isfinite(next_attempt))
            and (received_at is None or type(received_at) in (int, float) and received_at >= 0
                 and (type(received_at) is not float or math.isfinite(received_at))))


def _display_text(value, limit):
    if not isinstance(value, str):
        return ""
    return " ".join(value.split())[:limit]


def _safe_source_url(source, value):
    if not isinstance(value, str) or len(value) > 2048:
        return ""
    try:
        parsed = urlsplit(value)
        port = parsed.port
    except ValueError:
        return ""
    if (parsed.scheme.lower() != "https" or parsed.username is not None or parsed.password is not None
            or port is not None or parsed.query or parsed.fragment):
        return ""
    if (source == "github" and parsed.hostname == "github.com"
            and re.fullmatch(r"/[A-Za-z0-9_.-]{1,100}/[A-Za-z0-9_.-]{1,100}/(?:issues|pull|runs|check-runs)/[1-9][0-9]*", parsed.path)):
        return "https://github.com" + parsed.path
    if (source == "linear" and parsed.hostname == "linear.app"
            and re.fullmatch(r"/[A-Za-z0-9_-]{1,80}/issue/[A-Za-z0-9._-]{1,64}(?:/[A-Za-z0-9._-]{1,160})?", parsed.path)):
        return "https://linear.app" + parsed.path
    return ""


def _event_summary(source, raw, event_name, received_at, policy=None):
    try:
        event = json.loads(raw)
    except (UnicodeDecodeError, json.JSONDecodeError):
        return None
    if not isinstance(event, dict):
        return None
    kind, title, reference, url = "", "", "", ""
    if source == "github":
        issue = event.get("issue") if isinstance(event.get("issue"), dict) else {}
        pull = event.get("pull_request") if isinstance(event.get("pull_request"), dict) else {}
        if event_name == "issues":
            action = event.get("action")
            if action == "opened":
                kind = "issue"
            elif action == "edited":
                kind = "issue_update"
            elif action in ("closed", "reopened"):
                kind = "issue_status"
            title, reference, url = issue.get("title", ""), issue.get("number", ""), issue.get("html_url", "")
        elif event_name == "issue_comment":
            kind, title, reference, url = "issue_comment", issue.get("title", ""), issue.get("number", ""), issue.get("html_url", "")
        elif event_name == "check_run":
            check = event.get("check_run") if isinstance(event.get("check_run"), dict) else {}
            output = check.get("output") if isinstance(check.get("output"), dict) else {}
            kind, title, reference, url = "check_run", check.get("name") or output.get("title", ""), check.get("id", ""), check.get("html_url", "")
        elif event_name == "pull_request_review":
            kind, title, reference, url = "pull_request_review", pull.get("title", ""), pull.get("number", ""), pull.get("html_url", "")
        elif event_name == "pull_request_review_comment":
            kind, title, reference, url = "pull_request_review_comment", pull.get("title", ""), pull.get("number", ""), pull.get("html_url", "")
    elif source == "linear":
        data = event.get("data") if isinstance(event.get("data"), dict) else {}
        if event.get("type") == "Issue":
            status_change = None
            if event.get("action") == "update" and isinstance(policy, dict) and policy.get("acceptIssueStatusUpdates") is True:
                try:
                    status_change = issue_event.linear_issue_status_change(event)
                except ValueError:
                    status_change = None
            kind = ("linear_issue_status" if status_change is not None else
                    "linear_issue_update" if event.get("action") == "update" else "linear_issue")
            title, reference = data.get("title", ""), data.get("identifier") or data.get("id", "")
            url = data.get("url", "")
        elif event.get("type") == "Comment":
            kind, title = "linear_issue_comment", "Issue comment"
            reference = ""
    if not kind:
        return None
    if type(reference) is int and reference > 0:
        reference = "#" + str(reference)
    elif not isinstance(reference, str):
        reference = ""
    received = received_at if (type(received_at) in (int, float) and received_at >= 0
                               and (type(received_at) is not float or math.isfinite(received_at))) else None
    result = {"kind": kind, "title": _display_text(title, 160),
              "reference": _display_text(reference, 128), "receivedAt": received,
              "url": _safe_source_url(source, url)}
    if source == "linear" and kind == "linear_issue_status":
        result["workflowStatus"] = _display_text(status_change["name"], 128)
    if source == "linear":
        linear_issue_id = data.get("issueId") if kind == "linear_issue_comment" else data.get("id")
        if (kind in ("linear_issue", "linear_issue_update", "linear_issue_status", "linear_issue_comment")
                and isinstance(linear_issue_id, str)
                and re.fullmatch(LINEAR_UUID_PATTERN, linear_issue_id)):
            result["sourceLinearIssueId"] = linear_issue_id.lower()
    if (source == "github" and kind in ("issue", "issue_update", "issue_status", "issue_comment")
            and type(issue.get("id")) is int and issue["id"] > 0):
        result["sourceIssueId"] = issue["id"]
    if source == "github" and kind == "issue_status":
        result["ticketStatus"] = "closed" if event.get("action") == "closed" else "open"
    return result


def _valid_inbox_summary_python(value, source):
    kinds = {"issue", "issue_update", "issue_comment", "check_run", "pull_request_review",
             "pull_request_review_comment", "issue_status", "linear_issue", "linear_issue_update",
             "linear_issue_status", "linear_issue_comment"}
    required = {"kind", "title", "reference", "receivedAt"}
    optional = {"url", "ticketStatus", "sourceIssueId", "sourceLinearIssueId", "workflowStatus"}
    if not isinstance(value, dict) or not required.issubset(value) or set(value) - required - optional:
        return False
    received = value["receivedAt"]
    url = value.get("url", "")
    status_valid = ((source == "github" and value.get("ticketStatus") in ("open", "closed"))
                    if value.get("kind") == "issue_status" else "ticketStatus" not in value)
    workflow_status = value.get("workflowStatus")
    workflow_status_valid = ((source == "linear" and isinstance(workflow_status, str)
                              and bool(workflow_status.strip()) and len(workflow_status) <= 128
                              and "\x00" not in workflow_status)
                             if value.get("kind") == "linear_issue_status"
                             else "workflowStatus" not in value)
    source_id = value.get("sourceIssueId")
    if value.get("kind") in ("issue_update", "issue_status"):
        source_id_valid = source == "github" and type(source_id) is int and source_id > 0
    elif value.get("kind") in ("issue", "issue_comment"):
        source_id_valid = (source == "github" and ("sourceIssueId" not in value
                           or type(source_id) is int and source_id > 0))
    else:
        source_id_valid = "sourceIssueId" not in value
    linear_source_id = value.get("sourceLinearIssueId")
    if value.get("kind") in ("linear_issue", "linear_issue_update", "linear_issue_status",
                              "linear_issue_comment"):
        linear_source_id_valid = ("sourceLinearIssueId" not in value or source == "linear"
                                  and isinstance(linear_source_id, str)
                                  and re.fullmatch(LINEAR_UUID_PATTERN, linear_source_id) is not None)
    else:
        linear_source_id_valid = "sourceLinearIssueId" not in value
    return (isinstance(value["kind"], str) and value["kind"] in kinds and status_valid
            and workflow_status_valid
            and source_id_valid
            and linear_source_id_valid
            and isinstance(value["title"], str) and len(value["title"]) <= 160
            and isinstance(value["reference"], str) and len(value["reference"]) <= 128
            and isinstance(url, str) and (not url or _safe_source_url(source, url) == url)
            and (received is None or type(received) in (int, float) and received >= 0
                 and (type(received) is not float or math.isfinite(received))))



# ---- Rust 单判定薄壳（_valid_inbox_summary）----
LAST_RUST_ERROR = None
_RUST_TIMEOUT_SEC = 5
_HERE = Path(__file__).resolve().parent

_STAGE_B = ("statusKindIsIssueStatus", "statusSourceGithub",
            "ticketStatusOpenClosed", "ticketStatusNotIn",
            "workflowKindIsLinearIssueStatus", "workflowSourceLinear",
            "workflowIsStr", "workflowStripNonEmpty", "workflowLenLe128",
            "workflowNoNul", "workflowNotIn", "sidSourceGithub",
            "sidNotIn", "sidTypeInt", "sidPositive", "linearKindInSet",
            "linearNotIn", "linearSourceLinear", "linearIdIsStr",
            "linearIdUuid")
_FINAL = ("kindIsStr", "kindInKinds", "titleIsStr", "titleLenLe160",
          "referenceIsStr", "referenceLenLe128", "urlIsStr",
          "urlEmptyOrSafe", "receivedIsNone", "receivedTypeNumeric",
          "receivedNonNeg", "receivedFiniteOk")


class _RustUnavailable(Exception):
    pass


def _rust_disabled():
    """回滚开关动态读 env（免重启）；=0 时纯 Python 降级非等价明标。"""
    return os.environ.get("ISSUE_INBOX_SUMMARY_RUST_CHECK", "").strip() == "0"


def _console_core_bin():
    env = os.environ.get("CONSOLE_CORE_BIN", "").strip()
    if env:
        return Path(env).expanduser()
    return _HERE.parent / "core-rust" / "target" / "release" / "console-core"


def _canon(obj):
    return json.dumps(obj, ensure_ascii=False, separators=(",", ":"))


def _expected_for(case):
    """全事实 expected（护栏只拒不放行）；与 Rust 同语义独立复算。"""
    def verdict(failed):
        return _canon({"valid": failed is None, "failedCheck": failed})
    if not case["valueIsDict"]:
        return verdict("valueNotDict")
    if not case["requiredSubset"]:
        return verdict("requiredMissing")
    if case["hasExtraKeys"]:
        return verdict("extraKeys")
    if case["statusKindIsIssueStatus"]:
        status_valid = bool(case["statusSourceGithub"]
                            and case["ticketStatusOpenClosed"])
    else:
        status_valid = bool(case["ticketStatusNotIn"])
    if case["workflowKindIsLinearIssueStatus"]:
        workflow_valid = all(case[name] for name in (
            "workflowSourceLinear", "workflowIsStr",
            "workflowStripNonEmpty", "workflowLenLe128", "workflowNoNul"))
    else:
        workflow_valid = bool(case["workflowNotIn"])
    if case["sidKindCat"] == "update_status":
        sid_valid = all(case[name] for name in (
            "sidSourceGithub", "sidTypeInt", "sidPositive"))
    elif case["sidKindCat"] == "issue_comment":
        sid_valid = bool(case["sidSourceGithub"] and (
            case["sidNotIn"] or (case["sidTypeInt"] and case["sidPositive"])))
    else:
        sid_valid = bool(case["sidNotIn"])
    if case["linearKindInSet"]:
        linear_valid = bool(case["linearNotIn"] or (
            case["linearSourceLinear"] and case["linearIdIsStr"]
            and case["linearIdUuid"]))
    else:
        linear_valid = bool(case["linearNotIn"])
    for ok, fail in [
            (case["kindIsStr"], "kindNotStr"),
            (case["kindInKinds"], "kindNotInKinds"),
            (status_valid, "statusInvalid"),
            (workflow_valid, "workflowStatusInvalid"),
            (sid_valid, "sourceIdInvalid"),
            (linear_valid, "linearSourceIdInvalid"),
            (case["titleIsStr"], "titleNotStr"),
            (case["titleLenLe160"], "titleTooLong"),
            (case["referenceIsStr"], "referenceNotStr"),
            (case["referenceLenLe128"], "referenceTooLong"),
            (case["urlIsStr"], "urlNotStr"),
            (case["urlEmptyOrSafe"], "urlUnsafe")]:
        if not ok:
            return verdict(fail)
    received_valid = bool(case["receivedIsNone"] or (
        case["receivedTypeNumeric"] and case["receivedNonNeg"]
        and case["receivedFiniteOk"]))
    return verdict(None if received_valid else "receivedInvalid")


def _judge(case):
    """spawn Rust 判定一例；故障/假 verdict 抛 _RustUnavailable。"""
    global LAST_RUST_ERROR
    try:
        expected = _expected_for(case)
    except Exception:  # noqa: BLE001 - expected 算不出恒拒收敛 fail-closed
        expected = None
    binp = _console_core_bin()
    if not binp.is_file() or not os.access(binp, os.X_OK):
        raise _RustUnavailable(f"binary_missing_or_not_executable: {binp}")
    env = {}
    if os.environ.get("PATH"):
        env["PATH"] = os.environ["PATH"]
    try:
        payload = json.dumps({"cases": [case]}, ensure_ascii=False)
    except (ValueError, RecursionError) as exc:
        raise _RustUnavailable(f"encode_error: {type(exc).__name__}: {exc}")
    try:
        proc = subprocess.run(
            [str(binp), "issue-inbox-summary-check", "--stdin"],
            input=payload, capture_output=True, text=True, env=env,
            timeout=_RUST_TIMEOUT_SEC)
    except subprocess.TimeoutExpired:
        raise _RustUnavailable(f"timeout_{_RUST_TIMEOUT_SEC}s")
    except (OSError, UnicodeEncodeError) as exc:
        raise _RustUnavailable(f"spawn_error: {type(exc).__name__}: {exc}")
    try:
        doc = json.loads(proc.stdout)
    except (json.JSONDecodeError, ValueError):
        raise _RustUnavailable(
            f"malformed_output: {(proc.stdout or '').strip()[:200]}")
    if (proc.returncode != 0 or not isinstance(doc, dict)
            or doc.get("ok") is not True
            or not isinstance(doc.get("results"), list)
            or len(doc["results"]) != 1
            or not isinstance(doc["results"][0], dict)
            or doc["results"][0].get("status") != "ok"
            or not isinstance(doc["results"][0].get("value"), str)):
        raise _RustUnavailable(
            f"rc={proc.returncode}: {(proc.stderr or '').strip()[:200]} "
            f"{str(doc)[:200]}")
    verdict = doc["results"][0]["value"]
    if expected is None or verdict != expected:
        raise _RustUnavailable("malformed_result: verdict contradicts facts")
    LAST_RUST_ERROR = None
    return json.loads(verdict)


def _inbox_summary_case(value, source):
    """只提取事实，保 oracle 访问/短路顺序；原文不入 case。

    oracle 顺序：门 or 短路、received/url 取值、四子判定
    eager 分支（各自 get kind/短路）、终链 and 短路（子判定
    结果夹在事实之间决定后续访问）。
    """
    kinds = {"issue", "issue_update", "issue_comment", "check_run",
             "pull_request_review", "pull_request_review_comment",
             "issue_status", "linear_issue", "linear_issue_update",
             "linear_issue_status", "linear_issue_comment"}
    required = {"kind", "title", "reference", "receivedAt"}
    optional = {"url", "ticketStatus", "sourceIssueId",
                "sourceLinearIssueId", "workflowStatus"}
    case = {"kind": "inbox_summary", "valueIsDict": isinstance(value, dict),
            "requiredSubset": None, "hasExtraKeys": None, "sidKindCat": None}
    for name in _STAGE_B + _FINAL:
        case[name] = None
    if not case["valueIsDict"]:
        return case
    case["requiredSubset"] = bool(required.issubset(value))
    if not case["requiredSubset"]:
        return case
    case["hasExtraKeys"] = bool(set(value) - required - optional)
    if case["hasExtraKeys"]:
        return case
    received = value["receivedAt"]
    url = value.get("url", "")
    # 子判定一 status
    case["statusKindIsIssueStatus"] = value.get("kind") == "issue_status"
    if case["statusKindIsIssueStatus"]:
        case["statusSourceGithub"] = source == "github"
        if case["statusSourceGithub"]:
            case["ticketStatusOpenClosed"] = (
                value.get("ticketStatus") in ("open", "closed"))
        status_valid = bool(case["statusSourceGithub"]
                            and case["ticketStatusOpenClosed"])
    else:
        case["ticketStatusNotIn"] = "ticketStatus" not in value
        status_valid = case["ticketStatusNotIn"]
    # 子判定二 workflow
    workflow_status = value.get("workflowStatus")
    case["workflowKindIsLinearIssueStatus"] = (
        value.get("kind") == "linear_issue_status")
    if case["workflowKindIsLinearIssueStatus"]:
        case["workflowSourceLinear"] = source == "linear"
        alive = case["workflowSourceLinear"]
        if alive:
            case["workflowIsStr"] = isinstance(workflow_status, str)
            alive = case["workflowIsStr"]
        if alive:
            case["workflowStripNonEmpty"] = bool(workflow_status.strip())
            alive = case["workflowStripNonEmpty"]
        if alive:
            case["workflowLenLe128"] = len(workflow_status) <= 128
            alive = case["workflowLenLe128"]
        if alive:
            case["workflowNoNul"] = "\x00" not in workflow_status
            alive = case["workflowNoNul"]
        workflow_valid = alive
    else:
        case["workflowNotIn"] = "workflowStatus" not in value
        workflow_valid = case["workflowNotIn"]
    # 子判定三 sourceIssueId
    source_id = value.get("sourceIssueId")
    if value.get("kind") in ("issue_update", "issue_status"):
        case["sidKindCat"] = "update_status"
        case["sidSourceGithub"] = source == "github"
        alive = case["sidSourceGithub"]
        if alive:
            case["sidTypeInt"] = type(source_id) is int
            alive = case["sidTypeInt"]
        if alive:
            case["sidPositive"] = source_id > 0
            alive = case["sidPositive"]
        sid_valid = alive
    elif value.get("kind") in ("issue", "issue_comment"):
        case["sidKindCat"] = "issue_comment"
        case["sidSourceGithub"] = source == "github"
        sid_valid = case["sidSourceGithub"]
        if sid_valid:
            case["sidNotIn"] = "sourceIssueId" not in value
            if not case["sidNotIn"]:
                case["sidTypeInt"] = type(source_id) is int
                if case["sidTypeInt"]:
                    case["sidPositive"] = source_id > 0
                sid_valid = bool(case["sidTypeInt"] and case["sidPositive"])
    else:
        case["sidKindCat"] = "other"
        case["sidNotIn"] = "sourceIssueId" not in value
        sid_valid = case["sidNotIn"]
    # 子判定四 sourceLinearIssueId
    linear_source_id = value.get("sourceLinearIssueId")
    case["linearKindInSet"] = value.get("kind") in (
        "linear_issue", "linear_issue_update", "linear_issue_status",
        "linear_issue_comment")
    if case["linearKindInSet"]:
        case["linearNotIn"] = "sourceLinearIssueId" not in value
        linear_valid = case["linearNotIn"]
        if not linear_valid:
            case["linearSourceLinear"] = source == "linear"
            alive = case["linearSourceLinear"]
            if alive:
                case["linearIdIsStr"] = isinstance(linear_source_id, str)
                alive = case["linearIdIsStr"]
            if alive:
                case["linearIdUuid"] = re.fullmatch(
                    LINEAR_UUID_PATTERN, linear_source_id) is not None
                alive = case["linearIdUuid"]
            linear_valid = alive
    else:
        case["linearNotIn"] = "sourceLinearIssueId" not in value
        linear_valid = case["linearNotIn"]
    # 终链 and 短路
    case["kindIsStr"] = isinstance(value["kind"], str)
    if not case["kindIsStr"]:
        return case
    case["kindInKinds"] = value["kind"] in kinds
    if not case["kindInKinds"]:
        return case
    if not (status_valid and workflow_valid and sid_valid and linear_valid):
        return case
    case["titleIsStr"] = isinstance(value["title"], str)
    if not case["titleIsStr"]:
        return case
    case["titleLenLe160"] = len(value["title"]) <= 160
    if not case["titleLenLe160"]:
        return case
    case["referenceIsStr"] = isinstance(value["reference"], str)
    if not case["referenceIsStr"]:
        return case
    case["referenceLenLe128"] = len(value["reference"]) <= 128
    if not case["referenceLenLe128"]:
        return case
    case["urlIsStr"] = isinstance(url, str)
    if not case["urlIsStr"]:
        return case
    case["urlEmptyOrSafe"] = bool(not url or _safe_source_url(source, url) == url)
    if not case["urlEmptyOrSafe"]:
        return case
    case["receivedIsNone"] = received is None
    if case["receivedIsNone"]:
        return case
    case["receivedTypeNumeric"] = type(received) in (int, float)
    if not case["receivedTypeNumeric"]:
        return case
    case["receivedNonNeg"] = received >= 0
    if not case["receivedNonNeg"]:
        return case
    case["receivedFiniteOk"] = bool(
        type(received) is not float or math.isfinite(received))
    return case


def _valid_inbox_summary(value, source):
    """判定唯一来源 Rust issue-inbox-summary-check；Rust 不可用
    fail-closed 返回 False（绝不放行无效摘要展示），记
    LAST_RUST_ERROR。事实提取异常按 oracle 短路点原样抛出。"""
    if _rust_disabled():
        return _valid_inbox_summary_python(value, source)
    global LAST_RUST_ERROR
    case = _inbox_summary_case(value, source)
    try:
        verdict = _judge(case)
    except _RustUnavailable as exc:
        LAST_RUST_ERROR = str(exc)
        return False
    return verdict["valid"]


def recent(path, queue, source, *, limit=INBOX_MAX_ITEMS, policy=None):
    """Return bounded event metadata only; never expose webhook bodies or signatures."""
    queues = {"github_issues", "github_check_runs", "github_pr_feedback", "linear_issues"}
    expected_source = "linear" if queue == "linear_issues" else "github"
    if queue not in queues or source != expected_source:
        raise ValueError("invalid intake inbox source")
    if type(limit) is not int or not 1 <= limit <= INBOX_MAX_ITEMS:
        raise ValueError("invalid intake inbox limit")
    root, dirs = _layout(path)
    rows = {}

    def candidates():
        for state, folder in dirs.items():
            for record_path in folder.glob("*.json"):
                key = record_path.name[:-5]
                if len(key) != 64 or any(char not in "0123456789abcdef" for char in key):
                    raise ValueError("invalid queue record name")
                try:
                    modified = record_path.lstat().st_mtime_ns
                except FileNotFoundError:
                    continue
                yield modified, state, key, record_path

    with _lock(root, ".queue.lock"):
        selected = heapq.nlargest(limit * 4, candidates(), key=lambda item: (item[0], item[1], item[2]))
        for _, state, key, record_path in selected:
            try:
                payload = _read(record_path)
            except FileNotFoundError:
                continue
            if state in ("pending", "processing"):
                if not _valid_pending_metadata(payload):
                    continue
                raw = _decoded_body(payload)
                summary = _event_summary(source, raw, payload.get("eventName"), payload.get("receivedAt"),
                                         policy=policy)
            else:
                if (not isinstance(payload, dict) or type(payload.get("version")) is not int
                        or payload.get("version") != 1 or payload.get("status") != state
                        or not _valid_digest(payload.get("digest"))):
                    continue
                summary = payload.get("inbox")
            if not _valid_inbox_summary(summary, source):
                continue
            summary = dict(summary)
            summary.setdefault("url", "")
            item = dict(id=key, queue=queue, source=source, status=state, **summary)
            if state == "processed" and _valid_proposal_request(payload.get("proposalRequest")):
                item["proposalRequest"] = payload["proposalRequest"]
            previous = rows.get(key)
            priority = {"pending": 0, "processing": 1, "failed": 2, "processed": 3}
            if previous is None or priority[state] > priority[previous["status"]]:
                rows[key] = item
        result = sorted(rows.values(), key=lambda item: (item["receivedAt"] or 0, item["id"]), reverse=True)
        return result[:limit]


def ticket_history(path, queue, source, item_id, *, policy=None):
    """Return bounded safe receipt metadata for one issue visible in the inbox."""
    if queue not in ("github_issues", "linear_issues"):
        raise ValueError("unsupported ticket history queue")
    expected_source = "linear" if queue == "linear_issues" else "github"
    if source != expected_source or not isinstance(item_id, str) or not _valid_digest(item_id):
        raise ValueError("invalid ticket history identity")
    items = recent(path, queue, source, limit=INBOX_MAX_ITEMS, policy=policy)
    anchor = next((item for item in items if item["id"] == item_id), None)
    if anchor is None:
        raise ValueError("ticket history is unavailable")
    kinds = (("issue", "issue_update", "issue_status", "issue_comment") if source == "github" else
             ("linear_issue", "linear_issue_update", "linear_issue_status", "linear_issue_comment"))
    if anchor["kind"] not in kinds:
        raise ValueError("ticket history is unavailable")
    identity_key = "sourceIssueId" if source == "github" else "sourceLinearIssueId"
    identity = anchor.get(identity_key)
    if (source == "linear" and identity is None and anchor["kind"] == "linear_issue_comment"
            and re.fullmatch(LINEAR_UUID_PATTERN, anchor["reference"])):
        identity = anchor["reference"].lower()
    matches = [item for item in items if item["kind"] in kinds and (
        item["id"] == anchor["id"]
        or (identity is not None and item.get(identity_key) == identity))]
    matches.sort(key=lambda item: (item["receivedAt"] or 0, item["id"]))
    ticket_reference = anchor["reference"]
    if source == "linear":
        ticket_reference = next((item["reference"] for item in reversed(matches)
                                 if item["kind"] in ("linear_issue", "linear_issue_update", "linear_issue_status")
                                 and not re.fullmatch(LINEAR_UUID_PATTERN, item["reference"])), "")
    events = []
    related_proposal = None
    for item in matches:
        event = {key: item[key] for key in (
            "kind", "title", "reference", "status", "receivedAt", "url", "ticketStatus",
            "workflowStatus", "proposalRequest") if key in item}
        if source == "linear":
            event["reference"] = ticket_reference
        if (item["status"] == "processed"
                and item["kind"] in ("issue", "issue_update", "linear_issue", "linear_issue_update")
                and _valid_proposal_request(item.get("proposalRequest"))):
            related_proposal = item["proposalRequest"]
        if item["kind"] in ("issue_status", "linear_issue_status") and related_proposal is not None:
            event["relatedProposalRequest"] = related_proposal
        events.append(event)
    if source == "linear" and re.fullmatch(LINEAR_UUID_PATTERN, ticket_reference):
        ticket_reference = ""
    return {"source": source, "reference": ticket_reference, "title": anchor["title"],
            "events": events, "limit": INBOX_MAX_ITEMS}


def _quarantine_pending(dirs, path, payload):
    raw = _decoded_body(payload)
    digest = hashlib.sha256(raw if raw is not None else path.read_bytes()).hexdigest()
    failed = dirs["failed"] / path.name
    if failed.exists() or failed.is_symlink():
        raise ValueError("conflicting failed queue receipt")
    _atomic_json(path, {"version": 1, "digest": digest, "status": "failed"})
    os.replace(path, failed)


def _atomic_json(path, value):
    fd, name = tempfile.mkstemp(prefix=".pending-", dir=path.parent)
    try:
        os.fchmod(fd, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as stream:
            fd = -1
            json.dump(value, stream, ensure_ascii=False, sort_keys=True)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(name, path)
        dfd = os.open(path.parent, os.O_RDONLY | getattr(os, "O_DIRECTORY", 0))
        try:
            os.fsync(dfd)
        finally:
            os.close(dfd)
    finally:
        if fd >= 0:
            os.close(fd)
        try:
            os.unlink(name)
        except FileNotFoundError:
            pass


def _identity(policy, raw):
    event = json.loads(raw)
    if policy.get("source") == "linear":
        object_id = event["data"].get("id")
        if not isinstance(object_id, str) or not object_id:
            raise ValueError("invalid Linear issue identity")
        if event.get("type") == "Comment":
            identity = (policy["organization"] + "\0linear_issue_comment\0" + object_id)
        elif event.get("action") == "update":
            # Distinct signed updates are independently actionable; exact
            # redeliveries still map to the same private queue record.
            event_digest = hashlib.sha256(raw).hexdigest()
            identity = (policy["organization"] + "\0linear_issue_update\0"
                        + object_id + "\0" + event_digest)
        else:
            # Keep existing issue-create queue names stable across upgrades.
            identity = policy["organization"] + "\0linear_issue\0" + object_id
    elif "check_run" in event:
        object_id = event["check_run"]["id"]
        if type(object_id) is not int or object_id < 1:
            raise ValueError("invalid check-run identity")
        identity = policy["repository"] + "\0check_run\0" + str(object_id)
    elif "comment" in event and "issue" in event and "pull_request" not in event:
        object_id = event["comment"].get("id")
        if type(object_id) is not int or object_id < 1:
            raise ValueError("invalid issue-comment identity")
        identity = policy["repository"] + "\0issue_comment\0" + str(object_id)
    elif "review" in event or "comment" in event:
        kind = "pull_request_review" if "review" in event else "pull_request_review_comment"
        obj = event["review"] if "review" in event else event["comment"]
        object_id = obj.get("id")
        if type(object_id) is not int or object_id < 1:
            raise ValueError("invalid pull-request feedback identity")
        identity = policy["repository"] + "\0" + kind + "\0" + str(object_id)
    elif event.get("action") == "edited" and isinstance(event.get("issue"), dict):
        object_id = event["issue"].get("id")
        if type(object_id) is not int or object_id < 1:
            raise ValueError("invalid issue-update identity")
        identity = (policy["repository"] + "\0issue_update\0" + str(object_id) + "\0"
                    + hashlib.sha256(raw).hexdigest())
    elif event.get("action") in ("closed", "reopened") and isinstance(event.get("issue"), dict):
        object_id = event["issue"].get("id")
        if type(object_id) is not int or object_id < 1:
            raise ValueError("invalid issue status identity")
        identity = (policy["repository"] + "\0issue_status\0" + str(object_id) + "\0"
                    + event["action"] + "\0" + hashlib.sha256(raw).hexdigest())
    else:
        return issue_event.github_issue_opened_identity(policy, event)
    return hashlib.sha256(identity.encode()).hexdigest()


def enqueue(path, policy, raw, signature, secret, event_name, *, now=None):
    """Verify the event, persist the signed body privately, and return without model calls."""
    current = time.time() if now is None else now
    linear = policy.get("source") == "linear"
    issue_event.verify(policy, raw, secret=secret, signature=signature, event_name=event_name,
                       now=current, check_timestamp=not linear)
    key = _identity(policy, raw)
    digest = hashlib.sha256(raw).hexdigest()
    root, dirs = _layout(path)
    with _lock(root, ".queue.lock"):
        locations = [(name, dirs[name] / (key + ".json"))
                     for name in ("pending", "processing", "processed", "failed")]
        for name, record_path in locations:
            if record_path.exists() or record_path.is_symlink():
                record = _read(record_path)
                if type(record.get("version")) is not int or record.get("version") != 1 or record.get("digest") != digest:
                    raise EventConflict("issue identity already has different content")
                if name == "failed":
                    if linear:
                        try:
                            issue_event.verify(policy, raw, secret=secret, signature=signature,
                                               event_name=event_name, now=current)
                        except ValueError as exc:
                            raise EventRejected("Linear webhook is outside the freshness window") from exc
                    if len(list(dirs["pending"].glob("*.json"))) + len(list(dirs["processing"].glob("*.json"))) >= MAX_PENDING:
                        raise OverflowError("issue inbox is full")
                    payload = {"version": 1, "digest": digest, "body": base64.b64encode(raw).decode("ascii"),
                               "signature": signature, "eventName": event_name, "attempts": 0,
                               "nextAttemptAt": 0, "receivedAt": current}
                    _atomic_json(dirs["pending"] / (key + ".json"), payload)
                    try:
                        record_path.unlink()
                    except FileNotFoundError:
                        # A worker may have reconciled the stale failure after
                        # observing the durable pending record.
                        pass
                    return "queued"
                return "duplicate" if name == "processed" else "queued"
        if linear:
            try:
                issue_event.verify(policy, raw, secret=secret, signature=signature,
                                   event_name=event_name, now=current)
            except ValueError as exc:
                raise EventRejected("Linear webhook is outside the freshness window") from exc
        if len(list(dirs["pending"].glob("*.json"))) + len(list(dirs["processing"].glob("*.json"))) >= MAX_PENDING:
            raise OverflowError("issue inbox is full")
        payload = {"version": 1, "digest": digest, "body": base64.b64encode(raw).decode("ascii"),
                   "signature": signature, "eventName": event_name, "attempts": 0,
                   "nextAttemptAt": 0, "receivedAt": current}
        _atomic_json(dirs["pending"] / (key + ".json"), payload)
    return "queued"


def _recover_processing(dirs):
    for source in sorted(dirs["processing"].glob("*.json")):
        if source.is_symlink() or not stat.S_ISREG(source.lstat().st_mode):
            raise ValueError("invalid processing record")
        finals = [dirs[name] / source.name for name in ("processed", "failed")
                  if (dirs[name] / source.name).exists() or (dirs[name] / source.name).is_symlink()]
        if len(finals) > 1:
            raise ValueError("conflicting final queue receipts")
        if finals:
            active = _read(source)
            receipt = _read(finals[0])
            if (type(receipt.get("version")) is not int or receipt.get("version") != 1
                    or receipt.get("status") != ("processed" if finals[0].parent == dirs["processed"] else "failed")
                    or active.get("digest") != receipt.get("digest")):
                raise ValueError("conflicting interrupted queue records")
            source.unlink()
            continue
        target = dirs["pending"] / source.name
        if target.exists() or target.is_symlink():
            pending = _read(target)
            processing = _read(source)
            if pending.get("digest") != processing.get("digest"):
                raise ValueError("conflicting interrupted queue records")
            source.unlink()
        else:
            os.replace(source, target)


def _recover_failed_redelivery(dirs):
    """Resolve the old failed receipt when a redelivery has advanced durably."""
    for failed in sorted(dirs["failed"].glob("*.json")):
        if failed.is_symlink() or not stat.S_ISREG(failed.lstat().st_mode):
            raise ValueError("invalid failed queue receipt")
        receipt = _read(failed)
        if (type(receipt.get("version")) is not int or receipt["version"] != 1
                or receipt.get("status") != "failed" or not _valid_digest(receipt.get("digest"))):
            raise ValueError("invalid failed queue receipt")
        peers = {}
        for state in ("pending", "processing", "processed"):
            peer = dirs[state] / failed.name
            if not peer.exists() and not peer.is_symlink():
                continue
            record = _read(peer)
            if (type(record.get("version")) is not int or record["version"] != 1
                    or record.get("digest") != receipt["digest"]):
                raise ValueError("conflicting failed redelivery records")
            if state == "processed" and record.get("status") != "processed":
                raise ValueError("invalid processed queue receipt")
            peers[state] = peer
        # pending only exists here after a failed event was explicitly re-delivered.
        # If processing already wrote success, success is the authoritative terminal state.
        if "processed" in peers:
            if "pending" in peers:
                peers["pending"].unlink()
            failed.unlink()
        elif "pending" in peers:
            failed.unlink()


def process_one(path, policy, secret, *, process=None, now=None):
    """Process one pending event; transient errors receive bounded delayed retries."""
    root, dirs = _layout(path)
    current = time.time() if now is None else now
    try:
        with _lock(root, ".worker.lock", nonblocking=True):
            # Serialize failed-receipt reconciliation with enqueue's durable
            # pending-write + failed-unlink sequence.
            with _lock(root, ".queue.lock"):
                _recover_failed_redelivery(dirs)
            _recover_processing(dirs)
            for pending in sorted(dirs["pending"].glob("*.json")):
                try:
                    payload = _read(pending)
                except (json.JSONDecodeError, UnicodeDecodeError):
                    _quarantine_pending(dirs, pending, None)
                    continue
                if not _valid_pending_metadata(payload):
                    _quarantine_pending(dirs, pending, payload)
                    continue
                if payload.get("nextAttemptAt", 0) > current:
                    continue
                active = dirs["processing"] / pending.name
                os.replace(pending, active)
                inbox_summary = None
                try:
                    raw = base64.b64decode(payload["body"], validate=True)
                    digest = hashlib.sha256(raw).hexdigest()
                    if digest != payload["digest"]:
                        raise ValueError("queue body digest mismatch")
                    received_at = payload.get("receivedAt")
                    if policy.get("source") == "linear" and (type(received_at) not in (int, float)
                            or received_at < 0 or type(received_at) is float and not math.isfinite(received_at)):
                        raise ValueError("Linear queue record has no valid receive time")
                    inbox_summary = _event_summary(policy.get("source"), raw,
                                                   payload.get("eventName"), received_at, policy=policy)
                    issue_event.verify(policy, raw, secret=secret, signature=payload["signature"],
                                       event_name=payload["eventName"], now=received_at)
                    event = json.loads(raw)
                    status_only = (policy.get("source") == "github" and payload.get("eventName") == "issues"
                                   and event.get("action") in ("closed", "reopened"))
                    linear_status_change = (issue_event.linear_issue_status_change(event)
                                            if policy.get("source") == "linear"
                                            and event.get("type") == "Issue"
                                            and event.get("action") == "update"
                                            and policy.get("acceptIssueStatusUpdates") is True else None)
                    linear_status_only = (linear_status_change is not None
                                          and not (policy.get("acceptIssueUpdates") is True
                                                   and issue_event.linear_update_changes_content(event)))
                    if status_only or linear_status_only:
                        expected_kind = "issue_status" if status_only else "linear_issue_status"
                        if not isinstance(inbox_summary, dict) or inbox_summary.get("kind") != expected_kind:
                            raise ValueError("issue status summary unavailable")
                        receipt = {"version": 1, "digest": digest, "status": "processed"}
                    else:
                        runner = process or goal_intake.process
                        result = runner(policy, "plan", raw.decode("utf-8"), event_secret=secret,
                                        event_signature=payload["signature"], event_name=payload["eventName"],
                                        event_received_at=received_at)
                        proposal_request = result.get("requestId") if isinstance(result, dict) else None
                        if (not isinstance(result, dict) or result.get("state") != "proposal_ready"
                                or not _valid_proposal_request(proposal_request)):
                            raise ValueError("proposal is not ready")
                        receipt = {"version": 1, "digest": digest, "status": "processed",
                                   "proposalRequest": proposal_request}
                    if inbox_summary is not None:
                        receipt["inbox"] = inbox_summary
                    _atomic_json(dirs["processed"] / active.name, receipt)
                    active.unlink()
                except (ValueError, KeyError, TypeError, BlockedError) as exc:
                    receipt = {"version": 1, "digest": payload.get("digest", ""), "status": "failed"}
                    if inbox_summary is not None:
                        receipt["inbox"] = inbox_summary
                    _atomic_json(dirs["failed"] / active.name, receipt)
                    active.unlink()
                except Exception:
                    attempts = payload["attempts"] + 1
                    if attempts > len(RETRY_DELAYS):
                        receipt = {"version": 1, "digest": payload["digest"], "status": "failed"}
                        if inbox_summary is not None:
                            receipt["inbox"] = inbox_summary
                        _atomic_json(dirs["failed"] / active.name, receipt)
                        active.unlink()
                    else:
                        payload["attempts"] = attempts
                        payload["nextAttemptAt"] = current + RETRY_DELAYS[attempts - 1]
                        _atomic_json(dirs["pending"] / active.name, payload)
                        active.unlink()
                return True
            return False
    except BlockingIOError:
        return False


def serve(path, policy, secret, stop):
    """Run as a daemon alongside the loopback HTTP server; the inbox survives restart."""
    while not stop.is_set():
        try:
            worked = process_one(path, policy, secret)
        except Exception:
            worked = False
        if not worked:
            stop.wait(1)
