"""Temporary, unsigned local orders and synthetic value checks. No approvals."""
from contextlib import closing, ExitStack
from copy import deepcopy
import os
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch

from batch2_protocol import Refusal
from verification.review_costs import rebuild
from verification.review_sources import checksum, encode, parse
from . import decision_costs as dc
from .project_intent import COSTS

GID = "g-123456789a"
CAP = "c" * 64
ORIGINAL = "请帮我比较这些方案的总成本！"
FILES = {
    "预算.json": encode({"最短月数": 2, "最长月数": 10, "总预算元": "50.50"}),
    "b.json": encode({"方案": "B", "依据": "演练乙", "一次性元": "20", "每月元": "5", "退出元": "0.5"}),
    "a.json": encode({"方案": "A", "依据": "演练甲", "一次性元": "0", "每月元": "10", "退出元": "0.50"}),
}


class Journal(TestCase):
    def setUp(self):
        self.raw = rebuild(FILES)[1]
        self.tie = dc._project(GID, CAP, ORIGINAL, 4, self.raw)

    def test_sorted_monthly_tie_budget_and_outside_window(self):
        self.assertEqual(self.tie, dict(goalId=GID, capsule=CAP, original=ORIGINAL, months=4, budgetFen=5050,
                                        artifactSha256=checksum(self.raw), options=[
                                            dict(name="A", source="演练甲", totalFen=4050),
                                            dict(name="B", source="演练乙", totalFen=4050)], best=["A", "B"]))
        for month, best, names in ((2, ["A"], "AB"), (6, ["B"], "BA"), (7, [], "BA"), (10, [], "BA")):
            result = dc._project(GID, CAP, ORIGINAL, month, self.raw)
            self.assertIsNone(dc.check_snapshot(result))
            self.assertEqual(result["best"], best)
            self.assertEqual([o["name"] for o in result["options"]], list(names))
        for month in (1, 11, 4.0):
            with self.assertRaises(ValueError):
                dc._project(GID, CAP, ORIGINAL, month, self.raw)

    def test_replay_rejects_extra_fields_wrong_types_and_inconsistent_choices(self):
        for change in (dict(goalId="../other"), dict(capsule=""), dict(artifactSha256=1), dict(extra=True),
                       dict(months=True), dict(months=0), dict(months=121), dict(months=1.0), dict(original=""),
                       dict(options=[]), dict(options={}), dict(budgetFen=100_000_000_000), dict(budgetFen=False),
                       dict(budgetFen=4049), dict(best=[]), dict(best=["A"]), dict(best=["B", "A"]),
                       dict(options=self.tie["options"][::-1]), dict(options=self.tie["options"] * 17)):
            with self.subTest(change=list(change)), self.assertRaises(ValueError):
                dc.check_snapshot(dict(self.tie, **change))
        for change in (dict(name="Ａ"), dict(name="A"), dict(name=" B"), dict(name="a"*49), dict(name="\u202e"),
                       dict(source="a"*121), dict(source=""), dict(source=1), dict(source="甲\u2028乙"),
                       dict(totalFen=True), dict(totalFen=1.0), dict(totalFen=-1), dict(extra=1),
                       dict(totalFen=600_000_000_000)):
            obj = deepcopy(self.tie)
            obj["options"][1].update(change)
            with self.assertRaises(ValueError):
                dc.check_snapshot(obj)
        for bad in (None, {}, [], False, {"goalId": GID}):
            with self.assertRaises(ValueError):
                dc.check_snapshot(bad)

    def test_authority_and_parameters_before_any_access(self):
        host = SimpleNamespace()
        with self.assertRaises(Refusal):
            dc.snapshot(host, GID, CAP, 1)
        for args in (("../", CAP, 3), (GID, "0", 1), (GID, CAP, True), (GID, CAP, 2.0), (GID, CAP, 121)):
            with self.assertRaises(ValueError):
                dc.snapshot(host, *args)


class LiveReads(TestCase):
    def setUp(self):
        root = self.enterContext(TemporaryDirectory())
        self.path = Path(root) / "local.sqlite"

    def test_live_wal_uncheckpointed_and_change_during_read(self):
        db = self.enterContext(closing(sqlite3.connect(self.path, isolation_level=None)))
        db.execute("PRAGMA journal_mode=WAL")
        db.execute("CREATE TABLE items(value)")
        db.execute("INSERT INTO items VALUES (1)")
        with dc._reader(self.path) as reader:
            self.assertEqual(reader.execute("SELECT value FROM items").fetchall(), [(1,)])
            self.assertEqual(reader.execute("PRAGMA query_only").fetchone(), (1,))
            with self.assertRaises(sqlite3.OperationalError):
                reader.execute("DELETE FROM items")
        with self.assertRaises(ValueError):
            with dc._reader(self.path) as reader:
                self.assertEqual(reader.execute("SELECT count(*) FROM items").fetchone(), (1,))
                db.execute("INSERT INTO items VALUES (2)")
        with dc._reader(self.path) as reader:
            self.assertEqual(reader.execute("SELECT count(*) FROM items").fetchone(), (2,))

    def test_closed_wal_does_not_create_files(self):
        with closing(sqlite3.connect(self.path)) as db:
            db.execute("PRAGMA journal_mode=WAL")
            db.execute("CREATE TABLE items(value)")
        before = {p.name: p.read_bytes() for p in self.path.parent.iterdir()}
        with dc._reader(self.path) as reader:
            self.assertEqual(reader.execute("SELECT count(*) FROM items").fetchone(), (0,))
        self.assertEqual(before, {p.name: p.read_bytes() for p in self.path.parent.iterdir()})


class UnsignedOrder(TestCase):
    def setUp(self):
        from .local_project import open_project, _publish
        from .office import bind_discussions
        root = Path(self.enterContext(TemporaryDirectory()))
        self.enterContext(patch.dict(os.environ, GENAI_SPANS_DB=str(root / "spans.db"),
                                     CONSOLE_DATA_DIR=str(root / "data"),
                                     STAGE_E_MODEL_ALLOW_PAID="0", STAGE_E_MODEL_ROUTE_FILE=""))
        self.work, self.project = root / "workspace", root / "quotes"
        self.project.mkdir()
        for name, raw in FILES.items():
            (self.project / name).write_bytes(raw)
        docs = Path(__file__).resolve().parents[2] / "docs"
        key = parse((docs / "batch3/round6/evidence/review/reviewer6.json").read_bytes())
        host = self.host = self.enterContext(closing(open_project(self.work, self.project, COSTS,
                                                          compare_costs=True, organization=root / "organization")))
        host.trusted_reviewer = key
        host.rehearsal = True
        host.approved_objective = COSTS
        auth = dict(reviewer=key, rehearsal=True, deliberations=host.scope)
        _publish(self.work / "authority.json", auth)
        bind_discussions(host, auth, create=True)
        self.gid = host.submit_text(COSTS, request_id="trace-rehearsal")["id"]
        self.assertEqual(host.advance(self.gid)["status"], "awaiting_review")
        self.folder = host.workbench.gdir(self.gid)
        self.meta = host.workbench.meta(self.gid)
        self.cap = self.meta["capsule"]["integrity"]

    def test_live_packet_reads_current_data_without_publishing(self):
        from verification.review_packet import _packet
        def state():
            return {p: (p.stat().st_mtime_ns, p.stat().st_ctime_ns) for p in self.work.parent.rglob("*")
                    if not p.name.endswith("-shm")}
        before = state()
        with ExitStack() as stack:
            live = dc._Live(self.host, stack)
            goal, = _packet(live)["goals"]
            self.assertEqual(goal["summary"], "尚未生成")
            self.assertTrue(all(u["versions"][0]["signature"] == "未签署" for u in goal["units"]))
            dc._settled(live, self.meta)
        self.assertEqual(state(), before)
        self.assertFalse((self.folder / "acceptance.json").exists())
        (self.project / "a.json").write_bytes(b"{}")
        with ExitStack() as stack, self.assertRaises(ValueError):
            _packet(dc._Live(self.host, stack))

    def test_missing_or_counterfeit_pass_cannot_promote_unsigned_files(self):
        report = self.folder / "verification-report.json"
        with patch.object(self.host, "review", side_effect=AssertionError("must not publish a request")):
            with self.assertRaises(ValueError):
                dc.snapshot(self.host, self.gid, self.cap, 4)
            self.assertFalse(report.exists())
            report.write_bytes(encode(dict(verdict="PASS", task_passed=True, integrity_passed=True,
                                            verifiedCapsule=self.cap, ownerRequested=True)))
            with self.assertRaises(ValueError):
                dc.snapshot(self.host, self.gid, self.cap, 4)
        self.assertFalse((self.folder / "acceptance.json").exists())
        with self.assertRaises(ValueError):
            dc.snapshot(self.host, GID, self.cap, 4)
        (self.work / "DELIBERATIONS_REVOKED").touch()
        with self.assertRaises(Refusal):
            dc.snapshot(self.host, self.gid, self.cap, 4)


class Report(TestCase):
    """Test only the report consistency gate, not an issued review or a delivery."""
    def setUp(self):
        from .handoff import cost_facts
        from .continuity.verify import REPORT_SCHEMA, TARGET_MEMORY_BYTES, check_budget
        self.host = SimpleNamespace(workbench=SimpleNamespace())
        self.folder = Path("case")
        self.c = dict(integrity=CAP, seq=1, created_at=1,
                      budget=dict(cap_micros=0, spent_micros=0, held_micros=0, extra_paid_api=False))
        self.meta = dict(receipts={"index": dict(capabilityId="fn.fs.write", sandbox="local")})
        self.chain = dict(ok=True, capsules=1, archived=0, ledger_entries=1, problems=[])
        self.report = dict(schema=REPORT_SCHEMA, ownerRequested=True, verifiedCapsule=CAP, generated_at=2,
                           task_passed=True, integrity_passed=True, failing=[], verdict="PASS",
                           overall="task_and_integrity_passed", capsule=dict(seq=1, integrity=CAP),
                           taskVerdict=dict(passed=True, status="completed", reasons=[]),
                           integrityVerdict=dict(passed=True, sourceVerdict="PASS", failing=[]),
                           workbench=dict(runtimeReceipts=1, cost=cost_facts(self.meta), extraPaidSpendUsd=0,
                                          sandboxes=["local"], totalUnitDurationMs=0, maxUnitPeakTreeRssKb=0,
                                          sandboxedReceipts=0))
        measurements = dict(peak_tree_rss_bytes=10, peak_tree_processes=1)
        command = ["python", "-I", "-B", "-c", "import json,sys;json.load(open(sys.argv[1]))",
                   str(self.folder / "kernel-plan.json")]
        self.report["runs"] = [dict(name="state-readable", timed_out=False, exit_code=0, argv=command,
                                    wall_ms=1, **measurements)]
        self.report["checks"] = [
            dict(name="capsule_chain_integrity", status="pass", **self.chain),
            dict(name="capsule_no_secrets", status="pass", hits=[]),
            dict(name="command:state-readable", status="pass", timed_out=False, exit_code=0, expect_exit=0),
            dict(name="resources", status="pass", problems=[], total_wall_ms=1,
                 memory_target_bytes=TARGET_MEMORY_BYTES, **measurements),
            dict(name="authorization_boundary", status="pass", violations=[]),
            dict(check_budget(self.c["budget"]), name="budget"),
        ]

    def check(self, **updates):
        dc._report(self.host, self.folder, dict(self.report, **updates), self.meta, self.c, self.chain)

    def test_reject_stale_incomplete_and_conflicting_pass(self):
        self.check()
        for updates in (dict(automaticDeliveryCheck=True), dict(ownerRequested=False), dict(generated_at=0),
                        dict(verifiedCapsule="0"*64), dict(capsule=dict(seq=2, integrity=CAP)),
                        dict(taskVerdict=dict(passed=1, status="completed", reasons=[])),
                        dict(checks=[]), dict(failing=["resources"]), dict(overall="incomplete"),
                        dict(task_passed=False), dict(workbench=dict(self.report["workbench"], runtimeReceipts=2))):
            with self.assertRaises(ValueError):
                self.check(**updates)
        self.report["checks"][4]["violations"] = ["changed"]
        with self.assertRaises(ValueError):
            self.check()

    def test_automatic_requires_service_and_current_seal(self):
        del self.report["ownerRequested"]
        self.report["automaticDeliveryCheck"] = True
        with self.assertRaises(ValueError):
            self.check()
        self.host.auto_flow = SimpleNamespace()
        self.check()
        self.report["checks"][4]["mode"] = "linux-trial-v1"
        with self.assertRaises(ValueError):
            self.check()
        for match, intact in ((False, True), (True, False), (False, False)):
            self.host.workbench.trial = SimpleNamespace(matches=lambda report: match, intact=lambda: intact)
            with self.assertRaises(ValueError):
                self.check()
        self.host.workbench.trial = SimpleNamespace(matches=lambda report: True, intact=lambda: True)
        self.check()
