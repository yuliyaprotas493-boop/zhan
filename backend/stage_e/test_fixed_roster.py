"""Real local registry, assignment and receipt checks. No external model or review."""
from collections import Counter
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from members.common import NotEligible
from . import local_project, routes


class FixedRoster(TestCase):
    objective = "生成项目文件校验清单"
    endpoint = routes.PREFIX + "/members"
    lead = "mem_local_inventory_lead"
    workers = [f"mem_local_inventory_{i}" for i in range(4)]

    def setUp(self):
        self.base = Path(self.enterContext(TemporaryDirectory()))
        self.enterContext(patch.dict(os.environ, GENAI_SPANS_DB=str(self.base / "spans.sqlite3"),
                                    CONSOLE_DATA_DIR=str(self.base / "data"),
                                    STAGE_E_MODEL_ALLOW_PAID="0", STAGE_E_MODEL_ROUTE_FILE=""))

    def open(self, name, lanes, **options):
        src = self.base / name
        if not src.exists():
            src.mkdir()
            for i in range(4):
                (src / f"private-source-{i}").write_text(f"private-material-{name}-{i}")
        with patch.object(local_project, "_lanes", return_value=lanes):
            host = local_project.open_project(self.base / (name + "-work"), src, self.objective, **options)
        self.addCleanup(host.close)
        return host

    def registry(self, host):
        return host.ports["C"].target.registry(host.scope["org_id"])

    def roster(self, host, expected):
        code, body, _ = routes.get(host.workbench, self.endpoint)
        self.assertEqual(code, 200, body)
        self.assertEqual(set(body), {"bots", "operators"})
        bots, operators = body["bots"], body["operators"]
        templates = Path(local_project.__file__).resolve().parents[2] / "bots"
        profiles = {}
        for path in templates.glob("*/BOT.md"):
            heading, _, purpose = path.read_text(encoding="utf-8").splitlines()[:3]
            profiles[path.parent.name] = (heading.removeprefix("# "), purpose.removeprefix("- 职责："))
        self.assertEqual(len(profiles), 14)
        self.assertCountEqual([(r["name"], r["purpose"]) for r in bots], profiles.values())
        self.assertEqual(len({row["id"] for row in bots + operators}), 19)
        self.assertCountEqual([r["id"] for r in operators], [self.lead, *self.workers])
        db = self.registry(host)
        for role, rows in (("candidate", bots), ("active", operators)):
            for item in rows:
                fields = {"id", "name", "purpose", "status"}
                if role == "active":
                    fields.add("receipts")
                    self.assertIs(type(item["receipts"]), int)
                    self.assertEqual(item["receipts"], expected.get(item["id"], 0))
                self.assertEqual(set(item), fields)
                member = db.get_member(item["id"])
                self.assertEqual(item["status"], role)
                self.assertEqual(member["status"], role)
                self.assertEqual(item["name"], member["display_name"])
                self.assertEqual(item["purpose"], member["purpose"])
        encoded = json.dumps(body, ensure_ascii=False)
        for private in (str(self.base), host.scope["project_id"], "private-source", "private-material",
                        "unrelated-member", "private-profile", "BOT.md", "MEMORY.md"):
            self.assertNotIn(private, encoded)
        return body

    def submit(self, host, lanes):
        view = host.submit_text(self.objective, request_id="roster-order")
        self.assertEqual(view["status"], "awaiting_review")
        meta = host.workbench.meta(view["id"])
        self.assertFalse(meta["modelCalls"])
        history = meta["delegation"]["history"]
        self.assertEqual(len(history), 4)
        self.assertEqual(len({r["invocation_id"] for r in history}), 4)
        db = self.registry(host)
        for rec in history:
            assignment = db.get_assignment(host.resolve(rec["appointment_id"])["assignment_id"])
            self.assertEqual(assignment["member_id"], rec["member_id"])
            self.assertEqual(assignment["project_id"], host.scope["project_id"])
            self.assertEqual(assignment["unit_ref"], rec["unit_id"])
        counts = Counter(r["member_id"] for r in history)
        self.assertEqual(set(counts), set(self.workers[:lanes]))
        facts = db.task_facts(host.scope["project_id"], view["id"])
        self.assertEqual(Counter(f["member_id"] for f in facts if f["event_type"] == "receipt"), counts)
        return counts

    def test_one_lane_restart_and_withdrawal(self):
        host = self.open("first", 1)
        self.roster(host, {})
        counts = self.submit(host, 1)
        saved = self.roster(host, counts)
        host.close()
        fresh = self.open("first", 4)
        self.assertEqual(self.roster(fresh, counts), saved)
        (self.base / "first-work" / "REVOKED").touch()
        code, body, _ = routes.get(fresh.workbench, self.endpoint)
        self.assertEqual(code, 403)
        self.assertEqual(set(body), {"error"})

    def test_four_lanes_candidates_cannot_take_assignments(self):
        host = self.open("wide", 4)
        db = self.registry(host)
        data = self.roster(host, {})
        for candidate in data["bots"]:
            with self.assertRaises(NotEligible):
                db.assign_task(candidate["id"], host.scope["project_id"], "not-started",
                               unit_ref="file-1", authority_ref="test-only")
        self.assertFalse(host.workbench.list_goals())
        self.roster(host, self.submit(host, 4))

    def test_shared_organization_isolates_receipt_counts(self):
        org = self.base / "organization"
        a = self.open("alpha", 1, organization=org)
        db = self.registry(a)
        outsider = db.create_member("unrelated-member", "private-profile", profile={"memo": "private-profile"})
        db.activate_member(outsider["member_id"])
        a_counts = self.submit(a, 1)
        first = self.roster(a, a_counts)
        b = self.open("beta", 4, organization=org)
        self.assertNotEqual(a.scope["org_id"], "local")
        self.assertEqual(a.scope["org_id"], b.scope["org_id"])
        self.assertNotEqual(a.scope["project_id"], b.scope["project_id"])
        self.assertTrue(db.path.samefile(self.registry(b).path))
        self.assertEqual(self.roster(b, {})["bots"], first["bots"])
        self.roster(b, self.submit(b, 4))
        self.assertEqual(self.roster(a, a_counts), first)

    def test_new_project_skips_paused_worker_and_restart_preserves_bindings(self):
        org = self.base / "organization"
        old = self.open("initial", 4, organization=org)
        self.registry(old).pause_member(self.workers[0])
        fresh = self.open("later", 4, organization=org)
        before = fresh.scope.copy()
        fresh.close()
        reopened = self.open("later", 1, organization=org)
        self.assertEqual(reopened.scope, before)
        self.assertEqual(self.registry(reopened).get_member(self.workers[0])["status"], "paused")
        view = reopened.submit_text(self.objective, request_id="after-restart")
        self.assertEqual(view["status"], "awaiting_review")
        history = reopened.workbench.meta(view["id"])["delegation"]["history"]
        self.assertEqual({row["member_id"] for row in history}, set(self.workers[1:]))
        code, body, _ = routes.get(reopened.workbench, self.endpoint)
        self.assertEqual(code, 200)
        paused, = (r for r in body["operators"] if r["id"] == self.workers[0])
        self.assertEqual((paused["status"], paused["receipts"]), ("paused", 0))
