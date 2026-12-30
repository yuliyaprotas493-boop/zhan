"""Verify raw webhook bytes supplied by an existing trusted host receiver.

非密钥纯判定四件（linear_update_changes_content /
linear_issue_status_change / linear_comment_author_allowed /
github_issue_update_changes）为 Rust 单判定 console-core
issue-event-check（加速Rust5；GLM 额度耗尽明标降级不调用）：本模块
只提取事实（相关字段、保类型编码，policy 只取两字段），判定唯一
来源 Rust。verify/HMAC/secret/signature/时间新鲜度不迁 Rust，
stdin/事实不传 secret，子进程只传最小 env（仅 PATH，密钥类键
CONSOLE_EVENT_SECRET/LINEAR_EVENT_SECRET 等一律剥离不继承），
仍在本模块。二进制缺失/超时/畸形（含缺 value 键、stdout 非法
UTF-8）fail-closed：bool 两件返回 False，status/github 两件抛
ValueError unavailable，LAST_RUST_ERROR 记因，不回落造绿。
孤立代理残余：webhook JSON 的 \\ud800 转义可达 Python 孤立代理，
不可往返 Rust，按拒绝方向收敛（bool 两件 False、status/github
抛 unavailable），非「生产 JSON 域不受影响」。
回滚 ISSUE_EVENT_RUST_CHECK=0 纯 Python 原判定降级非等价明标
（_*_python 仅供回滚与矩阵 oracle），只许限时应急。
批量入口 judge_batch（加速Rust12）：多条判定一次 spawn 走
console-core batch-check（判定源与单条共用 Rust check_case，
信封逻辑共用 backend/batch_check.py），结果按序处理与逐条
单判定等价（bool 两件故障返回 False、status/github 两件
故障抛 ValueError unavailable、语义异常原类型抛、首错后条
不处理）；真实面 verify 的 linear status+content 两件与
goal_web linear 三件合批。回滚 BATCH_RUST_CHECK=0 逐条单
spawn 性能降级明标（判定等价矩阵守）；verify/HMAC/secret
绝不入批量 stdin，policy 只取既有两字段，env 仅 PATH。
"""
import hashlib
import hmac
import json
import math
import os
import re
import subprocess
import time
from pathlib import Path
from datetime import datetime


def _linear_update_changes_content_python(event):
    if not isinstance(event, dict) or not isinstance(event.get("updatedFrom"), dict):
        return False
    previous = event["updatedFrom"]
    current = event.get("data")
    if not isinstance(current, dict):
        return False
    return any(key in previous and previous[key] != current.get(key)
               for key in ("title", "description"))


def _linear_issue_status_change_python(event):
    """Return a validated Linear workflow transition, or None for other edits."""
    if not isinstance(event, dict):
        return None
    previous = event.get("updatedFrom")
    if not isinstance(previous, dict) or "stateId" not in previous:
        return None
    old_id = previous["stateId"]
    data = event.get("data")
    state = data.get("state") if isinstance(data, dict) else None
    token = r"[A-Za-z0-9._:-]{1,128}"
    state_type = state.get("type") if isinstance(state, dict) else None
    if (old_id is not None and (not isinstance(old_id, str) or not re.fullmatch(token, old_id))
            or not isinstance(state, dict)
            or not isinstance(state.get("id"), str) or not re.fullmatch(token, state["id"])
            or not isinstance(state.get("name"), str) or not state["name"].strip()
            or len(state["name"]) > 128 or "\x00" in state["name"]
            or state_type is not None and (not isinstance(state_type, str)
                                           or not re.fullmatch(r"[A-Za-z0-9_-]{1,32}", state_type))):
        raise ValueError("invalid Linear issue workflow state")
    if old_id == state["id"]:
        return None
    return {"previousId": old_id, "id": state["id"], "name": state["name"], "type": state_type}


def _linear_comment_author_allowed_python(policy, event):
    if (policy.get("acceptIssueComments") is not True or not isinstance(event, dict)
            or event.get("type") != "Comment" or event.get("action") != "create"):
        return False
    data = event.get("data")
    user_id = data.get("userId") if isinstance(data, dict) else None
    allowed = policy.get("issueCommenterIds", [])
    return (isinstance(user_id, str) and isinstance(allowed, list)
            and any(isinstance(item, str) and item.casefold() == user_id.casefold() for item in allowed))


def _github_issue_update_changes_python(event):
    if not isinstance(event, dict) or event.get("action") != "edited":
        return []
    issue = event.get("issue")
    changes = event.get("changes")
    if (not isinstance(issue, dict) or "pull_request" in issue
            or not isinstance(changes, dict) or not changes
            or set(changes) - {"title", "body"}):
        raise ValueError("invalid GitHub issue-update fields")
    changed = []
    for field in ("title", "body"):
        if field not in changes:
            continue
        delta = changes[field]
        current = issue.get(field)
        if not isinstance(delta, dict) or "from" not in delta:
            raise ValueError("invalid prior GitHub issue text")
        previous = delta["from"]
        if field == "title":
            if (not isinstance(previous, str) or not previous.strip() or len(previous) > 256
                    or "\x00" in previous or previous == current):
                raise ValueError("invalid prior GitHub issue title")
        elif (previous is not None and (not isinstance(previous, str) or "\x00" in previous)
              or current is not None and (not isinstance(current, str) or "\x00" in current)
              or previous == current):
            raise ValueError("invalid prior GitHub issue body")
        changed.append(field)
    if not changed:
        raise ValueError("GitHub issue update did not change title or body")
    return changed


# ---- Rust 单判定薄壳（加速Rust5） ----
# 判定唯一来源 console-core issue-event-check；本段只提取事实：
# 每件只取判定相关字段（policy 只取 acceptIssueComments/
# issueCommenterIds，verify 的 secret/signature 永不入此段），值按
# 矩阵 enc 保类型编码（int/float 带 __pnum、tuple/dict 带标记、bool
# 不算 int）；只判类别的字段（str/None/其余）以 __other_type 标记
# 其余类型不传原值。编码残余同矩阵：子类实例与基类不可区分、
# __other_type 值不保真、孤立代理字符不可往返（webhook JSON 的
# \ud800 转义可达，拒绝方向收敛 fail-closed，非不受影响）。子进程
# 只传最小 env（仅 PATH），secret 不经 stdin 也不经环境传 Rust。
LAST_RUST_ERROR = None
_RUST_TIMEOUT_SEC = 2


def _rust_disabled():
    """回滚开关动态读 env（免重启）；=0 时纯 Python 降级非等价明标。"""
    return os.environ.get("ISSUE_EVENT_RUST_CHECK", "").strip() == "0"


def _console_core_bin():
    env = os.environ.get("CONSOLE_CORE_BIN", "").strip()
    if env:
        return Path(env).expanduser()
    return Path(__file__).resolve().parents[1] / "core-rust" / "target" / "release" / "console-core"


def _int_repr(v):
    """int 十进制 repr；超 Python digit 上限时分块保真（同 goal_contract）。"""
    try:
        return str(v)
    except ValueError:
        pass
    n = int(v)
    if n == 0:
        return "0"
    sign = "-" if n < 0 else ""
    n = abs(n)
    chunks = []
    while n:
        n, rem = divmod(n, 10 ** 1000)
        chunks.append(rem)
    head = str(chunks.pop())
    return sign + head + "".join(f"{c:01000d}" for c in reversed(chunks))


def _encode(v):
    """保类型编码，与 scripts/matrix-issue-event.py enc 逐字同口径。"""
    if v is None or isinstance(v, (bool, str)):
        return v
    if isinstance(v, int):
        return {"__pnum": True, "kind": "int", "repr": _int_repr(v)}
    if isinstance(v, float):
        d = {"__pnum": True, "kind": "float", "repr": str(v)}
        if math.isfinite(v):
            d["value"] = v
        else:
            d["value"] = 0
            d["special"] = "nan" if math.isnan(v) else ("inf" if v > 0 else "-inf")
        return d
    if isinstance(v, list):
        return [_encode(x) for x in v]
    if isinstance(v, tuple):
        return {"__tuple": [_encode(x) for x in v]}
    if isinstance(v, dict):
        return {"__dict": [[_encode(k), _encode(x)] for k, x in v.items()]}
    return {"__other_type": type(v).__name__}


def _marker(v):
    """只判类别处：非目标类型只传类型名，不传原值。"""
    return {"__other_type": type(v).__name__}


def _cat(v):
    """str/None 保真，其余只传类型标记（判定只看类别与 str 内容处）。"""
    return v if v is None or isinstance(v, str) else _marker(v)


def _pick(d, keys, encode=_encode):
    return {"__dict": [[k, encode(d[k])] for k in keys if k in d]}


def _container(d, keys, encode=_encode):
    return _pick(d, keys, encode) if isinstance(d, dict) else _marker(d)


def _content_event_fact(event):
    if not isinstance(event, dict):
        return _marker(event)
    pairs = []
    for key in ("updatedFrom", "data"):
        if key in event:
            # title/description 值参与相等比较，全量保类型编码
            pairs.append([key, _container(event[key], ("title", "description"))])
    return {"__dict": pairs}


def _status_event_fact(event):
    if not isinstance(event, dict):
        return _marker(event)
    pairs = []
    if "updatedFrom" in event:
        pairs.append(["updatedFrom", _container(event["updatedFrom"], ("stateId",), _cat)])
    if "data" in event:
        data = event["data"]
        if isinstance(data, dict):
            dpairs = []
            if "state" in data:
                dpairs.append(["state", _container(data["state"], ("id", "name", "type"), _cat)])
            pairs.append(["data", {"__dict": dpairs}])
        else:
            pairs.append(["data", _marker(data)])
    return {"__dict": pairs}


def _comment_facts(policy, event):
    if isinstance(policy, dict):
        ppairs = []
        if "acceptIssueComments" in policy:
            # 判定只看 is True，其余一律 False 不传原值
            ppairs.append(["acceptIssueComments", policy["acceptIssueComments"] is True])
        if "issueCommenterIds" in policy:
            allowed = policy["issueCommenterIds"]
            ppairs.append(["issueCommenterIds",
                           [_cat(item) for item in allowed]
                           if isinstance(allowed, list) else _marker(allowed)])
        policy_fact = {"__dict": ppairs}
    else:
        # 非 dict：只传类型名，Rust 按原口径抛 AttributeError
        policy_fact = _marker(policy)
    if not isinstance(event, dict):
        return policy_fact, _marker(event)
    pairs = []
    for key in ("type", "action"):
        if key in event:
            pairs.append([key, _cat(event[key])])
    if "data" in event:
        pairs.append(["data", _container(event["data"], ("userId",), _cat)])
    return policy_fact, {"__dict": pairs}


def _github_event_fact(event):
    if not isinstance(event, dict):
        return _marker(event)
    pairs = []
    if "action" in event:
        pairs.append(["action", _cat(event["action"])])
    if "issue" in event:
        issue = event["issue"]
        if isinstance(issue, dict):
            ipairs = []
            if "pull_request" in issue:
                ipairs.append(["pull_request", None])  # 只判存在
            for field in ("title", "body"):
                if field in issue:
                    ipairs.append([field, _cat(issue[field])])
            pairs.append(["issue", {"__dict": ipairs}])
        else:
            pairs.append(["issue", _marker(issue)])
    if "changes" in event:
        changes = event["changes"]
        if isinstance(changes, dict):
            cpairs = []
            for key, delta in changes.items():
                if isinstance(key, str) and key in ("title", "body"):
                    fact = _container(delta, ("from",), _cat)
                else:
                    fact = None  # 额外键只判键本身，值不传
                cpairs.append([_encode(key), fact])
            pairs.append(["changes", {"__dict": cpairs}])
        else:
            pairs.append(["changes", _marker(changes)])
    return {"__dict": pairs}


class _RustUnavailable(Exception):
    pass


def _rust_subprocess_env():
    """子进程最小 env：纯判定不需要任何 env，只留 PATH。

    父进程常含 CONSOLE_EVENT_SECRET/LINEAR_EVENT_SECRET 等密钥，
    一律不继承传 Rust（stdin/事实同样不传 secret）。
    """
    path = os.environ.get("PATH")
    return {"PATH": path} if path else {}


def _run_issue_event_rust(case, malformed_as_result=False):
    # malformed_as_result 仅 judge_batch 回滚路 opt-in：单条结构
    # 畸形 exit 2 还原为与 batch-check 逐条 malformed 同形
    # {status:malformed,error:<e>}（同 check_case Err，仅剥单条
    # 信封前缀），交共用逐条处理收敛；默认 False 口径不变。
    binp = _console_core_bin()
    if not binp.is_file() or not os.access(binp, os.X_OK):
        raise _RustUnavailable(f"binary_missing_or_not_executable: {binp}")
    try:
        proc = subprocess.run(
            [str(binp), "issue-event-check", "--stdin"],
            input=json.dumps({"cases": [case]}, ensure_ascii=False),
            capture_output=True, text=True, timeout=_RUST_TIMEOUT_SEC,
            env=_rust_subprocess_env())
    except subprocess.TimeoutExpired:
        raise _RustUnavailable(f"timeout_{_RUST_TIMEOUT_SEC}s")
    except UnicodeDecodeError as exc:
        # stdout/stderr 非法 UTF-8：收敛 unavailable，不泄漏解码异常
        raise _RustUnavailable(f"malformed_output: invalid_utf8: {exc}")
    except (OSError, UnicodeEncodeError) as exc:
        raise _RustUnavailable(f"spawn_error: {exc}")
    try:
        doc = json.loads(proc.stdout)
    except (json.JSONDecodeError, ValueError):
        raise _RustUnavailable(f"malformed_output: {(proc.stdout or '').strip()[:200]}")
    if (malformed_as_result and proc.returncode == 2
            and isinstance(doc, dict) and doc.get("ok") is False
            and doc.get("code") == "malformed"
            and isinstance(doc.get("error"), str)
            and doc["error"].startswith("输入畸形: ")):
        return {"status": "malformed",
                "error": doc["error"][len("输入畸形: "):]}
    if proc.returncode != 0 or not isinstance(doc, dict) or doc.get("ok") is not True \
            or not isinstance(doc.get("results"), list) or len(doc["results"]) != 1:
        raise _RustUnavailable(f"rc={proc.returncode}: {str(doc)[:200]}")
    result = doc["results"][0]
    if not isinstance(result, dict) or result.get("status") not in ("ok", "error"):
        raise _RustUnavailable(f"malformed_result: {str(result)[:200]}")
    if result["status"] == "ok" and "value" not in result:
        raise _RustUnavailable(f"malformed_result: {str(result)[:200]}")
    if result["status"] == "error" and (
            result.get("errorType") not in ("ValueError", "AttributeError")
            or not isinstance(result.get("error"), str)):
        raise _RustUnavailable(f"malformed_result: {str(result)[:200]}")
    return result


def _judge(case):
    """返回 Rust 判定值；语义异常按原类型抛出，通道故障抛 _RustUnavailable。"""
    global LAST_RUST_ERROR
    try:
        result = _run_issue_event_rust(case)
    except _RustUnavailable as exc:
        LAST_RUST_ERROR = str(exc)
        raise
    LAST_RUST_ERROR = None
    if result["status"] == "ok":
        return result["value"]
    exc_type = {"ValueError": ValueError,
                "AttributeError": AttributeError}[result["errorType"]]
    raise exc_type(result["error"])


def _fail(mode, msg):
    if mode == "false":
        return False
    raise ValueError(f"issue event check unavailable: {msg}")


def _call(case_factory, python_fn, args, shape, mode):
    global LAST_RUST_ERROR
    if _rust_disabled():
        return python_fn(*args)
    try:
        case = case_factory()
    except (RecursionError, ValueError) as exc:
        # 编码异常（循环结构等残余）收敛 fail-closed，不泄漏编码层原文
        LAST_RUST_ERROR = f"encode_error: {type(exc).__name__}: {exc}"
        return _fail(mode, LAST_RUST_ERROR)
    try:
        value = _judge(case)
    except _RustUnavailable as exc:
        return _fail(mode, str(exc))
    if not shape(value):
        LAST_RUST_ERROR = f"malformed_result: value {value!r}"[:200]
        return _fail(mode, LAST_RUST_ERROR)
    return value


def _shape_bool(v):
    return type(v) is bool


def _shape_status(v):
    return v is None or (
        isinstance(v, dict)
        and set(v) == {"previousId", "id", "name", "type"}
        and (v["previousId"] is None or isinstance(v["previousId"], str))
        and isinstance(v["id"], str) and isinstance(v["name"], str)
        and (v["type"] is None or isinstance(v["type"], str)))


def _shape_changes(v):
    return (isinstance(v, list)
            and all(isinstance(x, str) and x in ("title", "body") for x in v)
            and v == [f for f in ("title", "body") if f in v])


def linear_update_changes_content(event):
    """Rust 单判定；二进制故障 fail-closed 返回 False（不误报内容变化）。"""
    return _call(
        lambda: {"kind": "linear_update_changes_content",
                 "event": _content_event_fact(event)},
        _linear_update_changes_content_python, (event,), _shape_bool, "false")


def linear_issue_status_change(event):
    """Rust 单判定；二进制故障 fail-closed 抛 ValueError unavailable。"""
    return _call(
        lambda: {"kind": "linear_issue_status_change",
                 "event": _status_event_fact(event)},
        _linear_issue_status_change_python, (event,), _shape_status, "raise")


def linear_comment_author_allowed(policy, event):
    """Rust 单判定；二进制故障 fail-closed 返回 False（不放行评论者）。"""
    def case():
        policy_fact, event_fact = _comment_facts(policy, event)
        return {"kind": "linear_comment_author_allowed",
                "policy": policy_fact, "event": event_fact}
    return _call(case, _linear_comment_author_allowed_python,
                 (policy, event), _shape_bool, "false")


def github_issue_update_changes(event):
    """Rust 单判定；二进制故障 fail-closed 抛 ValueError unavailable。"""
    return _call(
        lambda: {"kind": "github_issue_update_changes",
                 "event": _github_event_fact(event)},
        _github_issue_update_changes_python, (event,), _shape_changes, "raise")


def github_pull_request_feedback_time(policy, event, *, now=None):
    """Return the signed feedback timestamp if it is timezone-aware and still fresh."""
    feedback = event.get("review") if isinstance(event, dict) else None
    if feedback is None and isinstance(event, dict):
        feedback = event.get("comment")
    timestamp_key = "submitted_at" if isinstance(event, dict) and "review" in event else "created_at"
    timestamp = feedback.get(timestamp_key) if isinstance(feedback, dict) else None
    if not isinstance(timestamp, str):
        raise ValueError("pull-request feedback timestamp required")
    try:
        parsed = datetime.fromisoformat(timestamp.replace("Z", "+00:00"))
        if parsed.tzinfo is None:
            raise ValueError("timezone required for pull-request feedback timestamp")
        event_at = parsed.timestamp()
    except (OverflowError, OSError, TypeError, ValueError) as exc:
        raise ValueError("invalid pull-request feedback timestamp") from exc
    current = time.time() if now is None else now
    ttl = policy.get("proposalTtlSeconds", 3600)
    if type(ttl) is not int or not 60 <= ttl <= 604800:
        raise ValueError("invalid pull-request feedback TTL")
    if event_at > current + 300:
        raise ValueError("pull-request feedback timestamp is in the future")
    if min(event_at, current) + ttl <= current:
        raise ValueError("pull-request feedback has expired")
    return event_at


def github_event_freshness(policy, event_at, *, now=None, event_kind="GitHub event",
                           expired_message=None):
    """Reject GitHub proposal events outside their signed timestamp-based TTL."""
    current = time.time() if now is None else now
    ttl = policy.get("proposalTtlSeconds", 3600)
    if (type(current) not in (int, float) or type(ttl) is not int or not 60 <= ttl <= 604800):
        raise ValueError("invalid " + event_kind + " TTL or receipt time")
    try:
        finite_current = math.isfinite(current)
    except OverflowError:
        finite_current = False
    if not finite_current or current < 0:
        raise ValueError("invalid " + event_kind + " TTL or receipt time")
    if event_at > current + 300:
        raise ValueError(event_kind + " timestamp is in the future")
    if min(event_at, current) + ttl <= current:
        raise ValueError(expired_message or event_kind + " has expired")
    return event_at


def github_issue_update_time(policy, event, *, now=None):
    """Return the signed issue-edit time only while its proposal TTL is fresh."""
    issue = event.get("issue") if isinstance(event, dict) else None
    timestamp = issue.get("updated_at") if isinstance(issue, dict) else None
    if not isinstance(timestamp, str):
        raise ValueError("GitHub issue-update timestamp required")
    try:
        parsed = datetime.fromisoformat(timestamp.replace("Z", "+00:00"))
        if parsed.tzinfo is None:
            raise ValueError("timezone required")
        event_at = parsed.timestamp()
    except (OverflowError, OSError, TypeError, ValueError) as exc:
        raise ValueError("invalid GitHub issue-update timestamp") from exc
    return github_event_freshness(policy, event_at, now=now, event_kind="GitHub issue-update",
                                  expired_message="GitHub issue update has expired")


def github_issue_opened_identity(policy, event):
    """Stable queue key for an already verified new issue, independent of planning."""
    object_id = event["issue"]["id"]
    if type(object_id) is not int or object_id < 1:
        raise ValueError("invalid issue identity")
    # Existing receipts use the case-sensitive repository, NUL and decimal ID.
    identity = policy["repository"] + "\0" + str(object_id)
    return hashlib.sha256(identity.encode()).hexdigest()


def github_issue_opened_time(policy, event, *, now=None):
    """Return the signed Issue creation time only while its proposal TTL is fresh."""
    issue = event.get("issue") if isinstance(event, dict) else None
    timestamp = issue.get("created_at") if isinstance(issue, dict) else None
    if not isinstance(timestamp, str):
        raise ValueError("GitHub issue creation timestamp required")
    try:
        parsed = datetime.fromisoformat(timestamp.replace("Z", "+00:00"))
        if parsed.tzinfo is None:
            raise ValueError("timezone required")
        event_at = parsed.timestamp()
    except (OverflowError, OSError, TypeError, ValueError) as exc:
        raise ValueError("invalid GitHub issue creation timestamp") from exc
    return github_event_freshness(policy, event_at, now=now, event_kind="GitHub issue",
                                  expired_message="GitHub issue has expired")


def verify(policy, raw, *, secret=None, signature=None, event_name=None, now=None,
           check_timestamp=True, allow_ignored=False):
    source = policy["source"]
    secret = os.environ.get("CONSOLE_EVENT_SECRET", "") if secret is None else secret
    signature = os.environ.get("CONSOLE_EVENT_SIGNATURE", "") if signature is None else signature
    if not secret or not raw or len(raw) > 65536:
        raise ValueError
    expected = hmac.new(secret.encode(), raw, hashlib.sha256).hexdigest()
    if source == "github":
        expected = "sha256=" + expected
    if not hmac.compare_digest(expected, signature):
        raise ValueError
    event = json.loads(raw)
    if source == "github":
        accept_checks = policy.get("acceptFailedCheckRuns") is True
        accept_feedback = policy.get("acceptDeliveryFeedback") is True
        accept_issue_updates = policy.get("acceptIssueUpdates", False)
        accept_issue_comments = policy.get("acceptIssueComments") is True
        if ("acceptIssueUpdates" in policy and type(accept_issue_updates) is not bool
                or accept_issue_updates and (policy.get("eventKind") != "issue"
                or policy.get("acceptNewIssues") is not True or "eventObjectId" in policy
                or "deliveryCommit" in policy)):
            raise ValueError("invalid issue-update policy")
        if ("acceptIssueComments" in policy and type(policy["acceptIssueComments"]) is not bool
                or accept_issue_comments and (policy.get("eventKind") != "issue"
                or policy.get("acceptNewIssues") is not True or "eventObjectId" in policy
                or "deliveryCommit" in policy)):
            raise ValueError("invalid issue-comment policy")
        commenter_ids = policy.get("issueCommenterIds")
        if accept_issue_comments:
            if (not isinstance(commenter_ids, list) or not commenter_ids
                    or any(type(value) is not int or value < 1 for value in commenter_ids)
                    or len(set(commenter_ids)) != len(commenter_ids)):
                raise ValueError("invalid issue-comment author allowlist")
        elif "issueCommenterIds" in policy:
            raise ValueError("issue-comment author allowlist requires opt-in")
        if accept_checks and (policy.get("eventKind") != "check_run"
                              or "eventObjectId" in policy or "deliveryCommit" not in policy):
            raise ValueError("invalid failed-check policy")
        if accept_feedback and (policy.get("eventKind") != "pull_request_feedback"
                                or "eventObjectId" in policy or "deliveryCommit" not in policy):
            raise ValueError("invalid delivery-feedback policy")
        if accept_feedback and event_name is None:
            raise ValueError("GitHub feedback event name required")
        if event_name is not None:
            if accept_feedback:
                if event_name not in ("pull_request_review", "pull_request_review_comment"):
                    raise ValueError
            elif not ((policy.get("eventKind") == "issue" and event_name == "issues")
                      or (accept_issue_comments and event_name == "issue_comment")
                      or (policy.get("eventKind") == "check_run" and event_name == "check_run")):
                raise ValueError
        if event["repository"]["full_name"] != policy["repository"]:
            raise ValueError
        if event_name == "issue_comment":
            if not accept_issue_comments:
                raise ValueError("issue comments are not enabled")
            if event.get("action") != "created":
                if allow_ignored:
                    return raw.decode("utf-8")
                raise ValueError("only created issue comments are accepted")
            issue = event.get("issue")
            comment = event.get("comment")
            if not isinstance(issue, dict) or not isinstance(comment, dict):
                raise ValueError("invalid issue-comment event")
            if "pull_request" in issue:
                if allow_ignored:
                    return raw.decode("utf-8")
                raise ValueError("pull-request issue comments are not accepted")
            author_id = comment.get("user", {}).get("id") if isinstance(comment.get("user"), dict) else None
            if (type(issue.get("id")) is not int or issue["id"] < 1
                    or type(issue.get("number")) is not int or issue["number"] < 1
                    or not isinstance(issue.get("title"), str) or not issue["title"].strip()
                    or len(issue["title"]) > 256 or "\x00" in issue["title"]
                    or type(comment.get("id")) is not int or comment["id"] < 1
                    or not isinstance(comment.get("body"), str) or not comment["body"].strip()
                    or "\x00" in comment["body"] or type(author_id) is not int or author_id < 1
                    or not isinstance(comment.get("created_at"), str)):
                raise ValueError("invalid issue-comment object")
            try:
                created = datetime.fromisoformat(comment["created_at"].replace("Z", "+00:00"))
            except ValueError as exc:
                raise ValueError("invalid issue-comment timestamp") from exc
            if created.tzinfo is None:
                raise ValueError("timezone required for issue-comment timestamp")
            try:
                created_at = created.timestamp()
            except (OverflowError, OSError, TypeError, ValueError) as exc:
                raise ValueError("invalid issue-comment timestamp") from exc
            current = time.time() if now is None else now
            if created_at > current + 300:
                raise ValueError("issue-comment timestamp is in the future")
            if author_id not in commenter_ids:
                if allow_ignored:
                    return raw.decode("utf-8")
                raise ValueError("issue-comment author is not allowed")
            github_event_freshness(policy, created_at, now=current,
                                   event_kind="GitHub issue-comment",
                                   expired_message="GitHub issue-comment has expired")
            return raw.decode("utf-8")
        kinds = [k for k in ("comment", "review", "check_run") if k in event]
        if len(kinds) > 1:
            raise ValueError
        if accept_feedback:
            if not kinds or kinds[0] not in ("review", "comment"):
                raise ValueError
        elif (kinds or ["issue"])[0] != policy["eventKind"]:
            raise ValueError
        expected_kind = ("review" if event_name == "pull_request_review" else
                         "comment" if event_name == "pull_request_review_comment" else None)
        if expected_kind is not None and kinds[0] != expected_kind:
            raise ValueError
        if "review" in event or "comment" in event:
            obj = event.get("comment") or event.get("review")
            if (event["action"] not in ("submitted", "created")
                    or not isinstance(obj.get("body"), str) or not obj["body"].strip()):
                raise ValueError
            if accept_feedback:
                expected_action = "submitted" if "review" in event else "created"
                timestamp_key = "submitted_at" if "review" in event else "created_at"
                if (event["action"] != expected_action or type(obj.get("id")) is not int or obj["id"] < 1
                        or type(obj.get("user", {}).get("id")) is not int or obj["user"]["id"] < 1
                        or not isinstance(obj.get(timestamp_key), str)):
                    raise ValueError("invalid pull-request feedback object")
                if "review" in event and obj.get("state") != "changes_requested":
                    raise ValueError("only changes-requested reviews are accepted")
                github_pull_request_feedback_time(policy, event, now=now)
        elif "check_run" in event:
            obj = event["check_run"]
            if (event["action"] != "completed" or obj["conclusion"] != "failure"
                    or type(obj.get("id")) is not int or obj["id"] < 1
                    or type(obj.get("app", {}).get("id")) is not int
                    or obj["app"]["id"] < 1):
                raise ValueError
            if ("name" in obj and not isinstance(obj["name"], str)
                    or "output" in obj and obj["output"] is not None and not isinstance(obj["output"], dict)):
                raise ValueError("invalid check-run fields")
            output = obj.get("output") or {}
            if any(key in output and output[key] is not None and not isinstance(output[key], str)
                   for key in ("title", "summary")):
                raise ValueError("invalid check-run output")
            if accept_checks:
                completed = obj.get("completed_at")
                if not isinstance(completed, str):
                    raise ValueError("check-run completion time required")
                try:
                    parsed = datetime.fromisoformat(completed.replace("Z", "+00:00"))
                except ValueError as exc:
                    raise ValueError("invalid check-run completion time") from exc
                if parsed.tzinfo is None:
                    raise ValueError("timezone required for check-run completion time")
                try:
                    completed_at = parsed.timestamp()
                except (OverflowError, OSError, TypeError, ValueError) as exc:
                    raise ValueError("invalid check-run completion time") from exc
                github_event_freshness(policy, completed_at, now=now,
                                       event_kind="GitHub check-run",
                                       expired_message="GitHub check run has expired")
        else:
            obj = event["issue"]
            if policy.get("acceptNewIssues") is True:
                if (policy["eventKind"] != "issue" or "eventObjectId" in policy or "deliveryCommit" in policy
                        or type(obj.get("id")) is not int or obj["id"] < 1
                        or type(obj.get("number")) is not int or obj["number"] < 1
                        or not isinstance(obj.get("title"), str) or not obj["title"].strip()
                        or len(obj["title"]) > 256 or obj.get("body") is not None and not isinstance(obj["body"], str)):
                    raise ValueError("invalid issue trigger policy or object")
                action = event.get("action")
                if action == "opened":
                    github_issue_opened_time(policy, event, now=now)
                elif action == "edited":
                    if not accept_issue_updates:
                        if allow_ignored:
                            return raw.decode("utf-8")
                        raise ValueError("issue updates are not enabled")
                    if (type(obj.get("id")) is not int or obj["id"] < 1
                            or type(obj.get("number")) is not int or obj["number"] < 1
                            or not isinstance(obj.get("title"), str) or not obj["title"].strip()
                            or len(obj["title"]) > 256 or "\x00" in obj["title"]
                            or obj.get("body") is not None and not isinstance(obj["body"], str)
                            or isinstance(obj.get("body"), str) and "\x00" in obj["body"]):
                        raise ValueError("invalid edited GitHub issue")
                    github_issue_update_changes(event)
                    current = time.time() if now is None else now
                    github_issue_update_time(policy, event, now=current)
                elif action in ("closed", "reopened"):
                    expected_state = "closed" if action == "closed" else "open"
                    updated_at = obj.get("updated_at")
                    if ("pull_request" in obj or obj.get("state") != expected_state
                            or not isinstance(updated_at, str)):
                        raise ValueError("invalid issue status event")
                    try:
                        parsed = datetime.fromisoformat(updated_at.replace("Z", "+00:00"))
                    except ValueError as exc:
                        raise ValueError("invalid issue status timestamp") from exc
                    current = time.time() if now is None else now
                    if parsed.tzinfo is None or parsed.timestamp() > current + 300:
                        raise ValueError("invalid issue status timestamp")
                else:
                    raise ValueError("unsupported issue action")
            elif event.get("action") != "opened":
                raise ValueError
        if "deliveryCommit" in policy:
            expected = policy["deliveryCommit"]
            if not re.fullmatch(r"[0-9a-f]{40}", expected):
                raise ValueError("invalid delivery commit")
            if "check_run" in event:
                if (type(policy.get("checkAppId")) is not int or policy["checkAppId"] < 1
                        or obj.get("head_sha") != expected or obj["app"]["id"] != policy["checkAppId"]):
                    raise ValueError("check does not match delivery")
            elif "pull_request" in event and ("review" in event or "comment" in event):
                pr = event["pull_request"]
                user_id = obj.get("user", {}).get("id")
                if (type(pr.get("number")) is not int or pr["number"] != policy["pullNumber"]
                        or pr.get("head", {}).get("sha") != expected or obj.get("commit_id") != expected
                        or type(user_id) is not int or user_id not in policy["reviewerIds"]):
                    raise ValueError("review does not match delivery")
                if "comment" in event and (obj.get("path") not in policy["allowedPaths"]
                        or type(obj.get("line")) is not int or obj["line"] < 1
                        or obj.get("side") != "RIGHT"):
                    raise ValueError("invalid line comment")
            else:
                raise ValueError("delivery feedback required")
    elif source == "linear":
        if (not isinstance(event, dict) or type(event.get("webhookTimestamp")) is not int
                or event.get("organizationId") != policy.get("organization")):
            raise ValueError
        accept_updates = policy.get("acceptIssueUpdates", False)
        accept_status_updates = policy.get("acceptIssueStatusUpdates", False)
        accept_comments = policy.get("acceptIssueComments", False)
        if ("acceptIssueUpdates" in policy and type(accept_updates) is not bool
                or "acceptIssueStatusUpdates" in policy and type(accept_status_updates) is not bool
                or "acceptIssueComments" in policy and type(accept_comments) is not bool):
            raise ValueError("invalid Linear Issue event policy")
        if (accept_updates is True or accept_status_updates is True or accept_comments is True) and (
                policy.get("eventKind") != "issue" or policy.get("acceptNewIssues") is not True
                or "eventObjectId" in policy or "deliveryCommit" in policy):
            raise ValueError("invalid Linear Issue event policy")
        commenter_ids = policy.get("issueCommenterIds")
        uuid_pattern = r"[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}"
        if accept_comments is True:
            if (not isinstance(commenter_ids, list) or not 1 <= len(commenter_ids) <= 500
                    or any(not isinstance(value, str) or not re.fullmatch(uuid_pattern, value)
                           for value in commenter_ids)
                    or len({value.casefold() for value in commenter_ids}) != len(commenter_ids)):
                raise ValueError("invalid Linear issue-comment author allowlist")
        elif "issueCommenterIds" in policy:
            raise ValueError("Linear issue-comment author allowlist requires opt-in")
        is_create = event.get("type") == "Issue" and event.get("action") == "create"
        issue_update = event.get("type") == "Issue" and event.get("action") == "update"
        if issue_update and accept_status_updates and accept_updates:
            # linear 两件合批一次 spawn（加速Rust12 真实面），
            # 顺序同原逐条：status 在前（语义错/unavailable 抛
            # ValueError）、content 在后（故障返回 False）；
            # secret/HMAC 不入批量 stdin（本函数密钥段已完成）。
            status_change, content_change = judge_batch([
                ("linear_issue_status_change", event),
                ("linear_update_changes_content", event)])
        else:
            status_change = linear_issue_status_change(event) if issue_update and accept_status_updates else None
            content_change = linear_update_changes_content(event) if issue_update and accept_updates else False
        is_update = issue_update and (content_change or status_change is not None)
        is_comment = (event.get("type") == "Comment" and event.get("action") == "create"
                      and accept_comments is True)
        if not (is_create or is_update or is_comment):
            if not allow_ignored:
                raise ValueError
            return raw.decode("utf-8")
        current = time.time() if now is None else now
        if check_timestamp and abs(event["webhookTimestamp"] / 1000 - current) > 60:
            raise ValueError("stale Linear webhook")
        obj = event.get("data")
        if not isinstance(obj, dict):
            raise ValueError("invalid Linear event data")
        if is_comment:
            if (not isinstance(obj.get("id"), str) or not re.fullmatch(uuid_pattern, obj["id"])
                    or not isinstance(obj.get("issueId"), str) or not re.fullmatch(uuid_pattern, obj["issueId"])
                    or not isinstance(obj.get("body"), str) or not obj["body"].strip()
                    or "\x00" in obj["body"]):
                raise ValueError("invalid Linear issue comment")
            user_id = obj.get("userId")
            if (not isinstance(user_id, str) or not re.fullmatch(uuid_pattern, user_id)
                    or not linear_comment_author_allowed(policy, event)):
                if allow_ignored:
                    return raw.decode("utf-8")
                raise ValueError("Linear issue-comment author is not allowed")
            if policy.get("eventKind") != "issue" or "eventObjectId" in policy or "deliveryCommit" in policy:
                raise ValueError("invalid Linear issue-comment policy")
        elif is_update:
            updated_from = event.get("updatedFrom")
            if not isinstance(updated_from, dict):
                raise ValueError("invalid Linear issue-update fields")
            if content_change:
                for field in ("title", "description"):
                    if field in updated_from and (updated_from[field] is not None
                            and (not isinstance(updated_from[field], str) or "\x00" in updated_from[field])):
                        raise ValueError("invalid prior Linear issue text")
            if accept_status_updates is True and "stateId" in updated_from and status_change is None:
                if allow_ignored:
                    return raw.decode("utf-8")
                raise ValueError("Linear issue workflow state did not change")
        if is_update or is_create and policy.get("acceptNewIssues") is True:
            if policy.get("eventKind") != "issue" or "eventObjectId" in policy or "deliveryCommit" in policy:
                raise ValueError("invalid Linear issue trigger policy")
            if (not isinstance(obj.get("id"), str)
                    or not re.fullmatch(r"[A-Za-z0-9_-]{1,128}", obj["id"])
                    or not isinstance(obj.get("title"), str) or not obj["title"].strip()
                    or len(obj["title"]) > 256 or "\x00" in obj["title"]
                    or obj.get("description") is not None and not isinstance(obj["description"], str)
                    or isinstance(obj.get("description"), str) and "\x00" in obj["description"]):
                raise ValueError("invalid Linear issue trigger policy or object")
            identifier = obj.get("identifier")
            if (identifier is not None and (not isinstance(identifier, str)
                    or not re.fullmatch(r"[A-Za-z0-9._-]{1,64}", identifier))):
                raise ValueError("invalid Linear issue identifier")
    else:
        raise ValueError
    dynamic_issues = policy.get("acceptNewIssues") is True and source in ("github", "linear")
    dynamic_linear_comment = source == "linear" and is_comment
    if not (dynamic_issues or dynamic_linear_comment or source == "github" and (policy.get("acceptFailedCheckRuns") is True
                                                        or policy.get("acceptDeliveryFeedback") is True)):
        if str(obj["id"]) != policy["eventObjectId"]:
            raise ValueError
    return raw.decode("utf-8")


# ---- 批量判定入口（加速Rust12，工部施工；GLM 周额度 0% 明标
# 降级零调用）----
# judge_batch(calls)：calls=[(kind, *args)]，kind 为非密钥四件
# （linear_update_changes_content(event)/linear_issue_status_
# change(event)/linear_comment_author_allowed(policy,event)/
# github_issue_update_changes(event)），返回等长同序 value
# 列表。一次 spawn 走 console-core batch-check，判定源与单条
# 子命令共用 Rust issue_event::check_case，信封/等长/逐条形状
# 校验共用 backend/batch_check.py（与 channel_tasks/
# goal_contract 同一份，不复制三份）；信封篡改整批 fail-closed
# 不部分采信，逐条按本面模式收敛：bool 两件（content/comment）
# 故障/畸形/假 ok（形状不符）返回 False 继续后条，status/
# github 两件故障/畸形/假 ok 抛 ValueError unavailable，语义
# 异常（ValueError/AttributeError）原类型抛且首错后条不处理
# ——与逐条单判定顺序等价。序差明标：全部 case 先建后 spawn
# （后条 encode 错按序收敛不提前）。verify/HMAC/secret/
# signature 绝不入批量 stdin，policy 只取 acceptIssueComments/
# issueCommenterIds 既有两字段（同单条事实提取），env 仅 PATH。
# 回滚：BATCH_RUST_CHECK=0 逐条单 spawn 交错处理（性能降级
# 明标，判定等价矩阵守，首错后条不 spawn）；
# ISSUE_EVENT_RUST_CHECK=0 纯 Python 逐条原判定非等价降级
# 明标。空批/超 512/未知 kind/参数个数错为编程错误，spawn
# 前抛 ValueError 拒绝（空批不返回 []）。真实面：verify 的
# linear status+content 两件、goal_web linear content/status/
# comment 三件合批；github_issue_queue 的 status→content 为
# 短路依赖（content 仅 status 非空时判）不硬批，其余单件。
_BATCH_ERROR_TYPES = ("ValueError", "AttributeError")


def _load_batch_check():
    """按文件路径加载 backend/batch_check.py 共用信封 helper；
    加载失败返回 None，批量入口 fail-closed、单条不受影响。"""
    import importlib.util
    import sys
    name = "console_batch_check"
    mod = sys.modules.get(name)
    if mod is not None:
        return mod
    try:
        path = Path(__file__).resolve().parents[1] / "batch_check.py"
        spec = importlib.util.spec_from_file_location(name, path)
        mod = importlib.util.module_from_spec(spec)
        sys.modules[name] = mod
        spec.loader.exec_module(mod)
        return mod
    except Exception:
        sys.modules.pop(name, None)
        return None


_batch_check = _load_batch_check()


def _batch_disabled():
    """批量回滚开关动态读 env；=0 时逐条单 spawn 性能降级明标。
    helper 缺失/损坏时直读 env（与 channel_tasks/goal_contract
    同型，加速Rust12刑部条件1返工）：部署缺 batch_check.py 时
    BATCH_RUST_CHECK=0 仍逐条单 spawn 等价回滚，未设回滚则整批
    fail-closed 不变。"""
    if _batch_check is not None:
        return _batch_check.batch_disabled()
    return os.environ.get("BATCH_RUST_CHECK", "").strip() == "0"


def _batch_spec(call):
    """(kind,*args) -> (mode, shape, case_factory, python_fn)；
    编程错误抛 ValueError（spawn 前拒绝）。"""
    if not isinstance(call, (tuple, list)) or not call:
        raise ValueError(f"unknown_batch_kind: {call!r}")
    kind, args = call[0], tuple(call[1:])
    if kind == "linear_update_changes_content" and len(args) == 1:
        return ("false", _shape_bool,
                lambda: {"kind": kind,
                         "event": _content_event_fact(args[0])},
                lambda: _linear_update_changes_content_python(args[0]))
    if kind == "linear_issue_status_change" and len(args) == 1:
        return ("raise", _shape_status,
                lambda: {"kind": kind,
                         "event": _status_event_fact(args[0])},
                lambda: _linear_issue_status_change_python(args[0]))
    if kind == "linear_comment_author_allowed" and len(args) == 2:
        def case():
            policy_fact, event_fact = _comment_facts(args[0], args[1])
            return {"kind": kind, "policy": policy_fact,
                    "event": event_fact}
        return ("false", _shape_bool, case,
                lambda: _linear_comment_author_allowed_python(
                    args[0], args[1]))
    if kind == "github_issue_update_changes" and len(args) == 1:
        return ("raise", _shape_changes,
                lambda: {"kind": kind,
                         "event": _github_event_fact(args[0])},
                lambda: _github_issue_update_changes_python(args[0]))
    raise ValueError(f"unknown_batch_kind: {kind!r}")


def _process_batch_outcome(mode, shape, outcome):
    """逐条结果处理（批量/回滚共用）：outcome 为
    ("result",result)/("unavailable",msg)/("encode",msg)，
    按 false/raise 模式收敛，语义异常原类型抛，假 ok 经
    逐 kind shape 护栏拦。"""
    global LAST_RUST_ERROR
    tag, payload = outcome
    if tag != "result":
        LAST_RUST_ERROR = payload
        return _fail(mode, payload)
    result = payload
    if result["status"] == "malformed":
        LAST_RUST_ERROR = f"malformed_case: {result['error']}"[:200]
        return _fail(mode, LAST_RUST_ERROR)
    if result["status"] == "error":
        LAST_RUST_ERROR = None
        exc_type = {"ValueError": ValueError,
                    "AttributeError": AttributeError}[result["errorType"]]
        raise exc_type(result["error"])
    value = result["value"]
    if not shape(value):
        LAST_RUST_ERROR = f"malformed_result: value {value!r}"[:200]
        return _fail(mode, LAST_RUST_ERROR)
    LAST_RUST_ERROR = None
    return value


def judge_batch(calls):
    """批量判定入口，口径见上方批量段注释。"""
    global LAST_RUST_ERROR
    calls = list(calls)
    if not calls or len(calls) > 512:
        LAST_RUST_ERROR = f"batch_size_out_of_range: {len(calls)}"
        raise ValueError(
            f"issue event check unavailable: {LAST_RUST_ERROR}")
    specs = [_batch_spec(call) for call in calls]
    if _rust_disabled():
        return [python_fn()
                for _mode, _shape, _factory, python_fn in specs]
    outcomes = [None] * len(specs)
    entries = []
    entry_index = []
    for i, (_mode, _shape, factory, _python_fn) in enumerate(specs):
        try:
            entries.append(("issue-event", factory()))
            entry_index.append(i)
        except (RecursionError, ValueError) as exc:
            outcomes[i] = ("encode",
                           f"encode_error: {type(exc).__name__}: {exc}")
    values = [None] * len(specs)
    case_by_index = {i: case for i, (_check, case)
                     in zip(entry_index, entries)}
    if _batch_disabled():
        for i, (mode, shape, _factory, _python_fn) in enumerate(specs):
            if outcomes[i] is not None:
                values[i] = _process_batch_outcome(
                    mode, shape, outcomes[i])
                continue
            try:
                result = _run_issue_event_rust(
                    case_by_index[i], malformed_as_result=True)
                outcome = ("result", result)
            except _RustUnavailable as exc:
                outcome = ("unavailable", str(exc))
            values[i] = _process_batch_outcome(mode, shape, outcome)
        return values
    if entries:
        if _batch_check is None:
            for i in entry_index:
                outcomes[i] = ("unavailable", "batch_helper_missing")
        else:
            try:
                results = _batch_check.run_batch(
                    _console_core_bin(), entries, {"issue-event"},
                    _BATCH_ERROR_TYPES, _RUST_TIMEOUT_SEC)
                for i, result in zip(entry_index, results):
                    outcomes[i] = ("result", result)
            except _batch_check.BatchUnavailable as exc:
                for i in entry_index:
                    outcomes[i] = ("unavailable", str(exc))
    for i, (mode, shape, _factory, _python_fn) in enumerate(specs):
        values[i] = _process_batch_outcome(mode, shape, outcomes[i])
    return values
