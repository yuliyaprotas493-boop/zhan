"""Synthetic quotes and local order records only. Never sign or request approval."""
from contextlib import closing
from decimal import localcontext
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
from unittest import TestCase

from . import review_packet as packet
from .review_costs import rebuild
from .review_sources import COSTS, Mismatch, Sources, checksum, digest, encode


BUDGET = {"最短月数": 2, "最长月数": 8, "总预算元": "53.50"}
A = {"方案": "A", "依据": "演练甲", "一次性元": "0", "每月元": "10.5", "退出元": "0.50"}
B = {"方案": "B", "依据": "演练乙", "一次性元": "20", "每月元": "5.50", "退出元": "0.5"}
FILES = {"预算.json": encode(BUDGET), "1.json": encode(B), "2.json": encode(A)}
BASIS = dict(minMonths=2, maxMonths=8, budgetFen=5350, options=[
    dict(name="A", source="演练甲", upfrontFen=0, monthlyFen=1050, exitFen=50),
    dict(name="B", source="演练乙", upfrontFen=2000, monthlyFen=550, exitFen=50),
])
REPORT = dict(BASIS, schema="zhan.cost-comparison.v1", currency="CNY", options=[
    dict(BASIS["options"][0], firstFen=2150, lastFen=8450, withinThrough=5),
    dict(BASIS["options"][1], firstFen=3150, lastFen=6450, withinThrough=6),
], bands=[
    {"from": 2, "through": 3, "best": ["A"]}, {"from": 4, "through": 4, "best": ["A", "B"]},
    {"from": 5, "through": 6, "best": ["B"]}, {"from": 7, "through": 8, "best": []},
])


class Costs(TestCase):
    def test_budget_endpoint_tie_and_exact_bytes(self):
        with localcontext() as ctx:
            ctx.prec = 2
            expected = (BASIS, packet.pretty(REPORT))
            self.assertEqual(rebuild(FILES), expected)
            with_bom = {name: b"\xef\xbb\xbf" + raw for name, raw in reversed(FILES.items())}
            self.assertEqual(rebuild(with_bom), expected)
            self.assertEqual(rebuild(dict(FILES, **{"1.json": encode(B).ljust(8192)})), expected)

    def test_full_window_constant_zero_and_highest_price(self):
        high = "999999999.99"
        files = {"预算.json": encode(dict(BUDGET, 最短月数=1, 最长月数=120, 总预算元="0"))}
        for i in range(32):
            amount = high if i == 0 else "0.00"
            files[f"{i}.json"] = encode(dict(A, 方案=f"{i:02d}", 一次性元=amount, 每月元=amount, 退出元=amount))
        result = packet.parse(rebuild(files)[1])
        self.assertEqual(result["bands"], [{"from": 1, "through": 120, "best": [f"{i:02d}" for i in range(1, 32)]}])
        self.assertEqual(result["options"][0]["lastFen"], 122 * 99_999_999_999)
        self.assertIsNone(result["options"][0]["withinThrough"])
        self.assertEqual(result["options"][-1]["withinThrough"], 120)
        with self.assertRaises(ValueError):
            rebuild(dict(files, **{"extra.json": encode(A)}))

    def test_single_month(self):
        for month, best in ((4, ["A", "B"]), (7, [])):
            budget = encode(dict(BUDGET, 最短月数=month, 最长月数=month))
            result = packet.parse(rebuild({**FILES, "预算.json": budget})[1])
            self.assertEqual(result["bands"], [{"from": month, "through": month, "best": best}])

    def test_malformed_bytes_names_and_shape(self):
        for raw in (b'\xff', b'\xef\xbb\xbf' * 2 + encode(A), encode(A).ljust(8193), b'[' * 2048, b'[]',
                    encode(dict(A, extra=True)), encode(dict(A, 依据="")), encode(dict(A, 方案="B")),
                    encode(A).replace(b'{', '{"方案":"A",'.encode()), encode(dict(A, 方案="A" * 49)),
                    encode(dict(A, 依据="a" * 121)), encode(A).replace(b'"A"', b'"\\ud800"')):
            with self.assertRaises(ValueError):
                rebuild({**FILES, "2.json": raw})
        for path in ("new.JSON", "sub/q.json", "a\\q.json", ".json", "quote.txt"):
            with self.assertRaises(ValueError):
                rebuild({path: encode(A), "1.json": encode(B), "预算.json": encode(BUDGET)})
        for bad in ({"1.json": encode(B), "预算.json": encode(BUDGET)}, {**FILES, "extra.json": b"{}"},
                    {"1.json": encode(B), "2.json": encode(A), "3.json": encode(BUDGET)}):
            with self.assertRaises(ValueError):
                rebuild(bad)

    def test_normalized_collisions_and_unsafe_labels(self):
        for label in (" 甲", "甲 ", "甲\x00乙", "甲\u2068乙", "甲\u2028乙", "甲\u2029乙", None):
            for field in ("方案", "依据"):
                with self.assertRaises(ValueError):
                    rebuild({**FILES, "2.json": encode({**A, field: label})})
        with self.assertRaises(ValueError):
            rebuild({**FILES, "1.json": encode(dict(A, 方案="Ａ  Straße")),
                     "2.json": encode(dict(B, 方案="a\u3000STRASSE"))})

    def test_numeric_contract(self):
        for bad in (False, 1, 1.0, "1e2", "0.000", "00", "01.00", "-0", "+1", "２", "1.", ".2", "1\n", "1000000000"):
            for field in ("一次性元", "每月元", "退出元", "总预算元"):
                path, row = ("预算.json", BUDGET) if field == "总预算元" else ("2.json", A)
                with self.assertRaises(ValueError):
                    rebuild({**FILES, path: encode({**row, field: bad})})
        for lo, hi in ((0, 4), (2, 121), (10, 5), (True, 2), ("1", 3), (1.0, 2), (1, False)):
            with self.assertRaises(ValueError):
                rebuild({**FILES, "预算.json": encode(dict(BUDGET, 最短月数=lo, 最长月数=hi))})


class Evidence(TestCase):
    """Synthetic authorization records only, without a running project or a reviewer key."""
    def store(self, kind, obj):
        ref = digest([kind, obj])
        (self.work / "records" / ref).write_bytes(encode([kind, obj]))
        return ref

    def bind(self, plan):
        for old in self.orders.iterdir():
            old.unlink()
        self.ref = self.store("plan", plan)
        (self.work / "order.json").write_bytes(encode(self.ref))
        self.claim = self.orders / self.ref
        self.claim.write_bytes(b'"cost-order"')

    def setUp(self):
        root = Path(self.enterContext(TemporaryDirectory()))
        self.project, self.work = root / "project", root / "work"
        self.project.mkdir()
        self.work.mkdir(mode=0o700)
        (self.work / "records").mkdir()
        private = self.work / "private"
        private.mkdir(mode=0o700)
        self.orders = private / "orders"
        self.orders.mkdir(mode=0o700)
        (private / "members" / checksum(b"local")).mkdir(mode=0o700, parents=True)
        (self.work / "authority.json").write_bytes(encode(dict(reviewer={}, rehearsal=True)))
        entries = []
        for name, raw in sorted(FILES.items()):
            (self.project / name).write_bytes(raw)
            desc = dict(path=name, sha256=checksum(raw))
            entries.append(dict(desc, ref=self.store("source", dict(text=encode(desc).decode()))))
        pid = digest(str(self.project))
        self.plan = dict(org_id="local", project_id="p-" + pid[:24], project_root_digest=pid, lanes=1,
                         inventory=entries, index_ref=self.store("source", dict(text='{"index": true}')),
                         objective=COSTS, report="costs", costBasis=BASIS, policy_version=1)
        self.bind(self.plan)
        self.goals = self.work / "goals"
        (self.goals / "g-1234567890").mkdir(parents=True)
        self.ledger = self.goals / ".requests.sqlite3"
        with closing(sqlite3.connect(self.ledger)) as db, db:
            db.execute("CREATE TABLE requests(request, digest, goal)")
            db.execute("INSERT INTO requests VALUES ('cost-order', 'digest', 'g-1234567890')")

    def source(self):
        return Sources(self.work, self.project, None)

    def test_required_claim_and_exactly_one_intent(self):
        self.assertEqual(self.source().registrations(), [("cost-order", "digest", "g-1234567890")])
        self.claim.unlink()
        with self.assertRaises(Mismatch):
            self.source()
        self.claim.write_bytes(b'"other"')
        with self.assertRaises(Mismatch):
            self.source().registrations()
        self.claim.write_bytes(b'"cost-order"')
        conflict = self.orders / ("f" * 64)
        conflict.write_bytes(b'"other"')
        with self.assertRaises(Mismatch):
            self.source()
        conflict.unlink()
        orphan = self.goals / "g-9876543210"
        orphan.mkdir()
        with self.assertRaises(Mismatch):
            self.source().registrations()
        orphan.rmdir()
        with closing(sqlite3.connect(self.ledger)) as db, db:
            db.execute("INSERT INTO requests VALUES ('other', 'digest', 'g-9876543210')")
        with self.assertRaises(Mismatch):
            self.source().registrations()

    def test_no_other_options_or_basis_drift(self):
        for patch in ({"objective": "其他"}, {"report": "duplicates"}, {"handover_ref": self.ref},
                      {"duplicates_ref": self.ref}, {"costBasis": dict(BASIS, minMonths=2.0)},
                      {"costBasis": dict(BASIS, options=BASIS["options"][::-1])},
                      {"costBasis": dict(BASIS, budgetFen=5351)}):
            self.bind(dict(self.plan, **patch))
            with self.assertRaises(Mismatch):
                self.source().recompute()
        self.bind(self.plan)
        (self.project / "1.json").write_bytes(encode(A))
        with self.assertRaises(Mismatch):
            self.source().recompute()

    def test_exact_summary_and_pinned_input_order(self):
        s = self.source()
        s.recompute()
        name, raw, rows, method = packet.expected(s, self.plan, "index")
        self.assertEqual((name, raw, method), ("COSTS.json", packet.pretty(REPORT), "costs.python-integer-window.v1"))
        self.assertEqual(rows, [dict(ref=i["ref"], sha256=i["sha256"], size=len(FILES[i["path"]])) for i in s.items])
        self.assertEqual(packet.expected(s, self.plan, "file-1"),
                         ("results/1.json", encode(checksum(FILES["1.json"])), rows[:1], "inventory.python-hashlib.v1"))
        fields = dict(inputs=rows, method=method, output_sha256=checksum(raw))
        ref = self.store("inventory-check", fields)
        self.assertEqual(packet.checked_record(s, ref, name, **fields), fields)
        for changed in (dict(fields, byteProof=[]), dict(fields, inputs=rows[::-1]), dict(fields, method="other")):
            with self.assertRaises(Mismatch):
                packet.checked_record(s, self.store("inventory-check", changed), name, **fields)

    def test_no_supplement_or_return(self):
        s = self.source()
        for req in ({"supplement": {}}, {"supplement": None}):
            with self.assertRaises(Mismatch):
                packet.check_versions(s, self.work, set(), None, [(self.ref, req, True, "汇总")], None)
        (self.work / (self.ref + ".return.sig")).touch()
        with self.assertRaises(Mismatch):
            packet.check_versions(s, self.work, set(), None, [(self.ref, {}, True, "汇总")], None)
        (self.work / "private" / ("returned-" + self.ref + ".json")).touch()
        with self.assertRaises(Mismatch):
            self.source()

    def test_summary_contract_rejects_old_clause(self):
        # Contract fixture only. No result, invocation, signature or approval is published.
        s = self.source()
        s.recompute()
        name, value, _, _ = packet.expected(s, self.plan, "index")
        gid = "g-1234567890"
        key = dict(org_id=s.scope["org_id"], project_id=s.scope["project_id"], goal_id=gid,
                   revision=1, unit_id="index", attempt_id="test", invocation_id="test")
        path = f"work/{gid}/{name}"
        run = dict(capabilityId="fn.fs.write", outputs=[path],
                   input=dict(path=path, plan_ref=self.ref, plan_hash=digest(self.plan)))
        unit = dict(id="index", run=run, capability="fn.fs.write", produces=[name])
        meta = dict(proposal=dict(units=[unit]), delegation=dict(plan="fixture"))
        deps = [[f"work/{gid}/results/{i}.json", checksum(encode(item["sha256"]))]
                for i, item in enumerate(s.items, 1)]
        ticket = dict({k: v for k, v in key.items() if k not in ("org_id", "project_id")},
                      inputs=deps, capability="fn.fs.write", outputs=[path], station="test", station_generation=1,
                      group="test", run_digest=packet.stage_digest(run), plan_digest="fixture")
        appointment = dict(ticket=ticket, member_id="test", appointment_id="test")
        lease = dict(appointment=appointment, lease_id=digest([key, "test"]))
        row = dict(ticket, _key=key, member_id="test", appointment_id="test", lease=lease, lease_id=lease["lease_id"])
        job = dict(op="index", sources=[self.plan["index_ref"]], output=name, expected_sha256=checksum(value))
        contract = dict(key=key, scope={k: key[k] for k in ("org_id", "project_id", "goal_id", "revision")},
                        capability="fn.fs.write", operation="index", materials=job["sources"], dependencies=deps,
                        plan_ref=self.ref, plan_hash=digest(self.plan), plan_digest="fixture", outputs=[path],
                        run_digest=packet.stage_digest(run), strategy="project." + digest([s.scope, job]),
                        expected_sha256=checksum(packet.pretty(REPORT)), checks={"content": ["sha256"]},
                        policy_version=1, review_required=True, can_correct=False, corrected=False,
                        rework_of=None, experience=None, max_chars=32768)
        clause = dict(text="按预算逐月核对一次性费用、月费与退出费之和，保留超支和并列结果。", constraints=[])
        contract.update(clauses={"content": clause})
        row["bundle"] = dict(contract_ref=self.store("contract", contract))
        self.assertEqual(packet.check_contract(s, meta, row, self.ref, name, value), contract)
        row["bundle"] = dict(contract_ref=self.store("contract", dict(contract, clauses=packet.CLAUSES)))
        with self.assertRaises(Mismatch):
            packet.check_contract(s, meta, row, self.ref, name, value)


class Rehearsal(TestCase):
    def test_real_order_unsigned_and_stopped_at_file_review(self):
        from contextlib import redirect_stdout
        from io import StringIO
        import os
        from unittest.mock import patch
        from stage_e.local_project import open_project, _publish

        root = Path(self.enterContext(TemporaryDirectory()))
        self.enterContext(patch.dict(os.environ, GENAI_SPANS_DB=str(root / "spans.db"),
                                     CONSOLE_DATA_DIR=str(root / "data"),
                                     STAGE_E_MODEL_ALLOW_PAID="0", STAGE_E_MODEL_ROUTE_FILE=""))
        work, project = root / "workspace", root / "quotes"
        project.mkdir()
        for name, raw in FILES.items():
            (project / name).write_bytes(raw)
        docs = Path(__file__).resolve().parents[2] / "docs"
        public = packet.parse((docs / "batch3/round6/evidence/review/reviewer6.json").read_bytes())
        with closing(open_project(work, project, COSTS, compare_costs=True)) as host:
            host.trusted_reviewer = public
            host.approved_objective = COSTS
            _publish(work / "authority.json", dict(reviewer=public, rehearsal=True))
            view = host.submit_text(COSTS, request_id="cost-rehearsal")
            self.assertEqual(view["status"], "running")
            self.assertEqual(host.advance(view["id"])["status"], "awaiting_review")
        result = packet.packet(work, project)
        self.assertTrue(result["rehearsal"])
        goal, = result["goals"]
        self.assertEqual((goal["report"], goal["summary"]), ("方案成本比较", "尚未生成"))
        self.assertEqual(len(goal["units"]), 3)
        self.assertTrue(all(u["versions"][0]["signature"] == "未签署" for u in goal["units"]))
        args = ["--workspace", str(work), "--project", str(project)]
        with redirect_stdout(StringIO()) as out:
            self.assertEqual(packet.main(args), 0)
        self.assertIn("方案成本比较 · 汇总尚未生成", out.getvalue())
        (project / "预算.json").write_bytes(encode(dict(BUDGET, 总预算元="50")))
        with redirect_stdout(StringIO()) as out:
            self.assertEqual(packet.main(args), 2)
        self.assertNotIn("演练甲", out.getvalue())
        self.assertNotIn(str(root), out.getvalue())
