"""Read a stable V9 rehearsal in place. No dispatch, approval or signing."""
from contextlib import ExitStack, nullcontext
import fcntl
import os
import re
import sqlite3
import stat
from types import SimpleNamespace

from batch2_protocol import Refusal
from stage_e.decision_costs import _reader
from stage_e.project_intent import match_objective
from stage_e.project_jobs import proposal
from stage_e.project_sources import safe_path
from .review_packet import _packet
from .review_sources import (COSTS, HEX, INVENTORY, Mismatch, Sources, digest,
                             directory, encode, parse, read, require)


def _stamp(path):
    info = path.lstat()
    return info.st_dev, info.st_ino, info.st_ctime_ns, info.st_size


class _Live(Sources):
    """Hold the host's order and command locks and one read view per ledger."""
    def __init__(self, workspace, project, organization, stack):
        self.stack, self.connections, self.versions = stack, {}, {}
        self.entries = []
        root = directory(workspace, private=True)
        self.watch(root / "authority.json", root / "order.json")
        super().__init__(root, project, organization)
        plan = self.plans[self.base]
        require(self.authority["rehearsal"] and plan["objective"] in (INVENTORY, COSTS),
                "仅支持默认的本机演练")
        home = self.registry.parents[2]
        seal = home / "roster-v1.json"
        self.watch(seal)
        require(parse(read(seal, 128)) == self.scope["org_id"], "成员库未绑定")
        if organization:
            self.watch(home / "organization.json")
        folder = directory(root / "goals")
        self.watch(folder)
        goals = sorted(folder.glob("g-*"))
        require(1 <= len(goals) <= 2 and all(re.fullmatch("g-[0-9a-f]{10}", p.name) for p in goals),
                "目标登记不完整")
        for goal in goals:
            lock = directory(goal) / ".command.lock"
            self.watch(lock, goal / "meta.json", goal / "kernel-plan.json", goal / "kernel-state.json")
            require(stat.S_ISREG(lock.lstat().st_mode) and lock.lstat().st_nlink == 1)
            self.shared(lock)
        inbox = directory(root / "private/review-requests", private=True)
        self.watch(inbox, *inbox.iterdir())
        self.watch(*inbox.parent.glob("returned-*.json"))
        self.db(self.registry)
        self.db(root / "private/context-index.sqlite")
        self.db(root / "private/budget-ledger.sqlite3")
        self.registrations()

    def watch(self, *paths):
        for path in paths:
            if path not in self.versions:
                self.versions[path] = _stamp(path)

    def shared(self, path):
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        self.stack.callback(os.close, fd)
        fcntl.flock(fd, fcntl.LOCK_SH | fcntl.LOCK_NB)
        require(os.path.samestat(os.fstat(fd), path.lstat()), "工作区锁已变更")

    def db(self, path):
        if path not in self.connections:
            self.watch(path)
            db = self.connections[path] = self.stack.enter_context(_reader(path))
            wal = path.with_name(path.name + "-wal")
            if os.path.lexists(wal):
                self.watch(wal)
                require(db.execute("PRAGMA journal_mode").fetchone() == ("wal",), "数据库日志不匹配")
        return nullcontext(self.connections[path])

    def record(self, kind, ref):
        require(HEX.fullmatch(ref))
        self.watch(self.w / "records" / ref)
        return super().record(kind, ref)

    def read_claims(self):
        folder = self.w / "private/orders"
        if len(self.plans) == 1 and not self.costs:
            require(not os.path.lexists(folder), "单项订单出现额外认领")
            return {}
        if folder not in self.versions:
            self.watch(directory(folder, private=True))
            self.shared(folder)
        claims = super().read_claims()
        for ref in claims:
            self.watch(folder / ref)
        return claims

    def registrations(self):
        root = self.w / "goals"
        with self.db(root / ".requests.sqlite3") as db:
            rows = db.execute("SELECT request,digest,goal FROM requests ORDER BY request LIMIT 3").fetchall()
        goals = {p.name for p in root.glob("g-*")}
        require(all(re.fullmatch(r"[a-zA-Z0-9._:-]{1,128}", r[0]) for r in rows)
                and len(rows) == len(goals) == (len(self.claims) or 1) and {r[2] for r in rows} == goals
                and (not self.claims or {r[0] for r in rows} == set(self.claims.values())),
                "原始请求、认领和目标登记不一致")
        return rows

    def recompute(self):
        # Inspect names before reading authorized bytes. Extra project files also invalidate the order.
        pending, names = [self.project], set()
        while pending:
            root = directory(pending.pop())
            self.watch(root)
            for path in root.iterdir():
                name = safe_path(str(path.relative_to(self.project)))
                self.watch(path)
                if stat.S_ISDIR(path.lstat().st_mode):
                    pending.append(path)
                else:
                    names.add(name)
        require(names == {i["path"] for i in self.items}, "项目文件集合与授权不一致")
        super().recompute()

    def original(self, gid, meta, plan_ref):
        original = super().original(gid, meta, plan_ref)
        plan = self.plans[plan_ref]
        options = {p["objective"] for p in self.plans.values()}
        scope = SimpleNamespace(approved_options=options, approved_objective=self.plans[self.base]["objective"],
                                inventory_count=len(self.items))
        require(match_objective(scope, meta["text"]) == plan["objective"]
                and encode(meta["proposal"]) == encode(proposal(plan_ref, plan, gid)), "原始委托超出授权")
        folder = self.w / "goals" / gid
        for path, key in (("kernel-plan.json", "kernelPlan"), ("kernel-state.json", "kernelState")):
            require(encode(parse(read(folder / path, 32 * 1024 * 1024))) == encode(meta[key]), "内核记录不符")
        state, data = meta["kernelState"], meta["delegation"]
        done = set(meta["receipts"])
        require(meta["executionMode"] == "delegated" and meta["generation"] == 1
                and not data.get("settlementPending") and not meta["decisions"]
                and state["allDone"] is ("index" in done) and state["spentMicros"] == 0
                and state["goalId"] == gid and state["accepted"] is True and not state["errors"]
                and state["structureDigest"] == data["plan"] and state["proposal"] == meta["proposal"]
                and encode(meta["attempts"]) == encode(dict.fromkeys(done, 1))
                and [(u["id"], u["status"]) for u in state["units"]] == [
                    (u["id"], "done" if u["id"] in done else "pending") for u in meta["proposal"]["units"]],
                "仍有未确认的执行或结算")
        return original

    def participants(self, gid, rows, ref):
        people = super().participants(gid, rows, ref)
        with self.db(self.registry) as db:
            returned = db.execute("""SELECT l.runtime_id FROM leases l JOIN lease_history h
                USING(project_id,goal_ref,unit_ref,fence,member_id,assignment_id,model_id,runtime_id)
                WHERE project_id=? AND goal_ref=? AND l.state='returned' AND l.token_hash IS NULL""",
                (self.scope["project_id"], gid)).fetchall()
            for table in ("leases", "lease_versions", "assignments"):
                count, = db.execute("SELECT count(*) FROM " + table + " WHERE project_id=? AND goal_ref=?",
                                    (self.scope["project_id"], gid)).fetchone()
                require(count == len(rows), "存在未绑定的成员任命")
            outcomes = db.execute("""SELECT runtime_id,outcome,late FROM responsibility_facts
                WHERE project_id=? AND goal_ref=? AND event_type='receipt'""",
                (self.scope["project_id"], gid)).fetchall()
            require(sorted(outcomes) == sorted((p["runtime_id"], "succeeded", 0) for p in people),
                    "执行收件存在未知或冲突结果")
        require(sorted(returned) == sorted((p["runtime_id"],) for p in people), "成员控制权未归还")
        for row in rows.values():
            key = row["_key"]
            unit = self.w / "private/units" / digest(key)
            output, = row["outputs"]
            require(re.fullmatch(r"work/g-[0-9a-f]{10}/(?:results/[0-9]+\.json|[A-Z0-9]+(?:\.json)?)", output))
            self.watch(unit / "runtime/receipts" / (key["invocation_id"] + ".json"),
                       unit / "candidate" / output, self.w / "goals" / gid / "files" / output)
            require(not row.get("appointmentPending") and not row.get("reservationPending")
                    and row["lease"]["expires_at"] == row["lease"]["appointment"]["expires_at"],
                    "任命或预留未确认")
            self.entries.append(_entry(self, row))
        return people


def _entry(s, row):
    """Bind a receipt to the original dispatch, including its non-withdrawn material."""
    key, bundle = row["_key"], row["bundle"]
    iid, ref = key["invocation_id"], bundle["contract_ref"]
    contract = s.record("contract", ref)
    candidate = s.record("candidate", bundle["candidate_ref"])
    proof = s.record("receipt", candidate["receipt_ref"])
    spec = dict(member_id=row["member_id"], assignment_ref=row["appointment_id"],
                purpose="implementation", policy_version=contract["policy_version"])
    binding = digest([key, spec, 1, iid, "rust"])
    source, = contract["materials"]
    with s.db(s.w / "private/context-index.sqlite") as db:
        (ctx_ref, body, signature), = db.execute("""SELECT ref,body_hash,signature FROM contexts
            JOIN sources ON ref=context WHERE binding=? AND invalid=0 AND domain=? AND source=?
            AND NOT EXISTS (SELECT 1 FROM withdrawn w WHERE w.domain=sources.domain AND w.source=sources.source)""",
            (binding, key["org_id"], source))
    context = s.record("context", ctx_ref)
    require(digest(context) == body and context == dict(binding=binding, signature=signature,
            source_refs=[source], text=s.record("source", source)["text"]), "派发上下文不符")
    order = dict(**spec, key=key, contract_ref=ref, clause_refs=[ref], capability=contract["capability"],
                 outputs=contract["outputs"], write_set=contract["outputs"], dependencies=contract["dependencies"],
                 inputs=[source], resources=proof["usage"])
    require(s.record("order", digest(["order", order])) == order
            and proof["request_hash"] == digest([order, ctx_ref]), "原始派发与回执未绑定")
    expected = (key["goal_id"], iid, digest(key), proof["request_hash"], proof["provider_id"], digest(proof))
    entry = dict(goal=key["goal_id"], unit=key["unit_id"], invocation=iid,
                 receipt=proof["raw"]["receipt_sha256"], steps=1)
    return expected, entry


def _settlement(s):
    expected, entries = zip(*sorted(s.entries))
    n = len(expected)
    with s.db(s.w / "private/budget-ledger.sqlite3") as db:
        for table in ("leases", "resource_scope", "port_bindings", "resource_lines"):
            require(db.execute("SELECT count(*) FROM " + table).fetchone() == (n,), "存在未绑定的预算记录")
        rows = db.execute("""SELECT goal_id,invocation,scope_hash,l.request_hash,receipt,payload_hash,
                                    b.control_lease_id FROM leases l JOIN resource_lines USING(lease_id)
            JOIN resource_scope s USING(lease_id) JOIN port_bindings b ON b.reservation_id=l.lease_id
            WHERE l.status='settled' AND dispatch_state='settled' AND pending=0 AND conflict IS NULL
            AND l.request_hash=s.request_hash AND l.request_hash=b.request_hash AND invocation=b.invocation_id
            AND revision=1 AND epoch=1 AND pool='execution' AND pool_id='execution'
            AND unit='steps' AND amount=1 AND actual=1 AND reserved=0 AND charged=0
            AND prompt=0 AND completion=0 AND cost IS NULL ORDER BY goal_id,invocation""").fetchall()
        require(tuple(r[:6] for r in rows) == expected and all(HEX.fullmatch(r[6]) for r in rows)
                and len({r[6] for r in rows}) == n and db.execute("""SELECT id,spent,prompt,completion,
                unknown_usage,settled,charged_leases FROM totals""").fetchall() == [(1, 0, 0, 0, 0, n, 0)]
                and db.execute("SELECT name,value FROM limits").fetchall() == [("tokens", 0)],
                "预算结算、用量或回执不符")
    return dict(settled=n, steps=n, tokens=0, unknown=0, conflicts=0, entries=list(entries))


def live_packet(workspace, project, organization=None):
    """Local reviewer only. Includes authorized relative filenames. Fail closed on a moving view."""
    try:
        with ExitStack() as stack:
            s = _Live(workspace, project, organization, stack)
            result = _packet(s)
            result["scope"] = s.scope
            result["authorization"] = dict(order=s.base, files=len(s.items), lanes=len(s.workers),
                objectives={ref: p["objective"] for ref, p in s.plans.items()},
                inventory=[dict(path=i["path"], sha256=i["sha256"]) for i in s.items])
            from .review_mandate import QUESTION_FAMILY, QUESTION_SCOPE, DUPLICATES
            if s.authority["reviewer"]["family"] == QUESTION_FAMILY:
                # _Live.original matched the entire original against this independent
                # inventory and verified its registration, kernel plan and proposal.
                require(len(result["goals"]) == 1 and
                        s.plans[result["goals"][0]["plan"]]["objective"] == DUPLICATES,
                        "只接受一张整批查重订单")
                result["authorization"]["wording"] = QUESTION_SCOPE
            result["settlement"] = _settlement(s)
            s.live()
            require(all(_stamp(path) == version for path, version in s.versions.items()), "复算期间证据已变更")
        return result
    except Mismatch:
        raise
    except BlockingIOError:
        raise Mismatch("工作区正在变更，请稍后重新核对") from None
    except (OSError, sqlite3.Error, ValueError, TypeError, AttributeError, IndexError, KeyError,
            OverflowError, RecursionError, StopIteration, RuntimeError, Refusal):
        raise Mismatch("现场证据、授权或只读数据库快照不可核实") from None
