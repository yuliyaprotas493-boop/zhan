"""Real Rust and isolated member stores. Review facts below are test fixtures only."""
from datetime import datetime
import json
from unittest import TestCase
from unittest.mock import patch

from batch2_protocol import Refusal, digest
from . import execution, test_fixed_roster
from .member_activity import _purpose, member_activity
from .project_intent import COSTS, DUPLICATES, HANDOVER, OBJECTIVE
from .roster import LEAD, WORKERS, project_members


class Activity(TestCase):
    def setUp(self):
        self.f = f = test_fixed_roster.FixedRoster()
        self.addCleanup(f.doCleanups)
        f.setUp()
        self.org = f.base / "organization"
        self.host = f.open("first", 2, organization=self.org, duplicates=True)
        self.db = f.registry(self.host)
        self.mid = WORKERS[0]

    def read(self):
        return member_activity(self.host, self.mid)

    def test_cost_and_handover_titles_in_current_and_history(self):
        src = self.f.base / "quotes"
        src.mkdir()
        quote = dict(方案="甲", 一次性元="20", 每月元="30", 退出元="0", 依据="private-quote")
        for name, data in (("预算", dict(最短月数=1, 最长月数=6, 总预算元="200")),
                           ("甲", quote), ("乙", dict(quote, 方案="乙"))):
            (src / (name + ".json")).write_text(json.dumps(data), encoding="utf-8")
        handover = self.f.open("handover", 1, organization=self.org, duplicates=True, handover_check=True)
        self.f.objective = COSTS
        costs = self.f.open("quotes", 1, organization=self.org, compare_costs=True)
        for host, title, count, hint in ((costs, COSTS, 3, "预算或报价"), (handover, HANDOVER, 4, "交接")):
            goal = host.submit_text(title, request_id="order")
            self.assertEqual(host.advance(goal["id"])["status"], "awaiting_review")
            activity = member_activity(host, self.mid)
            task, = activity["current"]
            self.assertEqual((task["title"], task["role"], task["receipts"], task["steps"]),
                             (title, "核验文件", count, count))
            self.assertIn(hint, task["reason"])
            self.assertNotIn("private-", json.dumps(activity))
            self.assertEqual(activity["history"], [])
            # Exercise the historical projection without changing a receipt or granting review.
            meta = host.workbench.meta(goal["id"])
            with patch.object(host.workbench, "meta", return_value=dict(meta, status="blocked")):
                archived, = member_activity(host, self.mid)["history"]
                self.assertEqual((archived["title"], archived["reason"]), (title, task["reason"]))

    def test_public_only_and_double_authorization(self):
        roster = project_members(self.host)
        seats = project_members(self.host, charter=True)["seats"]
        ids = [s["founder"] for s in seats] + [r["id"] for r in roster["bots"] + roster["operators"]]
        self.assertEqual(len(set(ids)), 26)
        for mid in ids:
            row = member_activity(self.host, mid)
            self.assertEqual((row["id"], row["current"], row["history"], row["steps"]), (mid, [], [], None))
        outsider = self.db.create_member("private", "private")["member_id"]
        for mid in (outsider, "../", seats[0]["id"], "", None):
            with self.assertRaises(Refusal):
                member_activity(self.host, mid)
        with patch.object(self.host, "authorize_plan", side_effect=[True, False]), self.assertRaises(Refusal):
            self.read()
        (self.f.base / "first-work" / "REVOKED").touch()
        with self.assertRaises(Refusal):
            self.read()

    def test_attribution_restart_and_missing_accounting(self):
        self.f.submit(self.host, 2)
        row = self.read()
        task, = row["current"]
        self.assertEqual((task["receipts"], task["errors"], task["steps"], row["steps"]), (2, 0, 2, 2))
        self.assertEqual(task["collaborators"], [self.db.get_member(WORKERS[1])["display_name"]])
        self.assertTrue(datetime.fromisoformat(task["lastReceiptAt"]).tzinfo)
        self.assertEqual(task["state"], "等待独立审核")
        self.assertEqual(member_activity(self.host, LEAD)["current"], [])
        self.assertEqual(row["history"], [])
        with patch.object(self.host, "accounted", return_value=False):
            unknown = self.read()
            self.assertIsNone(unknown["steps"])
            self.assertIsNone(unknown["current"][0]["steps"])
        self.host.close()
        self.host = self.f.open("first", 1, organization=self.org, duplicates=True)
        self.assertEqual(self.read(), row)
        self.host.submit_text(DUPLICATES, request_id="second")
        both = self.read()
        self.assertEqual(both["steps"], 4)
        self.assertCountEqual([t["title"] for t in both["current"]], [self.f.objective, DUPLICATES])

    def test_execution_error_and_denied_before_sending(self):
        invoke = execution.invoke

        def fail(iid, run, *args):
            return invoke(iid, dict(run, input={"path": "missing-private-file"}), *args)

        with patch.object(execution, "invoke", fail):
            self.host.submit_text(self.f.objective, request_id="failed")
        row = self.read()
        task, = row["history"]
        self.assertFalse(row["current"])
        self.assertEqual((task["receipts"], task["errors"], task["steps"]), (1, 1, 1))
        self.assertNotIn("missing-private-file", json.dumps(row))
        (self.f.base / "first" / "private-source-0").write_text("changed")
        goal = self.host.submit_text(DUPLICATES, request_id="denied")
        row = self.read()
        denied, = (t for t in row["history"] if t["goalId"] == goal["id"])
        self.assertEqual((denied["receipts"], denied["errors"], denied["steps"]), (0, 0, 0))
        self.assertIsNone(denied["lastReceiptAt"])
        self.assertEqual(row["steps"], 1)

    def test_scoped_experience_and_private_fields(self):
        self.f.submit(self.host, 2)
        db, pid = self.db, self.host.scope["project_id"]
        fact = next(f for f in db.history(self.mid, pid) if f["event_type"] == "receipt")
        exp = db.propose_experience(self.mid, pid, evidence=fact["evidence"], method="private-method",
            applies_to=["test"], conditions="private-note", counterexamples="private-source", outcome="useful")
        self.assertEqual(self.read()["experiences"], {"candidate": 1, "confirmed": 0})
        reviewer = db.create_member("private-name", "private-review")["member_id"]
        db.activate_member(reviewer)
        gid, uid = fact["goal_ref"], fact["unit_ref"]
        assignment = db.assign_task(reviewer, pid, gid, unit_ref=uid, authority_ref="test", scope=("review",))
        target = db.experience_review_target(exp["experience_id"])
        review = db.record_review(assignment["assignment_id"], project_id=pid, goal_ref=gid, unit_ref=uid,
            **target, verdict="accepted", source_ref="independent-review://test/experience",
            evidence=[dict(kind="review", ref="test", sha256=digest(target))])
        db.review_experience(exp["experience_id"], reviewer, decision="confirm", review_fact_id=review["fact_id"])
        row = self.read()
        self.assertEqual(row["experiences"], {"candidate": 0, "confirmed": 1})
        for private in ("private-", "evidence", "lease", "invocation", pid, str(self.f.base), fact["runtime_id"]):
            self.assertNotIn(private, json.dumps(row))
        other = self.f.open("second", 2, organization=self.org)
        self.f.submit(other, 2)
        other_row = member_activity(other, self.mid)
        self.assertEqual(other_row["experiences"], {"candidate": 0, "confirmed": 0})
        self.assertNotIn(gid, json.dumps(other_row))
        self.assertEqual(self.read(), row)

    def test_inconsistent_authority_and_unknown_state(self):
        self.f.submit(self.host, 2)
        wb = self.host.workbench
        gid = self.read()["current"][0]["goalId"]
        self.host.control(gid, "pause")
        self.assertEqual(self.read()["current"][0]["state"], "已暂停")
        meta = wb.meta(gid)
        with patch.object(wb, "meta", return_value=meta):
            meta["status"] = "completed"
            self.assertEqual(self.read()["history"][0]["state"], "完成状态待核对")
            rec = meta["delegation"]["history"][0]
            rec["settled"] = False
            self.assertIsNone(self.read()["steps"])
            rec["lease"]["appointment"]["member_id"] = WORKERS[1]
            with self.assertRaises(Refusal):
                self.read()
            meta["delegation"]["coreScope"]["project_id"] = "other"
            self.assertEqual(self.read()["history"], [])

    def test_missing_registry_never_recreated(self):
        path = self.db.path
        path.rename(self.f.base / "backup")
        with self.assertRaises(Refusal):
            self.read()
        self.assertFalse(path.exists())


class Purpose(TestCase):
    def test_project_role_uses_all_units_and_only_public_titles(self):
        for fields, title, hint in (({}, OBJECTIVE, "校验清单"),
                                    ({"report": "duplicates"}, DUPLICATES, "相同"),
                                    ({"report": "handover"}, HANDOVER, "交接"),
                                    ({"report": "costs"}, COSTS, "成本")):
            plan = dict(inventory=[], objective="private-owner-text", **fields)
            for units, role in (({"file-1", "file-2"}, "核验文件"), ({"index"}, "汇总结果"),
                                ({"file-1", "index"}, "核验文件并汇总结果")):
                actual, job, reason = _purpose(plan, units)
                self.assertEqual((actual, job), (title, role))
                self.assertIn(hint, reason)
                self.assertNotIn("private", reason)
            both = _purpose(plan, {"index", "file-1"})[2]
            for uid in ("file-1", "index"):
                self.assertIn(_purpose(plan, {uid})[2], both)

    def test_unknown_report_cannot_impersonate_inventory(self):
        for plan in ({"report": "private"}, {"report": None}, {"report": []}, {"jobs": []}):
            title, _, reason = _purpose(plan, {"file-1", "index"})
            self.assertIn("待核对", title)
            self.assertNotIn("清单", title + reason)
            self.assertNotIn("private", title + reason)
