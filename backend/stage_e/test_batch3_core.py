"""Real Rust/GenOrg/SQLite. Offline host records, no model or independent sign-off."""
import json
import time
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

from batch2_protocol import digest, scope
from stage_g.dispatch import Appointment
from .batch3_core import Core
from .orchestrator import Workbench
from .test_batch1_independent import one_write
from .test_batch2_a_execution import graph


class Flow(TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.refs = self.root / "records"
        self.refs.mkdir()
        self.limit = 5
        self.lead = None
        self.allowed = True
        self.open()

    def store(self, kind, obj):
        ref = digest([kind, obj])
        path = self.refs / ref
        with TemporaryDirectory(dir=self.refs) as folder:
            tmp = Path(folder) / "record"
            tmp.write_text(json.dumps([kind, obj]))
            tmp.replace(path)
        return ref

    def record(self, ref):
        row = json.loads((self.refs / ref).read_text())
        self.assertEqual(digest(row), ref)
        return row

    def resolve(self, ref):
        return self.record(ref)[1]

    def open(self):
        self.core = Core(self.root / "private", org_id="org", project_id="p",
            authorize=lambda role, m: m["key"]["project_id"] == "p" and m["key"]["org_id"] == "org",
            store=self.store, resolve=self.resolve, policy=self.policy, family=lambda model: "rust",
            authenticate=lambda kind, ref, key, obj: self.record(ref) == [kind, obj],
            step_cap=self.limit, appoint=self.appoint, current=lambda lease: self.allowed,
            contract_for=self.contract, review_for=self.lookup, cancelled=lambda t: False)
        self.addCleanup(self.core.close)
        self.db = self.core.ports["C"].target.registry("org")
        self.wb = Workbench(self.root / "goals", self.plan, delegation=self.core.delegation)

    def plan(self, text, gid):
        return (graph if text == "team" else one_write)(text, gid)

    def appoint(self, t):
        if self.lead is None:
            self.lead = self.db.create_member("负责人", "engineering")["member_id"]
            self.db.activate_member(self.lead)
        m = self.lead
        if t.group:
            m = self.db.create_member(t.unit_id, "engineering", kind="temporary",
                cohort_id=t.invocation_id, parent_member_id=self.lead)["member_id"]
            self.db.activate_member(m)
        aid = self.db.assign_task(m, "p", t.goal_id, unit_ref=t.unit_id, authority_ref="host")["assignment_id"]
        ref = self.store("assignment", dict(**self.core.key(t), assignment_id=aid,
                                             runtime_id=t.invocation_id, model_id="rust"))
        return Appointment(t, m, ref, time.time()+60, self.lead if t.group else None)

    def source(self, key):
        return self.store("source", dict(text="保存记录" if key["unit_id"] == "intake" else key["unit_id"]))

    def contract(self, t):
        key = self.core.key(t)
        source = self.source(key)
        return self.store("contract", dict(scope=scope(key), key=key, outputs=list(t.outputs),
            plan_digest=t.plan_digest, run_digest=t.run_digest,
            clauses={"content":{"text":"write approved source","constraints":[]}},
            checks={"content":["sha256"]}, expected_sha256=sha256(self.resolve(source)["text"].encode()).hexdigest(),
            policy_version=1, max_chars=100, materials=[source], review_required=True))

    def policy(self, key, binding):
        ref = self.source(key)
        meta = dict(version=1, required=True, origin="explicit", trust="owner", domain="project",
                    digest=digest(self.resolve(ref)), expires=4000000000, conflict=False, ancestors=[])
        return dict(key=key, binding=binding, epoch=1, runtime_id=key["invocation_id"], model_id="rust",
                    expires=4000000000, sources={ref:meta})

    def lookup(self, key, bundle):
        return None

    def submit(self, text="保存记录"):
        view = self.wb.submit(text, request_id="v9.1")
        self.gid = view["id"]
        self.files = self.wb.gdir(self.gid) / "files" / "work" / self.gid
        return self.wb.meta(self.gid)

    def raw(self):
        return list((self.root / "private").glob("units/*/runtime/receipts/*.json"))

    def test_pending_restart(self):
        m = self.submit()
        self.assertEqual(m["status"], "awaiting_review", m["log"])
        self.assertEqual((self.files / "goal.txt").read_text(), "保存记录")
        self.assertEqual(len(self.raw()), 1)
        rec, = m["delegation"]["history"]
        self.assertTrue(rec["settled"])
        self.assertEqual(self.raw()[0].stem, rec["invocation_id"])
        self.assertEqual(len([f for f in self.db.task_facts("p", self.gid) if f["event_type"] == "receipt"]), 1)
        self.open()
        self.wb.advance(self.gid)
        self.assertEqual(self.submit()["status"], "awaiting_review")
        self.assertEqual(len(self.raw()), 1)

    def test_subswarm(self):
        m = self.submit("team")
        self.assertEqual(m["status"], "awaiting_review", m["log"])
        self.assertEqual(m["delegation"]["mode"], "subswarm")
        self.assertEqual(len(self.raw()), 2)
        for name in ("left", "right"):
            self.assertEqual((self.files / name).read_text(), name)
        self.assertFalse((self.files / "goal.txt").exists())

    def fixture_review(self, key, bundle):
        # Synthetic authority record solely for testing D and downstream gates.
        from verification.core import GoalVersion
        contract = self.resolve(bundle["contract_ref"])
        goal = GoalVersion(key["revision"], contract["clauses"])
        return self.store("review", dict(candidate_ref=bundle["candidate_ref"],
            contract_ref=bundle["contract_ref"], history_ref=bundle["history_ref"], substitute=False,
            reviewer=dict(member="test-review", instance="test-instance", family=self.family),
            covered=["content"], clause_hashes=goal.clause_hashes, verdict="pass", reviewed_deleted=[]))

    def test_fixture_review_gate_and_learning(self):
        self.family = "rust"
        self.core.review_for = self.fixture_review
        self.core.retain = lambda *args: True
        m = self.submit()
        self.assertEqual(m["status"], "awaiting_review")
        rec, = m["delegation"]["history"]
        member = rec["member_id"]
        self.assertFalse(self.db.list_experiences(member, "p", include_candidates=True))
        self.family = "fixture"
        self.wb.advance(self.gid)
        m = self.wb.meta(self.gid)
        self.assertEqual(m["status"], "completed", m["log"])
        rec, = m["delegation"]["history"]
        self.wb.advance(self.gid)
        row, = self.db.list_experiences(member, "p", include_candidates=True)
        self.assertEqual(rec["learning"], row["experience_id"])
        self.assertEqual(row["status"], "candidate")
        self.assertFalse(self.db.list_experiences(member, "p"))
        self.assertFalse(self.db.list_experiences(member, "foreign", include_candidates=True))
        self.assertEqual(len(self.raw()), 1)

    def test_fixture_fan_in(self):
        self.family = "fixture"
        self.core.review_for = self.fixture_review
        self.core.release_temp = lambda *args: True
        m = self.submit("team")
        self.assertEqual(m["status"], "completed", m["log"])
        self.assertEqual(len(self.raw()), 3)
        for rec in m["delegation"]["history"]:
            if rec["group"]:
                self.assertEqual(self.db.get_member(rec["member_id"])["status"], "reclaimed")
            self.assertEqual(len(self.resolve(rec["verification"]["history_ref"])["participants"]), 3)
        self.assertEqual((self.files / "goal.txt").read_text(), "join")

    def test_budget_denied(self):
        self.limit = 0
        self.open()
        m = self.submit()
        self.assertEqual(m["status"], "blocked")
        self.assertEqual(m["receipts"]["intake"]["reason"], "BUDGET_EXHAUSTED")
        self.assertTrue(m["delegation"]["history"][0]["settled"])
        self.assertEqual(self.raw(), [])
        self.assertFalse((self.files / "goal.txt").exists())

    def test_raw_drift(self):
        self.submit()
        self.raw()[0].write_text("{}")
        self.wb.advance(self.gid)
        self.assertEqual(self.wb.meta(self.gid)["status"], "blocked")
        self.assertEqual(len(self.raw()), 1)

    def test_revoke_at_compile(self):
        policy = self.policy
        def revoke(*args):
            self.allowed = False
            return policy(*args)
        self.core.host_policy = revoke
        self.submit()
        self.assertFalse(self.allowed)
        self.assertEqual(self.raw(), [])

    def test_lost_reply(self):
        send = self.core.ports["A"].target.deps["receive"]
        def lost(*args):
            send(*args)
            raise TimeoutError()
        self.core.ports["A"].target.deps["receive"] = lost
        m = self.submit()
        self.assertEqual(m["status"], "needs_reconcile")
        self.open()
        self.wb.advance(self.gid)
        self.assertEqual(len(self.raw()), 1)
        self.assertFalse((self.files / "goal.txt").exists())
        from .org_bridge import restore_lease
        from .batch2_dispatch import call
        t = restore_lease(m["delegation"]["history"][0]).appointment.ticket
        self.assertEqual(call(self.core.ports, self.core.key(t), "B", "lookup")["state"], "held")

    def test_cold_handoff_and_scope_fence(self):
        from .handoff import cold_handoff
        self.submit("team")
        view = cold_handoff(self.wb, self.gid)
        self.assertEqual(view["handoff"]["rerunCompletedUnits"], [])
        self.assertEqual(len(self.raw()), 2)
        self.open()
        self.core.scope["project_id"] = "foreign"
        self.wb.advance(self.gid)
        self.assertEqual(self.wb.meta(self.gid)["status"], "blocked")
        self.assertEqual(len(self.raw()), 2)

    def test_concurrent_effect_boundaries(self):
        from threading import Barrier
        both = Barrier(2, timeout=5)
        send = self.core.ports["A"].target.deps["receive"]
        def concurrent(*args):
            both.wait()
            return send(*args)
        self.core.ports["A"].target.deps["receive"] = concurrent
        m = self.submit("team")
        self.assertEqual(m["status"], "awaiting_review", m["log"])
        self.assertEqual(len(self.raw()), 2)
        self.assertEqual(len({path.parent.parent.parent for path in self.raw()}), 2)

    def test_connections_bounded_across_callers(self):
        from concurrent.futures import ThreadPoolExecutor
        ledger = self.core.ports["B"].target.ledger
        for i in range(5):
            with ThreadPoolExecutor(max_workers=1) as caller:
                view = caller.submit(self.wb.submit, "保存记录", request_id=f"bounded.{i}").result()
            self.assertEqual(view["status"], "awaiting_review")
        self.assertEqual(len(self.raw()), 5)
        self.assertLessEqual(len(ledger._conns), 1 + self.core.delegation.parallelism)
        self.core.close()
        self.assertEqual(len(ledger._conns), 0)

    def test_wrong_grant_cannot_resolve_source(self):
        reads = []
        original = self.core.ports["F"].target.deps["resolve"]
        def track(ref):
            reads.append(ref)
            return original(ref)
        self.core.ports["F"].target.deps["resolve"] = track
        for field, value in (("epoch", True), ("runtime_id", "other"), ("model_id", "other")):
            with self.subTest(field=field):
                self.core.host_policy = lambda k, b: dict(self.policy(k, b), **{field:value})
                view = self.wb.submit("保存记录", request_id=field)
                self.assertEqual(view["status"], "blocked")
                self.assertEqual(reads, [])
                self.assertEqual(self.raw(), [])

    def test_team_lead_cannot_sign_own_group(self):
        self.family = "fixture"
        def lookup(key, bundle):
            row = self.resolve(self.fixture_review(key, bundle))
            row["reviewer"]["member"] = self.lead
            return self.store("review", row)
        self.core.review_for = lookup
        m = self.submit("team")
        self.assertEqual(m["status"], "blocked")
        self.assertEqual(len(self.raw()), 2)
        self.assertFalse((self.files / "goal.txt").exists())

    def test_invalid_integrity_cache_never_promotes(self):
        from .handoff import integrity_report
        m = self.submit()
        cache = self.wb.gdir(self.gid) / "integrity-view-cache.json"
        for payload in ([], {"seq": True, "verdict": "PASS"}, {"seq": m["capsule"]["seq"], "verdict": 1}):
            cache.write_text(json.dumps(payload))
            self.assertIsNone(integrity_report(self.wb, m, persist=False)["verdict"])
        cache.write_text("{")
        with self.assertLogs("stage_e.handoff", level="WARNING"):
            self.assertIsNone(integrity_report(self.wb, m, persist=False)["verdict"])
        self.assertEqual(cache.read_text(), "{")
