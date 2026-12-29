"""Read only the offline order, pinned project files and scoped registry facts."""
from contextlib import closing, contextmanager
from hashlib import sha256
from itertools import groupby
import json
import os
from pathlib import Path
import re
import sqlite3
import stat

HEX = re.compile("[0-9a-f]{64}")
INVENTORY = "生成项目文件校验清单"
DUPLICATES = "查找内容相同的文件"
HANDOVER = "交接前查重并生成校验清单"
COSTS = "按预算比较方案总成本"
LEAD = "mem_local_inventory_lead"
WORKERS = [f"mem_local_inventory_{i}" for i in range(4)]


class Mismatch(ValueError):
    """Only static labels are safe to report."""


class OpenJournal(Mismatch):
    """An offline snapshot must stop. A live caller may restart with its WAL-aware reader."""
    def __init__(self, path):
        self.path = path
        super().__init__("请先停止工作区并正常关闭数据库")


def require(ok, code="证据关联不一致"):
    if not ok:
        raise Mismatch(code)


def checksum(raw):
    return sha256(raw).hexdigest()


def encode(obj):
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False).encode()


def digest(obj):
    return checksum(encode(obj))


def unique(pairs):
    result = dict(pairs)
    require(len(result) == len(pairs), "重复字段")
    return result


def parse(raw):
    return json.loads(raw, object_pairs_hook=unique)


def directory(path, private=False):
    path = Path(path).absolute()
    require(path.resolve(strict=True) == path and path.is_dir(), "目录不可用或含链接")
    if private:
        info = path.stat()
        require(info.st_uid == os.getuid() and not info.st_mode & 0o077, "需要本人私有目录")
    return path


def read(path, limit=8 * 1024 * 1024):
    directory(path.parent)
    with os.fdopen(os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), "rb") as stream:
        info = os.fstat(stream.fileno())
        require(stat.S_ISREG(info.st_mode) and info.st_nlink == 1 and info.st_size <= limit, "证据文件不可用")
        raw = stream.read(limit + 1)
        require(len(raw) == info.st_size and os.fstat(stream.fileno()).st_mtime_ns == info.st_mtime_ns)
        return raw


@contextmanager
def offline_db(path):
    def version():
        require(path.resolve(strict=True) == path and path.is_file() and path.stat().st_nlink == 1
                and path.stat().st_uid == os.getuid())
        if any(os.path.lexists(str(path) + ext) for ext in ("-wal", "-journal", "-shm")):
            raise OpenJournal(path)
        st = path.stat()
        return st.st_ino, st.st_ctime_ns
    before = version()
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro&immutable=1", uri=True)) as db:
        db.execute("PRAGMA trusted_schema=OFF")
        db.execute("PRAGMA query_only=ON")
        yield db
    require(before == version(), "核对期间数据库已变更")


class Sources:
    db = staticmethod(offline_db)

    def __init__(self, workspace, project, organization):
        w = self.w = directory(workspace, private=True)
        self.live()
        self.project = directory(project)
        require(not w.is_relative_to(self.project) and not self.project.is_relative_to(w))
        org, pid, home = "local", str(self.project), directory(w / "private", private=True)
        if organization:
            home = directory(organization, private=True)
            require(all(not p.is_relative_to(home) and not home.is_relative_to(p) for p in (self.project, w)))
            org = parse(read(home / "organization.json", 128))
            require(re.fullmatch("org_[a-f0-9]{32}", org) and parse(read(home / "roster-v1.json", 128)) == org)
            pid = [pid, str(w)]
        self.registry = home / "members" / checksum(org.encode()) / "registry.sqlite3"
        self.scope = dict(org_id=org, project_id="p-" + digest(pid)[:24], project_root_digest=digest(str(self.project)))
        self.authority = parse(read(w / "authority.json", 4096))
        grants = {"manageSeats", "deliberations"}
        require({"reviewer", "rehearsal"} <= set(self.authority) <= {"reviewer", "rehearsal", *grants}
                and all(self.authority.get(name, self.scope) == self.scope for name in grants)
                and type(self.authority["rehearsal"]) is bool, "工作区授权不匹配")
        self.base = parse(read(w / "order.json", 128))
        plan = self.record("plan", self.base)
        fields = {"inventory", "index_ref", "objective", "lanes", "policy_version", *self.scope}
        self.costs = plan.get("report") == "costs"
        if self.costs:
            fields.update(("report", "costBasis"))
        optional = {"worker_ids"} if self.costs else {"duplicates_ref", "handover_ref", "worker_ids"}
        require(fields <= set(plan) <= fields | optional
                and (plan["objective"] == COSTS) == self.costs
                and all(plan[k] == v for k, v in self.scope.items()) and type(plan["policy_version"]) is int
                and plan["policy_version"] == 1 and plan["objective"] not in (DUPLICATES, HANDOVER),
                "原始授权与路径不匹配")
        directory(self.registry.parent, private=True)
        self.plans = {self.base: plan}
        if "handover_ref" in plan:
            require("duplicates_ref" in plan and plan["objective"] == INVENTORY, "交接核对未获原订单授权")
        common = {k: v for k, v in plan.items() if k not in ("duplicates_ref", "handover_ref")}
        for report, title in (("duplicates", DUPLICATES), ("handover", HANDOVER)):
            if report + "_ref" not in plan:
                continue
            ref = plan[report + "_ref"]
            alt = dict(common, report=report, objective=title)
            require(encode(self.record("plan", ref)) == encode(alt), "派生计划与授权不符")
            self.plans[ref] = alt
        self.claims = self.read_claims()
        lanes = plan["lanes"]
        self.items = plan["inventory"]
        require(type(lanes) is int and 1 <= lanes <= len(self.items) <= 99)
        self.workers = plan.get("worker_ids", WORKERS[:lanes])
        require(len(self.workers) == len(set(self.workers)) == lanes and set(self.workers).issubset(WORKERS))
        require(self.record("source", plan["index_ref"]) == {"text": '{"index": true}'})
        self.sizes, self.proof = {}, []

    def live(self):
        require(not os.path.lexists(self.w / "REVOKED"), "工作区授权已撤回")

    def read_claims(self):
        if len(self.plans) == 1 and not self.costs:
            return {}
        folder = directory(self.w / "private/orders", private=True)
        if self.costs:
            require(not any((self.w / "private").glob("returned-*.json")), "方案报价不支持退回补证")
        # Atomic publication may leave temporary files. Only digest names are claims.
        refs = {p.name for p in folder.iterdir() if HEX.fullmatch(p.name)}
        require(refs and refs <= self.plans.keys(), "订单认领范围不符")
        combined = self.plans[self.base].get("handover_ref")
        require(combined not in refs or refs == {combined}, "交接核对与单项任务重复认领")
        claims = {ref: parse(read(folder / ref, 256)) for ref in refs}
        require(all(isinstance(v, str) and re.fullmatch(r"[a-zA-Z0-9._:-]{1,128}", v)
                    for v in claims.values()) and len(set(claims.values())) == len(claims), "原始请求认领冲突")
        return claims

    def registrations(self):
        if not self.costs and "handover_ref" not in self.plans[self.base]:
            return None
        # A lost claim and missing goal directory must not hide a registered
        # request. At most two single orders can have been submitted.
        root = directory(self.w / "goals")
        with self.db(root / ".requests.sqlite3") as db:
            rows = db.execute("SELECT request, digest, goal FROM requests ORDER BY request LIMIT 3").fetchall()
        goals = {p.name for p in root.iterdir() if p.name.startswith("g-")}
        requests = {r for r, _, _ in rows}
        if self.costs:
            require(len(rows) == 1 and requests == set(self.claims.values()), "方案报价必须唯一登记")
        require(len(requests) == len(rows) == len(goals) <= 2 and {g for _, _, g in rows} == goals
                and all(re.fullmatch("g-[a-f0-9]{10}", g) for g in goals)
                and requests <= set(self.claims.values()), "请求登记与订单认领不符")
        return rows

    def record(self, kind, ref):
        require(HEX.fullmatch(ref))
        raw = read(self.w / "records" / ref)
        row = parse(raw)
        require(checksum(raw) == ref and raw == encode(row) and len(row) == 2 and row[0] == kind,
                "证据引用不匹配")
        return row[1]

    def recompute(self):
        names = [i["path"] for i in self.items]
        require(names == sorted(set(names)), "文件重复或顺序错误")
        if self.costs:
            require(3 <= len(names) <= 33 and "预算.json" in names
                    and all("/" not in name and name.endswith(".json") for name in names), "报价文件范围不符")
            originals = {}
        self.live()
        for _, group in groupby(sorted(self.items, key=lambda i: i["sha256"]), key=lambda i: i["sha256"]):
            first, paths = None, []
            for item in group:
                name = item["path"]
                require(set(item) == {"path", "ref", "sha256"} and len(name) <= 240 and "\\" not in name
                        and not any(ord(c) < 32 for c in name)
                        and all(p and not p.startswith(".") and p not in ("target", "node_modules", "__pycache__")
                                for p in name.split("/")), "授权文件路径无效")
                desc = parse(self.record("source", item["ref"])["text"])
                require(desc == dict(path=name, sha256=item["sha256"]), "来源描述不符")
                value = read(self.project / name, 8192 if self.costs else 24 * 1024 * 1024)
                require(checksum(value) == item["sha256"], "原始文件已变更")
                if self.costs:
                    originals[name] = value
                if first is None:
                    first = value
                require(first == value, "同摘要文件字节不一致")
                self.sizes[item["ref"]] = len(value)
                paths.append(name)
                del value
            if len(paths) > 1:
                self.proof.append(dict(paths=paths, bytesPerFile=len(first), identical=True))
        self.proof.sort(key=lambda g: g["paths"])
        if self.costs:
            from .review_costs import rebuild
            basis, rendered = rebuild(originals)
            require(encode(basis) == encode(self.plans[self.base]["costBasis"]), "授权报价口径与原件不符")
            self.cost_report = rendered

    def original(self, gid, meta, plan_ref):
        with self.db(self.w / "goals/.requests.sqlite3") as db:
            (request, expected), = db.execute("SELECT request,digest FROM requests WHERE goal=?", (gid,))
        if self.claims:
            require(plan_ref in self.claims and self.claims[plan_ref] == request, "原始请求未认领该计划")
        proposal = parse(json.dumps(meta["proposal"]).replace(gid, "__GOALID__"))
        body = dict(requestId=request, text=meta["text"], proposal=proposal)
        raw = json.dumps(body, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()
        require(checksum(raw) == expected and meta["kernelPlan"]["objective"] == meta["text"], "原始请求不匹配")
        return expected

    def participants(self, gid, rows, ref):
        pid = self.scope["project_id"]
        query = """SELECT h.unit_ref,h.member_id,h.runtime_id,h.assignment_id,v.assignment_ref,f.evidence_json
            FROM lease_history h JOIN lease_versions v USING(project_id,goal_ref,unit_ref,fence)
            JOIN members m ON m.member_id=h.member_id AND m.member_kind='formal' AND m.status='active'
            JOIN assignments a ON a.assignment_id=h.assignment_id
            JOIN responsibility_facts f ON f.assignment_id=h.assignment_id AND f.fence=h.fence
            WHERE h.project_id=? AND h.goal_ref=? AND h.fence=1 AND h.state='completed' AND h.model_id='rust'
            AND v.revision=1 AND a.project_id=h.project_id AND a.goal_ref=h.goal_ref AND a.unit_ref=h.unit_ref
            AND a.authority_ref=? AND a.member_id=h.member_id AND a.status='active'
            AND f.project_id=h.project_id AND f.goal_ref=h.goal_ref AND f.unit_ref=h.unit_ref
            AND f.member_id=h.member_id AND f.runtime_id=h.runtime_id AND f.model_id='rust'
            AND f.event_type='receipt' AND f.source_system='stage-e' AND f.late=0 AND f.outcome='succeeded'
            AND f.source_ref='stage-e://'||h.goal_ref||'/runtime/receipts/'||h.runtime_id ORDER BY h.unit_ref"""
        with self.db(self.registry) as db:
            require(db.execute("SELECT status FROM members WHERE member_id=?", (LEAD,)).fetchone() == ("active",),
                    "汇总负责人不可用")
            count, = db.execute("SELECT count(*) FROM lease_history WHERE project_id=? AND goal_ref=?",
                                (pid, gid)).fetchone()
            facts = db.execute(query, (pid, gid, ref)).fetchall()
        require(count == len(rows) == len(facts) and [r[0] for r in facts] == sorted(rows)
                and len({r[2] for r in facts}) == len(rows), "参与履历不完整")
        people = []
        for uid, mid, iid, aid, assignment, evidence in facts:
            row = rows[uid]
            expected = LEAD if uid == "index" else self.workers[(int(uid[5:]) - 1) % len(self.workers)]
            require(mid == row["member_id"] == expected and iid == row["invocation_id"]
                    and assignment == row["appointment_id"], "成员任命不符")
            key = dict(org_id=self.scope["org_id"], project_id=pid, goal_id=gid, revision=1,
                       unit_id=uid, invocation_id=iid, attempt_id=gid + "." + uid + ".a1")
            require(re.fullmatch("i-[0-9a-f]{32}", iid))
            binding = self.record("assignment", assignment)
            require(binding == dict(key, assignment_id=aid, runtime_id=iid, model_id="rust",
                                    expires=row["lease"]["appointment"]["expires_at"]))
            source = f"stage-e://{gid}/runtime/receipts/{iid}"
            people.append(dict(member_id=mid, runtime_id=iid, evidence_ref=source, model_family="rust"))
            row["_key"], row["_evidence"] = key, parse(evidence)
        return people
