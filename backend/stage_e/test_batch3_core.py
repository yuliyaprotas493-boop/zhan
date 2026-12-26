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
        self.addCleanup(self.core.ports["B"].target.ledger.close)
        self.db = self.core.ports["C"].target.registry("org")
        self.wb = Workbench(self.root / "goals", self.plan, delegation=self.core.delegation)

    def plan(self, text, gid):
        return (graph if text == "team" else one_write)(text, gid)

    def appoint(self, t):
        m = self.db.create_member(t.unit_id, "engineering")["member_id"]
        self.db.activate_member(m)
        aid = self.db.assign_task(m, "p", t.goal_id, unit_ref=t.unit_id, authority_ref="host")["assignment_id"]
        ref = self.store("assignment", dict(**self.core.key(t), assignment_id=aid,
                                             runtime_id=t.invocation_id, model_id="rust"))
        return Appointment(t, m, ref, time.time()+60, "lead" if t.group else None)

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
