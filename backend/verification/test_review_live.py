"""Real disposable V9 orders. Existing public rehearsal identity only. Stop at review."""
from contextlib import closing
import os
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from stage_e.local_project import _publish, open_project
from stage_e.request_identity import command
from . import review_live as live
from .review_packet import packet
from .review_sources import COSTS, DUPLICATES, HANDOVER, INVENTORY, Mismatch, checksum, encode, parse
from .test_review_costs import FILES


class Live(TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.enterContext(patch.dict(os.environ, GENAI_SPANS_DB=str(self.root / "spans.db"),
            CONSOLE_DATA_DIR=str(self.root / "data"), STAGE_E_MODEL_ALLOW_PAID="0", STAGE_E_MODEL_ROUTE_FILE=""))
        self.work, self.project = self.root / "w", self.root / "p"
        self.project.mkdir()
        self.budget = self.work / "private/budget-ledger.sqlite3"

    def start(self, objective=INVENTORY, *, shared=False, dual=False):
        self.org = self.root / "org" if shared else None
        files = FILES if objective == COSTS else {"甲.txt": b"x", "乙.txt": b"x"}
        for name, raw in files.items():
            (self.project / name).write_bytes(raw)
        base = COSTS if objective == COSTS else INVENTORY
        host = self.host = self.enterContext(closing(open_project(self.work, self.project, base,
            duplicates=dual or objective == HANDOVER, handover_check=objective == HANDOVER,
            compare_costs=objective == COSTS, organization=self.org)))
        docs = Path(__file__).resolve().parents[2] / "docs"
        host.trusted_reviewer = parse((docs / "batch3/round8/evidence/review/r8reviewer.json").read_bytes())
        host.rehearsal = True
        host.approved_objective = base
        _publish(self.work / "authority.json", dict(rehearsal=True, reviewer=host.trusted_reviewer))
        view = host.submit_text(objective, request_id="first")
        self.gid = view["id"]
        self.meta = host.workbench.gdir(self.gid) / "meta.json"
        if objective in (HANDOVER, COSTS):
            self.assertEqual(view["status"], "running")
            self.reject()
            view = host.advance(self.gid)
        self.assertEqual(view["status"], "awaiting_review")
        if dual:
            self.assertEqual(host.submit_text(DUPLICATES, request_id="second")["status"], "awaiting_review")

    def check(self):
        return live.live_packet(self.work, self.project, self.org)

    def reject(self):
        with self.assertRaises(Mismatch):
            self.check()

    def test_live_wal_two_orders_shared_registry_and_offline_parity(self):
        self.start(dual=True, shared=True)
        self.assertGreater(self.budget.with_suffix(".sqlite3-wal").stat().st_size, 0)
        registry = self.host.ports["C"].target.registry_path(self.host.scope["org_id"])
        with closing(sqlite3.connect(registry)) as active:
            active.execute("SELECT count(*) FROM members").fetchall()
            with self.assertRaises(Mismatch):
                packet(self.work, self.project, self.org)
            self.check()

        def snapshot():
            return {p: live._stamp(p) for p in self.root.rglob("*") if not p.name.endswith("-shm")}

        before = snapshot()
        result = self.check()
        self.assertEqual(before, snapshot())
        self.assertEqual(result.pop("scope"), self.host.scope)
        auth = result.pop("authorization")
        self.assertEqual(set(auth["objectives"].values()), {INVENTORY, DUPLICATES})
        self.assertEqual(auth["inventory"], [dict(path=p.name, sha256=checksum(p.read_bytes()))
                                               for p in sorted(self.project.iterdir())])
        budget = result.pop("settlement")
        self.assertEqual(budget["settled"], budget["steps"])
        self.assertEqual(budget["steps"], 4)
        self.assertEqual(budget["unknown"] + budget["conflicts"] + budget["tokens"], 0)
        self.assertEqual({(e["goal"], e["unit"], e["receipt"]) for e in budget["entries"]},
            {(g["goal"], u["unit"], u["receipt"]) for g in result["goals"] for u in g["units"]})
        self.host.close()
        self.assertEqual(result, packet(self.work, self.project, self.org))
        self.assertEqual(self.check()["settlement"], budget)

    def test_handover_before_review_and_busy_or_paused_goal(self):
        self.start(HANDOVER)
        with command(self.host.workbench, self.gid):
            self.reject()
        goal, = self.check()["goals"]
        self.assertEqual((goal["report"], goal["summary"]), ("交接核对", "尚未生成"))
        self.assertEqual(goal["matchingFileNumbers"], [[1, 2]])
        self.host.control(self.gid, "pause")
        self.reject()

    def test_quotes_original_receipts_and_withdrawal(self):
        self.start(COSTS, shared=True)
        self.assertEqual(self.check()["settlement"]["steps"], len(FILES))
        path = next((self.work / "private/units").glob("*/runtime/receipts/*.json"))
        raw = path.read_bytes()
        path.write_bytes(raw + b" ")
        self.reject()
        path.write_bytes(raw)
        self.check()
        (self.work / "REVOKED").touch()
        self.reject()

    def test_material_change_before_and_during_read(self):
        self.start()
        extra = self.project / "未授权"
        extra.touch()
        self.reject()
        extra.unlink()
        self.check()
        original = live._settlement

        def change(s):
            result = original(s)
            (self.project / "甲.txt").write_bytes(b"changed")
            return result

        with patch.object(live, "_settlement", change):
            self.reject()
        self.reject()

    def test_unsupported_order_and_unresolved_meta(self):
        self.start()
        raw = self.meta.read_bytes()
        for target, key, value in (("delegation", "settlementPending", True),
                                   ("row", "reservationPending", True), ("row", "appointmentPending", True),
                                   ("row", "phase", "unknown"), ("row", "settled", False)):
            meta = parse(raw)
            data = meta["delegation"]
            (data if target == "delegation" else data["history"][0])[key] = value
            self.meta.write_bytes(encode(meta))
            self.reject()
        self.meta.write_bytes(raw)
        auth = self.work / "authority.json"
        initial = parse(auth.read_bytes())
        for change in (dict(rehearsal=False), dict(development={})):
            auth.write_bytes(encode(dict(initial, **change)))
            self.reject()

    def test_settlement_and_bindings_are_checked_against_active_wal(self):
        self.start()
        self.check()
        with closing(sqlite3.connect(self.budget)) as db:
            db.execute("PRAGMA wal_checkpoint(TRUNCATE)")
            for table, condition in (("leases", "pending=1"), ("leases", "conflict='x'"),
                    ("leases", "status='unknown'"), ("leases", "dispatch_state='dispatched'"),
                    ("leases", "payload_hash=''"), ("port_bindings", "epoch=2"),
                    ("resource_scope", "scope_hash=''"), ("resource_lines", "actual=NULL"),
                    ("totals", "unknown_usage=1")):
                with self.subTest(condition=condition):
                    saved = db.execute("SELECT " + condition.split("=")[0] + " FROM " + table +
                                       " WHERE rowid=1").fetchone()
                    with db:
                        db.execute("UPDATE " + table + " SET " + condition + " WHERE rowid=1")
                    self.reject()
                    with db:
                        db.execute("UPDATE " + table + " SET " + condition.split("=")[0] + "=? WHERE rowid=1", saved)
            self.check()
            with db:
                db.execute("DELETE FROM port_bindings WHERE rowid=1")
            self.reject()

    def test_ledger_commit_during_read(self):
        self.start()
        original = live._settlement

        def concurrent(s):
            with closing(sqlite3.connect(self.budget)) as db, db:
                db.execute("UPDATE leases SET pending=1")
            return original(s)

        with patch.object(live, "_settlement", concurrent):
            self.reject()

    def test_unbound_member_and_missing_context_never_create_a_database(self):
        self.start()
        self.check()
        registry = self.host.ports["C"].target.registry_path(self.host.scope["org_id"])
        with closing(sqlite3.connect(registry)) as conn:
            with conn:
                conn.execute("UPDATE lease_versions SET revision=2")
            self.reject()
            with conn:
                conn.execute("UPDATE lease_versions SET revision=1")
            self.check()
        context = self.work / "private/context-index.sqlite"
        context.rename(context.with_suffix(".saved"))
        self.reject()
        self.assertFalse(context.exists())

    def test_missing_registration_or_unsafe_journal(self):
        self.start()
        db = self.work / "goals/.requests.sqlite3"
        for extension in ("-wal", "-journal", "-shm"):
            side = db.with_name(db.name + extension)
            side.touch()
            self.reject()
            side.unlink()
        self.check()
        with closing(sqlite3.connect(db)) as conn, conn:
            conn.execute("DELETE FROM requests")
        self.reject()
