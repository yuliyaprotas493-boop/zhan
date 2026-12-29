"""Seed identities once. The C registry owns status and history, never the lane count."""
from contextlib import closing
import fcntl
import os
import json
from pathlib import Path
from uuid import uuid4

from batch2_protocol import Refusal, digest
from members.constitution import constitution, read_charter
from members.port import MemberPort

TEMPLATES = Path(__file__).resolve().parents[2] / "bots"
SEATS = ("muse", "taizi", "zhongshu-1", "zhongshu-2", "menxia", "shangshu",
         "libu-li", "hubu", "libu-li2", "bingbu-1", "bingbu-2", "xingbu", "gongbu-1", "gongbu-2")
LEAD = "mem_local_inventory_lead"
WORKERS = tuple(f"mem_local_inventory_{i}" for i in range(4))
OPERATORS = (LEAD, *WORKERS)


def _seed(db, *, create):
    # Keep the original local operator ids and never reactivate an existing member.
    for n, mid in enumerate(OPERATORS):
        try:
            row = db.get_member(mid)
        except KeyError:
            if not create:
                raise Refusal("MISSING_MEMBER")
            label = "项目汇总负责人" if not n else f"文件核验员 {n}"
            duty = "汇总已复核的文件结果" if not n else "核验授权项目文件"
            db.create_member(label, duty, member_id=mid)
            row = db.activate_member(mid)
        if row["kind"] != "formal":
            raise Refusal("INVALID_OPERATOR")
    for slug in SEATS:
        mid = bot_id(slug)
        try:
            row = db.get_member(mid)
        except KeyError:
            if not create:
                raise Refusal("MISSING_MEMBER")
            # Only the public heading and responsibility line are imported.
            path = TEMPLATES / slug / "BOT.md"
            if path.is_symlink() or path.parent.is_symlink():
                raise Refusal("INVALID_TEMPLATE")
            with path.open(encoding="utf-8") as file:
                heading, _, role = (file.readline().strip() for _ in range(3))
            if not heading.startswith("# ") or not role.startswith("- 职责："):
                raise Refusal("INVALID_TEMPLATE")
            row = db.create_member(heading[2:], role.removeprefix("- 职责："),
                                   member_id=mid, profile={"originSeat": slug})
        if row["kind"] != "formal" or row["profile"].get("originSeat") != slug:
            raise Refusal("IDENTITY_CONFLICT")


def bot_id(slug):
    # A permanent bootstrap key, not a lookup of whoever currently holds a seat.
    return "mem_" + digest(["founding-member-v1", slug])[:24]


def consultation_groups():
    """Directory shortcuts, never new people, offices or authority to sign."""
    groups = (
        ("planning","中书规划群","方向与任务分解",("muse","zhongshu-1","zhongshu-2")),
        ("review","审查讨论群","门下与刑部讨论风险，不签署验收",("menxia","xingbu")),
        ("coordination","尚书调度群","人员、额度与进度安排",("shangshu","libu-li","hubu")),
        ("implementation","工部建设群","界面、工程与集成",("gongbu-1","gongbu-2")),
        ("research","兵部攻坚群","调研、攻关与复核实验",("bingbu-1","bingbu-2")),
        ("writing","礼部沟通群","用户沟通、文案与制度",("libu-li2","taizi")),
        ("council","智囊团","战略、调研、实验与表达",("zhongshu-1","zhongshu-2","bingbu-1","bingbu-2","libu-li2")),
    )
    for kind,title,purpose,slugs in groups:
        people = [bot_id(slug) for slug in slugs]
        # Replacing a participant must produce a different conversation.
        yield dict(groupKey=digest(["consultation-v1",kind,people]),title=title,purpose=purpose,people=people)


def prepare(root, project, organization, prior):
    from .local_project import _publish
    shared = organization is not None
    if prior and (prior["org_id"] == "local") == shared:
        raise Refusal("UNAUTHORIZED_PLAN")
    home = Path(organization).resolve() if shared else root / "private"
    if shared and any(home.is_relative_to(p) or p.is_relative_to(home) for p in (project, root) if p is not None):
        raise ValueError("organization, workspace and source must be disjoint")
    home.mkdir(parents=True, mode=0o700, exist_ok=True)
    if shared and (home.stat().st_uid != os.getuid() or home.stat().st_mode & 0o077):
        raise ValueError("organization directory must be private")
    fd = os.open(home, os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        org = "local"
        if shared:
            marker = home / "organization.json"
            if marker.is_symlink():
                raise Refusal("INVALID_ORGANIZATION")
            if not marker.exists():
                if (home / "members").exists() or (root / "order.json").exists():
                    raise Refusal("MISSING_ORGANIZATION")
                _publish(marker, "org_" + uuid4().hex)
            org = json.loads(marker.read_bytes())
        if prior and prior["org_id"] != org:
            raise Refusal("UNAUTHORIZED_PLAN")
        port = MemberPort(home, {})
        seal = home / "roster-v1.json"
        if seal.is_symlink() or (seal.exists() and json.loads(seal.read_bytes()) != org):
            raise Refusal("INVALID_ROSTER")
        if prior and "worker_ids" in prior and not seal.exists():
            raise Refusal("MISSING_ROSTER")
        file = port.registry_path(org)
        if file.is_symlink() or ((seal.exists() or prior) and not file.is_file()):
            raise Refusal("MISSING_REGISTRY")
        db = port.registry(org)
        _seed(db, create=not seal.exists())
        if not seal.exists():
            _publish(seal, org)
        constitution(db, initialize=True)
        return home, org, db
    finally:
        os.close(fd)


def public_ids(db, *, conn=None):
    """Only pre-existing public identities. A task or a tenure grants no profile access."""
    charter = read_charter(conn, db) if conn is not None else constitution(db)
    return {*OPERATORS, *(bot_id(slug) for slug in SEATS), *(s["founder"] for s in charter["seats"])}


def development_team(host, db, *, include_terms=False):
    if not hasattr(host, "changes"):
        return None
    from members.studio import team
    host.changes.check()
    return {role["seat"]: role for role in team(db, include_terms=include_terms).values()}


def public_profiles(conn, public):
    marks = ",".join("?" for _ in public)
    rows = {r["id"]: dict(r) for r in conn.execute(f"""
        SELECT member_id AS id,display_name AS name,purpose,status FROM members
        WHERE member_id IN ({marks})""", public)}
    if len(rows) != len(public):
        raise Refusal("MISSING_MEMBER")
    return rows


def project_members(host, *, charter=False, directory=False):
    if not hasattr(host, "roster_ref"):
        raise Refusal("NO_ROSTER")
    host.plan(host.roster_ref)
    port = host.ports["C"].target
    if not port.registry_path(host.scope["org_id"]).is_file():
        raise Refusal("MISSING_REGISTRY")
    db = port.registry(host.scope["org_id"])

    if charter:
        result = constitution(db)
        host.plan(host.roster_ref)
        return result

    team = development_team(host, db) if directory else None
    bot_ids = [bot_id(slug) for slug in SEATS]
    public = [*bot_ids, *OPERATORS]
    with closing(db._connect()) as conn, conn:
        conn.execute("BEGIN")
        # Read only public identity fields. Count receipts in the current project in
        # one consistent snapshot, without loading anyone's history or evidence.
        rows = public_profiles(conn, public)
        counts = dict(conn.execute("""SELECT member_id,count(*) FROM responsibility_facts
            WHERE project_id=? AND event_type='receipt' AND late=0 GROUP BY member_id""",
            (host.scope["project_id"],)))
        result = dict(bots=[rows[mid] for mid in bot_ids],
                      operators=[dict(rows[mid], receipts=counts.get(mid, 0)) for mid in OPERATORS])
        if directory:
            result.update(read_charter(conn, db, names=True))
            result["groups"] = list(consultation_groups())
        if team is not None:
            result["development"] = True
            ids = public_ids(db, conn=conn)
            for seat in result["seats"]:
                active = team[seat["id"]]
                seat["available"] = active["available"]
                if active["available"]:
                    seat["incumbent"] = active["name"]
                    seat["holder"] = active["holder"] if active["holder"] in ids else None
                elif not seat["reserved"]:
                    seat["holder"] = None
    if team is not None and team != development_team(host, db):
        raise Refusal("CHANGED_TENURE")
    host.plan(host.roster_ref)
    return result
