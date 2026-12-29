"""Read-only, project-scoped attribution for the public organization roster."""
from contextlib import closing
from datetime import datetime, timezone
import re

from batch2_protocol import Refusal, digest
from members.constitution import FUNCTIONS
from .batch2_local import STEP
from .local_project import read_only_records
from .org_bridge import restore_lease
from .project_intent import COSTS, DUPLICATES, HANDOVER, OBJECTIVE
from .project_verification import evidence_current
from .roster import LEAD, OPERATORS, SEATS, bot_id, development_team, public_ids, public_profiles
from .views import STATUS_LABEL


def _total(values):
    return sum(values) if values and None not in values else None


def _steps(host, rec, lease, fact):
    # A settled denial uses no steps. For executed work check B's actual
    # settlement against the same ticket as C's non-late runtime receipt.
    receiver = rec.get("receiver", {})
    status = receiver.get("status")
    if rec.get("settled") is not True or not status:
        return None
    executed = status in ("succeeded", "failed") and "refusalReceipt" not in receiver
    if executed and (not fact or receiver.get("invocationId") != fact["runtime_id"]
                     or receiver.get("runtimeStatus", status) != fact["outcome"]):
        return None
    try:
        if host.accounted(lease, receiver):
            return STEP[0]["amount"] if executed else 0
    except (Refusal, OSError, ValueError, KeyError, TypeError):
        return None  # An unavailable lookup is not evidence of zero cost.
    return None


def _facts(host, db, gid):
    return {f["runtime_id"]: f for f in db.task_facts(host.scope["project_id"], gid)
             if f["event_type"] == "receipt" and f["source_system"] == "stage-e" and not f["late"]
             and f["source_ref"] == f'stage-e://{gid}/runtime/receipts/{f["runtime_id"]}'}


def participant_snapshot(host, meta, *, include_lead=False):
    """Share goal-scoped facts and public names with the file-order projection."""
    from collections import Counter
    db = host.ports["C"].target.registry(host.scope["org_id"])
    facts = _facts(host, db, meta["goalId"])
    counts = Counter()
    for rec in meta["delegation"]["history"]:
        fact = facts.get(rec["invocation_id"])
        if (fact and fact["member_id"] in OPERATORS and fact["member_id"] == rec["member_id"]
                and fact["unit_ref"] == rec["unit_id"]):
            counts[fact["member_id"]] += 1
    ids = set(counts)
    if include_lead:
        ids.add(LEAD)  # A planned responsibility alone never adds a participant.
    people = {}
    if ids:
        with closing(db._connect()) as conn:
            people = public_profiles(conn, tuple(ids))
    rows = [dict(id=mid, name=people[mid]["name"], receipts=counts[mid]) for mid in OPERATORS if mid in counts]
    return rows, facts, people


def participants(host, meta):
    """Show only actual, non-late work on this goal by the public local team."""
    return participant_snapshot(host, meta)[0]


def _purpose(plan, units):
    # Use public order labels only. The original request and filenames may be private.
    if plan.get("source") and plan.get("owner_goal") and "jobs" in plan:
        if "index" in units and len(units) > 1:
            return "软件修改", "写入并汇总候选文件", "在隔离副本中应用获准的修改，列出候选文件及摘要"
        if units == {"index"}:
            return "软件修改", "汇总候选文件", "列出已写入的候选文件及对应摘要，供独立复核"
        return "软件修改", "写入候选文件", "将获准的文字修改写到隔离副本，保留原件"
    report = plan.get("report")
    if "report" not in plan and "inventory" in plan:
        title, check, summary = OBJECTIVE, "逐份计算文件摘要以生成校验清单", "汇总已核验的文件摘要，生成校验清单"
    elif report == "duplicates":
        title, check, summary = DUPLICATES, "核对文件摘要以查找相同内容", "汇总内容相同的文件组"
    elif report == "handover":
        title, check, summary = HANDOVER, "为交接核验文件摘要，用于查重和生成校验清单", "汇总交接所需的查重结果和校验清单"
    elif report == "costs":
        title, check, summary = COSTS, "核验成本比较所需的预算或报价文件", "按月比较方案总成本，列出并列最低价和超支情况"
    else:
        title, check, summary = "项目任务（类型待核对）", "按授权核验项目文件", "按授权汇总项目结果"
    if "index" not in units:
        return title, "核验文件", check
    if len(units) == 1:
        return title, "汇总结果", summary
    return title, "核验文件并汇总结果", check + "。" + summary


def _task(host, db, mid, public, meta, plan, records, evidence):
    gid = meta["goalId"]
    facts = _facts(host, db, gid)
    peers = {f["member_id"] for f in facts.values()} & (public.keys() - {mid})
    charges, times = [], []
    errors = 0
    seen = set()
    for rec in records:
        iid = rec["invocation_id"]
        lease = restore_lease(rec)
        appointment = lease.appointment
        key = host.key(appointment.ticket)
        binding = host.resolve(appointment.appointment_id)
        if (iid in seen or rec["goal_id"] != gid or appointment.member_id != mid
                or appointment.appointment_id != rec["appointment_id"]
                or any(binding[k] != v or rec.get(k, v) != v for k, v in key.items())):
            raise Refusal("INCONSISTENT_ATTRIBUTION")
        seen.add(iid)
        fact = facts.get(iid)
        # Before the first receipt the task appointment, not a lease or
        # a standing seat, identifies the member. It is no proof of a start.
        owner = fact or db.get_assignment(binding["assignment_id"])
        if (owner["member_id"] != mid or owner["unit_ref"] != rec["unit_id"]
                or owner["assignment_id"] != binding["assignment_id"]
                or owner["goal_ref"] != gid or owner["project_id"] != host.scope["project_id"]):
            raise Refusal("INCONSISTENT_ATTRIBUTION")
        if fact:
            times.append(fact["recorded_at"])
            evidence.update(digest(item) for item in fact["evidence"])
            receiver = rec.get("receiver", {})
            errors += fact["outcome"] == "failed" or (receiver.get("invocationId") == iid
                                                      and receiver.get("status") == "failed")
        charges.append(_steps(host, rec, lease, fact))

    steps = _total(charges)
    status = meta["status"]
    state = STATUS_LABEL.get(status, "目标状态未知")
    if status == "completed":
        state = "目标记录显示独审通过" if steps is not None and evidence_current(host, meta) else "完成状态待核对"
    elif status == "running":
        state = "目标推进中"
    title, role, reason = _purpose(plan, {r["unit_id"] for r in records})
    return dict(goalId=gid, title=title, role=role, reason=reason,
                state=state, collaborators=[public[m]["name"] for m in sorted(peers)],
                receipts=len(times), errors=errors, steps=steps,
                lastReceiptAt=datetime.fromtimestamp(max(times), timezone.utc).isoformat() if times else None)


def _calls(manager, mandate):
    # The development host verifies order, assignment, receipt and settlement.
    from .development_view import calls
    return calls(manager, mandate)


_ROLES = {key: name for key, name, _ in FUNCTIONS}
_ACTION = {"decision": "按需求筛选相关材料", "architecture": "定位需要核对的源码片段",
           "engineering": "拟定或修订候选修改"}


def _proposal_task(gid, role, rows, facts, collaborators, evidence, stopped):
    times = []
    pending = tokens = elapsed = errors = 0
    model = None
    for row in rows:
        if not row["settled"]:
            pending += 1
            continue
        fact = facts.get(row["fact"])
        if (not fact or fact["member_id"] != row["member"] or fact["unit_ref"] != row["unit"]
                or fact["outcome"] != row["status"] or row["status"] not in ("succeeded", "failed")
                or type(row["tokens"]) is not int or row["tokens"] <= 0
                or type(row["durationMs"]) is not int or row["durationMs"] < 0):
            raise Refusal("INCONSISTENT_ATTRIBUTION")
        from .offline_assets import MODEL_NAMES
        if fact["model_id"] not in MODEL_NAMES.values() or model not in (None, fact["model_id"]):
            raise Refusal("INCONSISTENT_ATTRIBUTION")
        model = fact["model_id"]
        times.append(fact["recorded_at"])
        evidence.update(digest(item) for item in fact["evidence"])
        tokens += row["tokens"]
        elapsed += row["durationMs"]
        errors += row["status"] == "failed"
    state = "调用结算待核对" if pending else "本机调用已核账"
    if stopped:
        state += "，提案流程已停止"
    return dict(goalId=gid, title="软件修改", role=_ROLES[role], reason=_ACTION[role], state=state,
                collaborators=collaborators, receipts=len(times), errors=errors, steps=None if pending else len(times),
                lastReceiptAt=datetime.fromtimestamp(max(times), timezone.utc).isoformat() if times else None,
                proposal=dict(model=model, tokens=tokens if times else None,
                              durationMs=elapsed if times else None, unsettled=pending))


def _proposals(host, db, mid, public, evidence):
    manager = host.changes
    for path in sorted(host.workbench.root.glob("g-*/mandate.json")):
        gid = path.parent.name
        if not re.fullmatch(r"g-[a-f0-9]{10}", gid) or path.is_symlink() or path.parent.is_symlink():
            continue
        mandate = manager.mandate(gid)
        seats = mandate["team"]
        if not any(seats[role]["holder"] == mid for role in _ACTION):
            continue
        groups, seen = {}, set()
        for row in _calls(manager, mandate):
            role, unit = row.get("role"), row.get("unit")
            if (type(role) is not str or role not in _ACTION or seats[role]["holder"] != row.get("member")
                    or type(unit) is not str or unit in seen or not re.fullmatch(r"proposal-[12]-[1-4]", unit)
                    or type(row["settled"]) is not bool):
                raise Refusal("INCONSISTENT_ATTRIBUTION")
            seen.add(unit)
            if row["member"] == mid:
                groups.setdefault(role, []).append(row)
        if not groups:
            continue  # A standing role alone proves no work on this goal.
        facts = _facts(host, db, gid).values()
        by_id = {f["fact_id"]: f for f in facts}
        peers = {f["member_id"] for f in facts} & (public.keys() - {mid})
        names = [public[m]["name"] for m in sorted(peers)]
        stopped = (path.parent / "development-stop.json").is_file()
        terminal = stopped
        if (path.parent / "meta.json").exists():
            meta = host.workbench.meta(gid)
            if meta["goalId"] != gid or meta["delegation"]["coreScope"] != host.scope:
                raise Refusal("INCONSISTENT_ATTRIBUTION")
            terminal = meta["status"] in ("completed", "blocked", "rejected")
        for role, rows in groups.items():
            yield terminal, _proposal_task(gid, role, rows, by_id, names, evidence, stopped)


def _experience_reviews(host, mid, goals):
    """Only the currently authorized, fully closed control comparison for each goal."""
    from . import reuse_grant
    manager = host.changes
    verified = []
    for gid in goals:
        try:
            host._check_goal(gid)
            head = reuse_grant._head(manager, gid)
            if not head or not head[3]:
                continue  # Do not reopen source materials for a stopped grant.
            # Rebuild from the accepted delivery and original materials. A review
            # fact, a standing appointment or a signature file alone is insufficient.
            request, revision, identifier, enabled = reuse_grant._bound(manager, gid)
            if (enabled and request["seat"]["holder"] == mid and
                    reuse_grant._decision(manager, request, revision, identifier, apply=False) == "enabled"):
                verified.append((gid, revision, identifier))
        except reuse_grant._ERRORS:
            continue
    if not verified:
        return []
    # A stop during another goal's verification also withdraws the earlier link.
    for gid, _, _ in verified:
        host._check_goal(gid)
    active = set(reuse_grant.active(manager))
    # The current protocol permits exactly one confirmed comparison per goal.
    return [dict(goalId=gid, count=1) for gid, rev, ref in verified if (gid, rev, ref) in active]


@read_only_records()
def member_activity(host, mid):
    if not hasattr(host, "roster_ref"):
        raise Refusal("NO_ROSTER")
    host.plan(host.roster_ref)
    port = host.ports["C"].target
    if not port.registry_path(host.scope["org_id"]).is_file():
        raise Refusal("MISSING_REGISTRY")
    db = port.registry(host.scope["org_id"])
    # A release followed by reappointment can have identical public labels.
    # Check the tenure identities at both ends of the read, never serialize them.
    team = development_team(host, db, include_terms=True)
    commissioned = team is not None and getattr(host.changes, "commissioned", False)
    handoff_goals = {}
    with closing(db._connect()) as conn, conn:
        conn.execute("BEGIN")
        ids = public_ids(db, conn=conn)
        if not isinstance(mid, str) or mid not in ids:
            raise Refusal("NOT_PUBLIC")
        public = public_profiles(conn, tuple(ids))
        if commissioned and host.rehearsal is False:
            from . import member_handoff
            handoff_goals = member_handoff.custody(conn, team, mid, host.scope["project_id"])
        review_goals = set()
        if team and team["core.review"]["holder"] == mid:
            review_goals = {r[0] for r in conn.execute("""
                SELECT DISTINCT goal_ref FROM responsibility_facts
                WHERE member_id=? AND project_id=? AND event_type='review'
                AND source_system='independent-review' AND outcome='accepted' AND late=0""",
                (mid, host.scope["project_id"]))}
    current, history, evidence = [], [], set()
    review_candidates, handoff_candidates = [], []
    wb = host.workbench
    for path in sorted(wb.root.glob("g-*/meta.json")):
        gid = path.parent.name
        if not re.fullmatch(r"g-[a-f0-9]{10}", gid) or path.is_symlink() or path.parent.is_symlink():
            continue
        meta = wb.meta(gid)
        data = meta.get("delegation") or {}
        if meta["goalId"] != gid or data.get("coreScope") != host.scope:
            continue
        if meta["status"] == "completed" and not (path.parent / "mandate.json").is_symlink():
            if gid in review_goals:
                review_candidates.append(gid)
            if gid in handoff_goals:
                handoff_candidates.append(handoff_goals[gid])
        records = [r for r in data["history"] if r.get("member_id") == mid]
        if not records:
            continue
        first = meta["proposal"]["units"][0]["run"]["input"]
        plan = host.plan(first["plan_ref"])
        if digest(plan) != first["plan_hash"]:
            raise Refusal("STALE_PLAN")
        task = _task(host, db, mid, public, meta, plan, records, evidence)
        terminal = meta["status"] in ("completed", "blocked", "rejected")
        (history if terminal else current).append(task)

    extra = {}
    if team is not None:
        if not commissioned:  # External submissions never constitute local proposal calls.
            for terminal, task in _proposals(host, db, mid, public, evidence):
                (history if terminal else current).append(task)
        roles = [seat["role"] for seat in team.values() if seat["holder"] == mid and seat["available"]]
        identity = ("本地执行成员" if mid in OPERATORS else
                    "常驻 BOT" if mid in {bot_id(slug) for slug in SEATS} else "创始成员")
        extra.update(development=True, roles=roles, identity=identity)

    experiences = dict(candidate=0, confirmed=0)
    for row in db.list_experiences(mid, host.scope["project_id"], include_candidates=True):
        if row["evidence"] and all(digest(ref) in evidence for ref in row["evidence"]):
            experiences[row["status"]] += 1
    for group in (current, history):
        group.sort(key=lambda t: t["lastReceiptAt"] or "", reverse=True)
    tasks = current + history
    for task in tasks:
        host._check_goal(task["goalId"])
    if handoff_candidates:
        handoffs = member_handoff.handoffs(host, mid, handoff_candidates)
        if handoffs:
            extra["handoffs"] = handoffs
            for row in handoffs:
                experiences[row["status"]] += 1
    if review_candidates:
        reviews = _experience_reviews(host, mid, review_candidates)
        if reviews:
            extra["experienceReviews"] = reviews
    host.plan(host.roster_ref)
    if team is not None and team != development_team(host, db, include_terms=True):
        raise Refusal("CHANGED_TENURE")
    return dict(**public[mid], **extra,
                current=current, history=history, steps=_total([t["steps"] for t in tasks]),
                experiences=experiences)
