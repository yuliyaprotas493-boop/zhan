"""Local seat workspaces and short-lived evidence for roster changes.

判定单源 Rust（加速Rust22，工部施工待刑部独立审）：
prefer_healthy failed 谓词+稳定排序与 protect 末路保护判定
唯一来源 console-core bot-continuity-check --stdin
（backend/core-rust/src/bot_continuity.rs）。本模块只提取
事实并保 oracle 访问/短路顺序（source 空不读 health、
completed 非 False 不取 at、at 类型不符不减、protect 违规
后不取后续字段/行、old 字段空不取 new）：seat/binding/
source/health/department 原文、路径、密钥不入 stdin（只送
布尔与保类型数值编码），env 仅 PATH。原判定留
prefer_healthy_python/protect_python 作 oracle/回滚
（BOT_CONTINUITY_RUST_CHECK=0 纯 Python 降级非等价明标，
只许限时应急）；二进制缺失/超时/畸形/假 verdict 全事实
expected 严格比对拒绝时 fail-closed（两函数抛 ValueError
rust-unavailable 拒绝排序/配置变更，记 LAST_RUST_ERROR），
不造绿。workspace/evidence 路径哈希、health 文件 IO、
coverage/councils/deliberate/checkout/duty_status、
observe/record_duty 落盘留 Python 明标未迁。
"""
from functools import lru_cache
import hashlib
import logging
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import time

HERE = Path(__file__).resolve().parent
if str(HERE.parent / "collector") not in sys.path:
    sys.path.insert(0, str(HERE.parent / "collector"))
import core_decisions


@lru_cache(maxsize=8)
def warn_evidence_once(operation):
    """Only fixed operation names. Never include receipt contents or paths."""
    logging.getLogger(__name__).warning("Seat evidence unavailable during %s", operation)


def workspace(root, seat):
    import organization
    if seat not in organization.SEATS:
        raise ValueError("unknown seat")
    base = Path(root).resolve()
    for name in ("bot-workspaces", seat):
        base = base / name
        base.mkdir(mode=0o700, exist_ok=True)
        if base.is_symlink() or not base.is_dir() or base.stat().st_uid != os.getuid():
            raise ValueError("unsafe seat workspace")
        if base.stat().st_mode & 0o077:
            raise ValueError("workspace must be private")
    return base


def evidence(root, seat, binding, source):
    key = hashlib.sha256(json.dumps([binding, source], sort_keys=True).encode()).hexdigest()
    return Path(root) / "bot-health" / seat / (key + ".json")


def prefer_healthy_python(root, seat, bindings, index, now):
    """Keep host order except for recent failures on this exact seat and route."""
    checked = now()
    def failed(binding):
        source = index.get(binding["sourceId"])
        if not source:
            return False
        try:
            health = json.loads(evidence(root, seat, binding, source).read_text())
            return (health["completed"] is False and type(health["at"]) in (int, float)
                    and 0 <= checked - health["at"] < 300)
        except (OSError, ValueError, KeyError, TypeError):
            return False
    return sorted(bindings, key=failed)


# ---- Rust 单判定薄壳（prefer_healthy / protect）----
LAST_RUST_ERROR = None
_RUST_TIMEOUT_SEC = 5


class _RustUnavailable(Exception):
    pass


def _rust_disabled():
    """回滚开关动态读 env（免重启）；=0 时纯 Python 降级非等价明标。"""
    return os.environ.get("BOT_CONTINUITY_RUST_CHECK", "").strip() == "0"


def _console_core_bin():
    env = os.environ.get("CONSOLE_CORE_BIN", "").strip()
    if env:
        return Path(env).expanduser()
    return HERE.parent / "core-rust" / "target" / "release" / "console-core"


def _canon(obj):
    return json.dumps(obj, ensure_ascii=False, separators=(",", ":"))


def _int_repr(v):
    try:
        return str(v)
    except ValueError:
        n = int(v)  # Decimal conversion exceeded Python's digit limit. Encode in chunks.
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


def _enc(v):
    """保类型数值编码：int 串/float repr/bool/other 类型名。"""
    if isinstance(v, bool):
        return {"t": "bool", "v": v}
    if isinstance(v, int):
        return {"t": "int", "v": _int_repr(v)}
    if isinstance(v, float):
        return {"t": "float", "v": repr(v)}
    return {"t": "other", "v": type(v).__name__}


def _dec(enc):
    t = enc["t"]
    if t == "int":
        return int(enc["v"])
    if t == "float":
        return float(enc["v"])
    if t == "bool":
        return enc["v"]
    return None


def _expected_for(case):
    """全事实 expected（护栏只拒不放行）；与 Rust 同语义独立复算。"""
    if case["kind"] == "prefer_healthy":
        checked = _dec(case["checked"])
        failed = []
        for row in case["bindings"]:
            f = bool(row["sourceTruthy"] and row["healthOk"]
                     and row["completedIsFalse"]
                     and row["atKindIsInt"] is not None
                     and checked is not None
                     and 0 <= checked - _dec(row["at"]) < 300)
            failed.append(f)
        order = sorted(range(len(failed)), key=lambda i: (failed[i], i))
        return _canon({"failed": failed, "order": order})
    violation = None
    for i, row in enumerate(case["rows"]):
        if row["configuredOld"] and row["configuredNew"] is False:
            violation = {"row": i, "field": "configured"}
            break
        if row["recentOld"] and row["recentNew"] is False:
            violation = {"row": i, "field": "recent"}
            break
    return _canon({"violation": violation,
                   "lengthMismatch": violation is None
                   and case["beforeLen"] != case["afterLen"]})


def _judge(case):
    """Rust 判定一例；故障/假 verdict 抛 _RustUnavailable。"""
    global LAST_RUST_ERROR
    try:
        expected = _expected_for(case)
    except Exception:  # noqa: BLE001 - expected 算不出恒拒收敛 fail-closed
        expected = None
    result = core_decisions.judge(_console_core_bin(), "bot-continuity",
                                  case, (), _RUST_TIMEOUT_SEC, _RustUnavailable)
    if result.get("status") != "ok" or not isinstance(result.get("value"), str):
        raise _RustUnavailable("malformed_result: expected a string verdict")
    verdict = result["value"]
    if expected is None or verdict != expected:
        raise _RustUnavailable("malformed_result: verdict contradicts facts")
    LAST_RUST_ERROR = None
    return json.loads(verdict)


def _judge_or_raise(case):
    """Rust 不可用 fail-closed 抛 ValueError，不回落造绿。"""
    global LAST_RUST_ERROR
    try:
        return _judge(case)
    except _RustUnavailable as exc:
        LAST_RUST_ERROR = str(exc)
        raise ValueError(f"bot_continuity_rust_unavailable: {exc}") from None


def _prefer_case(root, seat, bindings, index, checked):
    """只提取事实，保 oracle 访问/短路顺序；原文不入 case。"""
    rows = []
    for binding in bindings:
        source = index.get(binding["sourceId"])
        row = {"sourceTruthy": bool(source), "healthOk": None,
               "completedIsFalse": None, "atKindIsInt": None, "at": None}
        if source:
            try:
                health = json.loads(
                    evidence(root, seat, binding, source).read_text())
                completed = health["completed"]
            except (OSError, ValueError, KeyError, TypeError):
                row["healthOk"] = False
                rows.append(row)
                continue
            row["healthOk"] = True
            row["completedIsFalse"] = completed is False
            if row["completedIsFalse"]:
                try:
                    at = health["at"]
                except (KeyError, TypeError):
                    at = None
                else:
                    if type(at) is int:
                        row["atKindIsInt"] = True
                        row["at"] = _enc(at)
                    elif type(at) is float:
                        row["atKindIsInt"] = False
                        row["at"] = _enc(at)
        rows.append(row)
    return {"kind": "prefer_healthy", "checked": _enc(checked),
            "bindings": rows}


def prefer_healthy(root, seat, bindings, index, now):
    """Keep host order except for recent failures on this exact seat and route.

    判定唯一来源 Rust bot-continuity-check；Rust 不可用
    fail-closed 抛 ValueError（不冒充原序），记 LAST_RUST_ERROR。
    """
    if _rust_disabled():
        return prefer_healthy_python(root, seat, bindings, index, now)
    checked = now()
    bindings = list(bindings)
    verdict = _judge_or_raise(_prefer_case(root, seat, bindings, index, checked))
    return [bindings[i] for i in verdict["order"]]


def _protect_case(before, after):
    """只提取事实，保 oracle 访问/短路顺序；department 原文不入 case。"""
    rows = []
    department = None
    for old, new in zip(before, after):
        row = {"configuredOld": bool(old["configured"]),
               "configuredNew": None, "recentOld": None, "recentNew": None}
        if row["configuredOld"]:
            row["configuredNew"] = bool(new["configured"])
            if not row["configuredNew"]:
                department = old["department"]
                rows.append(row)
                break
        row["recentOld"] = bool(old["recent"])
        if row["recentOld"]:
            row["recentNew"] = bool(new["recent"])
            if not row["recentNew"]:
                department = old["department"]
                rows.append(row)
                break
        rows.append(row)
    case = {"kind": "protect", "beforeLen": len(before),
            "afterLen": len(after), "rows": rows}
    return case, department


def protect(before, after):
    """末路保护判定唯一来源 Rust bot-continuity-check；Rust
    不可用 fail-closed 抛 ValueError 拒绝配置变更。"""
    if _rust_disabled():
        return protect_python(before, after)
    before = list(before)
    after = list(after)
    case, department = _protect_case(before, after)
    verdict = _judge_or_raise(case)
    violation = verdict["violation"]
    if violation:
        raise ValueError("last_department_route:" + department
                         + ":" + violation["field"])
    if verdict["lengthMismatch"]:
        raise ValueError(
            "zip() argument 2 is shorter than argument 1"
            if len(after) < len(before)
            else "zip() argument 2 is longer than argument 1")


def observe(runtime, root, seat, binding, source, ok, *, action=None, invocation=None):
    path = evidence(root, seat, binding, source)
    runtime.atomic_json(path, {"at": time.time(), "completed": ok, "invocation": invocation})
    if seat != "menxia.1":
        record_duty(runtime, root, seat, binding, source, action, invocation, ok)


def record_duty(runtime, root, seat, binding, source, action, invocation, ok, decision=None):
    if action and invocation and runtime.identifier(invocation):
        suffix = hashlib.sha256(json.dumps([action,binding,source],sort_keys=True).encode()).hexdigest()
        runtime.atomic_json(Path(root) / "bot-duty" / seat / (suffix + ".json"),
                            {"at":time.time(),"completed":ok,"action":action,"invocation":invocation,"decision":decision})


def coverage(root, runtime, registry, index, now=time.time):
    rows = []
    for key, label, _, _ in runtime.org.GROUPS:
        configured, recent = [], []
        for seat, row in registry["seats"].items():
            if seat.split(".")[0] != key:
                continue
            routes = runtime.goal_bindings(row["bindings"], index, True)
            mapped = any(index[b["sourceId"]].get("quotaProvider") for b in routes)
            for b in routes:
                source = index[b["sourceId"]]
                if mapped and not source.get("quotaProvider") and source["funding"] != "free":
                    continue
                if "text" not in source["models"].get(b["model"], {}).get("capabilities", []):
                    continue
                if seat not in configured:
                    configured.append(seat)
                try:
                    proof = json.loads(evidence(root, seat, b, source).read_text())
                    if proof["completed"] is not True or not 0 <= now() - proof["at"] <= 900:
                        continue
                    invocation = proof.get("invocation")
                    if runtime.identifier(invocation) and invocation.startswith("probe-"):
                        probe = json.loads((Path(root)/"resource-receipts"/(invocation+".json")).read_text())
                        if (probe["state"] != "completed" or probe["seat"] != seat
                                or probe["invocation"] != invocation or str(probe["output"]).strip() != "READY"):
                            continue
                    pool = Path(root) / "resource-pools" / (source["quotaPool"] + ".json")
                    if pool.exists() and json.loads(pool.read_text())["until"] > now():
                        continue
                    if runtime.goal_quota_wait(root, index, [b], True):
                        continue
                except (OSError, ValueError, TypeError, KeyError) as exc:
                    if not isinstance(exc, FileNotFoundError):
                        warn_evidence_once("coverage check")
                    continue
                recent.append(seat)
                break
        rows.append(dict(department=label, configured=configured, recent=recent,
                         state="recent_success" if recent else "unverified" if configured else "unbound"))
    return rows


def protect_python(before, after):
    for old, new in zip(before, after, strict=True):
        for field in ("configured", "recent"):
            if old[field] and not new[field]:
                raise ValueError("last_department_route:" + old["department"] + ":" + field)


def councils(root, runtime, registry, index, allowed, subscription):
    """Freeze eligible independent pairs when Muse first receives a request."""
    pairs = {}
    for row in coverage(root, runtime, registry, index):
        pools = {}
        for seat in row["recent"]:
            if seat not in allowed:
                continue
            routes = runtime.goal_bindings(registry["seats"][seat]["bindings"], index, subscription)
            if not routes:
                continue
            # Only count recent success on the primary authorized route.
            single = {"seats": {seat: {"bindings": routes[:1]}}}
            if any(r["recent"] for r in coverage(root, runtime, single, index)):
                pools[seat] = {index[b["sourceId"]]["quotaPool"] for b in routes}
        for lead in sorted(pools):
            for peer in sorted(pools):
                if pools[lead].isdisjoint(pools[peer]):
                    pairs[lead] = peer
                    break
    return pairs


def deliberate(steps, record, *, position=None):
    # Keep downstream references to the lead's original key and reserve a retry.
    pairs = record.get("councils", {})
    if not pairs or "replanContext" in record:
        return steps
    limit = min(100, record["envelope"]["maxDispatches"] - 1)
    keys = {s["key"] for s in steps}
    result = []
    spare = limit - len(steps)
    for i, step in enumerate(steps):
        peer = pairs.get(step["seat"])
        names = [f"opinion_{i}_a", f"opinion_{i}_b"]
        if ((position is None or position == i) and spare >= 2 and step["effort"] == "max" and peer
                and step["action"] in record["eligible"].get(peer, [])
                and not keys.intersection(names)):
            for name, seat, focus in zip(names, [step["seat"], peer],
                                         ["提出首选方案并给出依据", "独立提出备选方案并检查失败风险"]):
                result.append({**step, "key": name, "seat": seat,
                               "instruction": focus + "。原任务如下\n" + step["instruction"]})
            step = {**step, "dependsOn": step["dependsOn"] + names,
                    "instruction": "比较两份意见，说明分歧与取舍，完成原任务。\n" + step["instruction"]}
            spare -= 2
        result.append(step)
    return result


def checkout(root, runtime, seat, repo, base):
    """Create a private local clone pinned to a commit; never reset a reused tree."""
    import engineering_artifact as artifact
    import subprocess
    import tempfile
    if seat not in runtime.org.SEATS or not artifact.COMMIT.fullmatch(base):
        raise ValueError("known seat and full commit required")
    source = Path(repo).resolve(strict=True)
    if Path(root).resolve().is_relative_to(source):
        raise ValueError("workspace data must be outside source repository")
    parent = workspace(root, seat)
    task = hashlib.sha256(os.fsencode(source) + b"\0" + base.encode()).hexdigest()
    target = parent / task
    env = dict(PATH=os.environ["PATH"], HOME=str(parent), GIT_CONFIG_NOSYSTEM="1",
               GIT_CONFIG_GLOBAL=os.devnull, GIT_TERMINAL_PROMPT="0", GIT_ALLOW_PROTOCOL="file",
               GIT_NO_LAZY_FETCH="1")

    def git(cwd, *args):
        return subprocess.run(["git", "--no-replace-objects", "-c", "core.hooksPath=/dev/null",
                               *args], cwd=cwd, env=env, timeout=120, capture_output=True,
                              check=True, text=True).stdout.strip()

    with runtime.lock(parent / (task + ".lock")):
        if target.is_symlink() or target.exists():
            raise ValueError("workspace exists; preserve existing changes")
        if git(source, "cat-file", "-t", base) != "commit":
            raise ValueError("invalid base")
        with tempfile.TemporaryDirectory(dir=parent) as tmp:
            tree = Path(tmp) / "checkout"
            git(tmp, "clone", "--no-local", "--no-checkout", "--template=", "--", str(source), str(tree))
            git(tree, "checkout", "--detach", base)
            git(tree, "remote", "remove", "origin")
            if git(tree, "rev-parse", "HEAD") != base:
                raise ValueError("base changed")
            tree.rename(target)
    return target


def duty_status(root, runtime, registry, index, now=time.time):
    """Role-specific evidence; configured routes and recent work are distinct."""
    result = []
    for seat, required in (("prince.1",("communicate","triage")),
                           ("shangshu.1",("dispatch","patrol")),
                           ("menxia.1",("review","reject"))):
        routes = registry["seats"][seat]["bindings"]
        duties = []
        for action in required:
            latest = None
            for binding in routes:
                source = index.get(binding["sourceId"])
                if not source:
                    continue
                suffix = hashlib.sha256(json.dumps([action,binding,source],sort_keys=True).encode()).hexdigest()
                try:
                    item = json.loads((Path(root)/"bot-duty"/seat/(suffix+".json")).read_text())
                    if item["action"] != action or item["completed"] is not True or not runtime.identifier(item["invocation"]):
                        continue
                    if item["invocation"].startswith("probe-"):
                        continue
                    receipt = json.loads((Path(root)/"resource-receipts"/(item["invocation"]+".json")).read_text())
                    if seat == "menxia.1":
                        decision = item.get("decision")
                        if (decision not in ("approve", "conditional", "reject")
                                or (action == "reject" and decision != "reject")
                                or json.loads(receipt["output"])["decision"] != decision):
                            continue
                    attempts = receipt["attempts"]
                    actual = attempts[-1]
                    if (receipt.get("purpose") == "route_probe" or receipt.get("invocation") != item["invocation"]
                            or receipt["state"] != "completed" or receipt["seat"] != seat or receipt.get("action") != ("review" if seat == "menxia.1" else action)
                            or receipt.get("temporary") or receipt.get("departmentWorker")
                            or actual["state"] != "response_received" or actual.get("stopReason") != "end_turn"
                            or any(actual[k] != binding[k] for k in ("sourceId", "platform", "model"))):
                        continue
                    age = now()-item["at"]
                    if not 0 <= age <= 900:
                        continue
                    candidate = {"action":action,"state":"recent_receipt","platform":actual["platform"],
                                 "model":actual["model"],"at":item["at"]}
                    if latest is None or candidate["at"] > latest["at"]:
                        latest = candidate
                except (OSError, ValueError, TypeError, KeyError, IndexError, AttributeError, RecursionError) as exc:
                    if not isinstance(exc, FileNotFoundError):
                        warn_evidence_once("duty check")
            duties.append(latest or {"action":action,"state":"unverified"})
        result.append({"seat":seat,"configured":bool(routes),"duties":duties})
    return result


# ---- Stable member identity bridge (opt-in; never infer identity from a seat) ----
def member_store(root):
    """Open the private member registry alongside Orca's existing task data."""
    from members import MemberStore
    return MemberStore(Path(root) / "member-registry.sqlite3")


def record_member_duty(root, assignment_id, project_id, goal_id, unit_id, invocation,
                       *, lease, action_label=None):
    """Link an existing Orca receipt to an explicitly issued member assignment.

    Seat names, binding names, model names and runtime/session IDs are not member
    identities. The caller must supply the assignment issued to the stable member.
    Only the receipt reference and digest enter the member responsibility index.
    """
    if (not isinstance(invocation, str)
            or not re.fullmatch(r"[A-Za-z0-9_.:-]{1,160}", invocation)
            or invocation.startswith("probe-")):
        raise ValueError("a real non-probe invocation is required")
    base = Path(root).resolve(strict=True)
    receipt_dir = base / "resource-receipts"
    if receipt_dir.is_symlink() or not receipt_dir.is_dir():
        raise ValueError("authoritative receipt directory is unavailable")
    trusted_dir = receipt_dir.resolve(strict=True)
    receipt_path = receipt_dir / (invocation + ".json")
    if receipt_path.is_symlink() or not receipt_path.is_file():
        raise ValueError("authoritative execution receipt is unavailable")
    if receipt_path.resolve(strict=True).parent != trusted_dir:
        raise ValueError("execution receipt escapes its trusted directory")
    raw = receipt_path.read_bytes()
    try:
        receipt = json.loads(raw)
    except (ValueError, UnicodeDecodeError):
        raise ValueError("execution receipt is invalid") from None
    if not isinstance(receipt, dict) or receipt.get("invocationId") != invocation:
        raise ValueError("execution receipt identity does not match")
    status = receipt.get("state", receipt.get("status"))
    if status not in ("completed", "succeeded", "failed", "unknown", "cancelled"):
        raise ValueError("execution receipt has no recognized outcome")
    store = member_store(root)
    assignment = store.get_assignment(assignment_id)
    if (assignment["project_id"] != project_id or assignment["goal_ref"] not in (None, goal_id)
            or assignment["unit_ref"] not in (None, unit_id)):
        raise ValueError("member assignment does not cover this project and goal")
    if (not isinstance(lease, dict) or lease.get("assignment_id") != assignment_id
            or lease.get("project_id") != project_id or lease.get("goal_ref") != goal_id
            or lease.get("unit_ref") != unit_id or lease.get("member_id") != assignment["member_id"]):
        raise ValueError("explicit lease proof does not match the member assignment")
    if (receipt.get("runtimeId") is not None and receipt["runtimeId"] != lease.get("runtime_id")
            or receipt.get("modelId") is not None and receipt["modelId"] != lease.get("model_id")):
        raise ValueError("execution receipt runtime or model does not match its lease")
    evidence = [{"kind": "task_receipt", "ref": f"orca://resource-receipts/{invocation}",
                 "sha256": hashlib.sha256(raw).hexdigest()}]
    source_ref = f"orca://resource-receipts/{invocation}"
    return store.record_execution_receipt(
        assignment_id, lease, source_system="orca", source_ref=source_ref,
        receipt_bytes=raw, evidence=evidence, outcome=status, action_label=action_label)


def member_facts(root, member_id, project_id, goal_id=None):
    """Read the scoped, task-reference-only member projection for an authorized view."""
    return member_store(root).project_facts(member_id, project_id, goal_ref=goal_id)
