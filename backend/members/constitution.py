"""Founding charter. A seat survives its holder. A profile confers no authority."""
from contextlib import closing
import json
from uuid import uuid4

from .common import MemberError, _json, _now

KEY = "constitution.v1"
OFFICE = "organization.governance"
FUNCTIONS = (
    ("decision", "个人决策大脑", "理解用户、独立判断、权衡利益"),
    ("architecture", "总架构师", "确定技术方向、统一架构、规划长期演进"),
    ("execution", "执行总管", "分解任务、组建团队、跟踪进度"),
    ("engineering", "首席工程师", "负责核心研发、技术攻关和工程质量"),
    ("resources", "资源总管", "调度算力、预算、模型和设备"),
    ("knowledge", "知识总管", "管理组织记忆、沉淀经验、推动持续学习"),
    ("review", "独立审查官", "独立验收、纠偏、封驳和追责"),
)
PRINCIPLES = (
    "用户拥有最终决定权", "预测偏好不能产生执行权限", "施工与审核职责分离",
    "原始意图始终可追溯", "预算有明确上限", "交付必须具有真实证据",
    "经验必须经过验证才能升格", "所有重要变化可追溯、可回退",
)
POLICY = _json(dict(functions=FUNCTIONS, principles=PRINCIPLES))


def constitution(store, *, initialize=False, names=False):
    # Persist the charter, seats, independent identities and creation events together.
    with closing(store._connect()) as db, db:
        db.execute("BEGIN IMMEDIATE" if initialize else "BEGIN")
        return read_charter(db, store, initialize=initialize, names=names)


def read_charter(db, store, *, initialize=False, names=False):
    row = db.execute("SELECT value FROM metadata WHERE key=?", (KEY,)).fetchone()
    if row is None:
        if not initialize:
            raise MemberError("missing constitution")
        founders = {}
        ts = _now()
        for fid, name, duty in FUNCTIONS:
            sid = "core." + fid
            mid = founders[sid] = "mem_" + uuid4().hex
            db.execute("INSERT INTO seats VALUES(?,?,?,?,?)", (sid, name, duty, "active", ts))
            store._insert_member(db, mid, "formal", name, duty, None, None,
                                 {"foundingSeat": sid, "capabilities": []}, KEY, ts)
        db.execute("INSERT INTO metadata VALUES(?,?)", (KEY, _json(dict(policy=POLICY, founders=founders))))
    else:
        charter = json.loads(row["value"])
        if charter["policy"] != POLICY:
            raise MemberError("charter change requires migration")
        founders = charter["founders"]
    seats = []
    for fid, name, duty in FUNCTIONS:
        sid = "core." + fid
        mid = founders[sid]
        seat = db.execute("SELECT * FROM seats WHERE seat_id=?", (sid,)).fetchone()
        member = db.execute("SELECT * FROM members WHERE member_id=?", (mid,)).fetchone()
        if (not member or not seat or member["member_kind"] != "formal"
                or json.loads(member["profile_json"]).get("foundingSeat") != sid
                or (seat["label"], seat["purpose"]) != (name, duty)):
            raise MemberError("founding records require reconciliation")
        # Task assignments cannot imply a standing appointment.
        active = db.execute("""SELECT m.display_name, m.member_id, m.status FROM assignments a
            JOIN members m ON m.member_id=a.member_id
            WHERE a.seat_id=? AND a.project_id=? AND a.goal_ref IS NULL AND a.unit_ref IS NULL
            AND a.status='active' AND m.status IN ('active','paused','dormant') AND m.member_kind='formal'""",
            (sid, OFFICE)).fetchall()
        if len(active) > 1:
            raise MemberError("overlapping appointments")
        holder = active[0] if active and seat["status"] == "active" else None
        seats.append(dict(id=sid, name=name, purpose=duty, founder=mid,
                          status=member["status"], incumbent=holder[0] if holder and holder[2] == "active" else None))
        if names:
            seats[-1].update(founderName=member["display_name"],
                             holder=holder[1] if holder and holder[1] in founders.values() else None,
                             reserved=holder[0] if holder and holder[2] != "active" else None)
    return dict(seats=seats, principles=list(PRINCIPLES))


CORE = frozenset("core." + key for key, _, _ in FUNCTIONS)
BUILD = frozenset(("execute", "write", "handoff"))


def check_office(db, mid, sid, project, goal, unit, scope):
    """A standing mandate cannot grant project execution or serve as a review signature."""
    if project != OFFICE:
        if sid in CORE:
            raise MemberError("standing seat reserved for governance")
        if BUILD.intersection(scope) and db.execute("""SELECT 1 FROM assignments
                WHERE seat_id='core.review' AND project_id=? AND member_id=?
                AND status IN ('active','paused') LIMIT 1""", (OFFICE, mid)).fetchone():
            raise MemberError("standing reviewer cannot take construction work")
        return
    if (goal is not None or unit is not None or scope != ["read"]
            or sid not in CORE):
        raise MemberError("invalid standing mandate")
    if not db.execute("SELECT 1 FROM metadata WHERE key=?", (KEY,)).fetchone():
        raise MemberError("missing charter")
    if not db.execute("SELECT 1 FROM members WHERE member_id=? AND member_kind='formal'", (mid,)).fetchone():
        raise MemberError("permanent identity required")
    if sid == "core.review":
        for row in db.execute("""SELECT scope_json FROM assignments WHERE member_id=?
                AND status IN ('active','paused')""", (mid,)):
            if BUILD.intersection(json.loads(row["scope_json"])):
                raise MemberError("active construction mandate")
    for row in db.execute("""SELECT seat_id FROM assignments WHERE member_id=?
            AND project_id=? AND status IN ('active','paused')""", (mid, OFFICE)):
        if sid == "core.review" or row["seat_id"] == "core.review":
            raise MemberError("independent review requires a separate member")
