"""Temporary Rust projects only. Ephemeral test credentials never leave this process."""
import os
from pathlib import Path
import sqlite3
import subprocess
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from stage_e import execution, work_order
from stage_e.change_set import compile_changes, patches
from stage_e.development import Development
from stage_e.local_project import _publish, open_project
from stage_e.office import bind_discussions, bind_office
from stage_e.request_identity import command
from .review_sources import checksum, digest, encode, parse
from .review_delivery import _write_history, delivery_wave


def identity(name, key):
    return dict(member=name, instance=name + "-instance", family=name + "-test",
                public_key=key.public_key().public_bytes_raw().hex())


class TestDelivery(TestCase):
    def setUp(self):
        base = Path(self.enterContext(TemporaryDirectory()))
        self.enterContext(patch.dict(os.environ, GENAI_SPANS_DB=str(base / "test.sqlite3"),
                                     STAGE_E_MODEL_ALLOW_PAID="0", STAGE_E_MODEL_ROUTE_FILE=""))
        self.work, self.src = base / "work", base / "samples"
        self.src.mkdir()
        for name in ("demo.txt", "示例.txt"):
            (self.src / name).write_bytes(b"before\n")
        self.author, self.key = Ed25519PrivateKey.generate(), Ed25519PrivateKey.generate()
        self.trust = identity("reviewer", self.key)
        config = work_order.configuration(identity("writer", self.author), self.trust, 2)
        h = self.host = open_project(self.work, self.src, work_order.OBJECTIVE,
                                     organization=base / "organization", development=config)
        self.addCleanup(h.close)
        h.trusted_reviewer, h.rehearsal, h.approved_objective = self.trust, False, None
        auth = dict(reviewer=self.trust, manageSeats=h.scope, deliberations=h.scope, rehearsal=False,
                    development=dict(scope=h.scope, policy=config))
        _publish(self.work / "authority.json", auth)
        bind_office(h, auth)
        bind_discussions(h, auth, create=True)
        self.manager = Development(h, auth, None, create=True)
        self.manager.queue.publish = lambda event: None
        self.inbox = h.root / "review-requests"

    def fixture(self, number=1, *, status="awaiting_review"):
        h, q = self.host, self.manager.queue
        gid = h.submit_text(f"更新 {number} 个文本。", request_id=f"fixture-{number}")["id"]
        q._step(gid)
        order = q._ticket(self.manager.mandate(gid), 1)
        names = sorted(order["sources"])[:number]
        edits = [dict(path=name, old="before", new="after") for name in names]
        items = self.manager.base["inventory"]
        jobs = compile_changes(self.src, items, edits)
        diff = patches(self.src, items, jobs)["forward"]
        tested = {name: b"after\n" for name in names}
        outputs = {"candidate/" + name: checksum(value) for name, value in tested.items()}
        notes = dict(understanding="更新文本", rationale="测试", acceptance=["与指定字节一致"])
        statement = work_order.statement(order, notes, digest(edits), outputs, diff)
        entry = dict(mandate=order["mandate"], round=1, result=dict(notes, edits=edits),
                     signature=self.author.sign(encode(statement)).hex())
        _publish(h.root / "engineering-requests" / (digest(order) + ".candidate"), entry)
        q._step(gid)
        stage = h.workbench.gdir(gid)
        rid = parse((stage / "trial-1.json").read_bytes())
        inbox = h.root / "trial-requests"
        raw = (inbox / (rid + ".json")).read_bytes()
        proof = dict(requestOriginal=raw.decode(), requestSHA256=rid, methods=["测试夹具"],
                     rawLogs={"test": "fixture"}, reason="测试", decision="pass")
        record = dict(request=rid, decision="pass", reason="测试", evidence=digest(proof))
        decision = dict(record=record, signature=self.key.sign(encode(record)).hex())
        _publish(inbox / (rid + ".evidence"), proof)
        _publish(inbox / (rid + ".decision"), decision)
        q._step(gid)
        h.advance(gid)
        self.assertEqual(h.workbench.meta(gid)["status"], status)
        return self.work, gid, raw, decision, self.trust, tested

    def wave(self, args):
        with command(self.host.workbench, args[1]):
            return delivery_wave(*args)

    def attach(self, wave):
        for ref, raw in wave.items():
            self.assertEqual(checksum(raw), ref)
            self.assertEqual((self.inbox / (ref + ".json")).read_bytes(), raw)
            (self.inbox / (ref + ".sig")).write_bytes(self.key.sign(raw))

    def test_one(self):
        args = self.fixture()
        wave, final = self.wave(args)
        self.assertTrue(final)
        self.assertEqual(len(wave), 1)
        self.attach(wave)
        self.assertEqual(self.wave(args), ({}, True))
        self.host.advance(args[1])
        self.assertEqual(self.wave(args), ({}, True))

    def test_shared_project_and_history(self):
        first, second = self.fixture(1), self.fixture(2)
        prior = self.wave(first)
        initial, final = self.wave(second)
        self.assertEqual((len(initial), final), (2, False))
        self.assertTrue(prior[0].keys().isdisjoint(initial))
        left, right = initial
        self.attach({left: initial[left]})
        self.assertEqual(self.wave(second), ({right: initial[right]}, False))
        self.attach({right: initial[right]})
        self.host.advance(second[1])
        summary, final = self.wave(second)
        self.assertEqual((len(summary), final), (1, False))
        self.assertEqual(parse(next(iter(summary.values())))["check"]["key"]["unit_id"], "index")
        self.attach(summary)
        self.host.advance(second[1])
        renewed, final = self.wave(second)
        self.assertEqual((len(renewed), final), (2, True))
        self.assertTrue(renewed.keys().isdisjoint(initial))
        sig = self.inbox / (left + ".sig")
        original = sig.read_bytes()
        sig.write_bytes(bytes(64))
        with self.assertRaises(ValueError):
            self.wave(second)
        sig.write_bytes(original)
        self.attach(renewed)
        self.host.advance(second[1])
        self.assertEqual(self.wave(second), ({}, True))
        self.assertEqual(self.wave(first), prior)
        with sqlite3.connect(self.host.root / "budget-ledger.sqlite3") as db:
            db.execute("UPDATE leases SET pending=1 WHERE goal_id=?", (second[1],))
        db.close()
        with self.assertRaises(ValueError):
            self.wave(first)

    def denied_fixture(self):
        run = subprocess.run

        def deny(args, *a, **kw):
            if list(args[:2]) == [str(execution.RUNTIME_BIN), "invoke"]:
                args = [*args, "--max-concurrent", "0"]
            return run(args, *a, **kw)

        with patch.object(subprocess, "run", deny):
            return self.fixture(1, status="blocked")

    def test_zero_step_sibling(self):
        denied = self.denied_fixture()
        with self.assertRaises(ValueError):
            self.wave(denied)
        other = self.fixture(2)
        wave, final = self.wave(other)
        self.assertEqual((len(wave), final), (2, False))
        meta = self.host.workbench.meta(denied[1])
        rec, = meta["delegation"]["history"]
        receipt = self.host.resolve(rec["receiver"]["refusalReceipt"])
        root = self.host.folder(receipt["key"]) / "runtime"
        started = root / "started" / rec["invocation_id"]
        started.touch()
        with self.assertRaises(ValueError):
            self.wave(other)
        started.unlink()
        with sqlite3.connect(self.manager.registry.path) as db:
            db.execute("UPDATE leases SET state='active' WHERE goal_ref=?", (denied[1],))
        with self.assertRaises(ValueError):
            self.wave(other)
        with db:
            db.execute("UPDATE leases SET state='returned' WHERE goal_ref=?", (denied[1],))
        db.close()
        with sqlite3.connect(self.host.root / "budget-ledger.sqlite3") as db:
            db.execute("UPDATE resource_lines SET actual=1 WHERE actual=0")
        with self.assertRaises(ValueError):
            self.wave(other)
        with db:
            db.execute("UPDATE resource_lines SET actual=0 WHERE lease_id IN "
                       "(SELECT lease_id FROM leases WHERE goal_id=?)", (denied[1],))
        db.close()
        self.assertEqual(self.wave(other), (wave, final))
        proof = self.work / "records" / receipt["raw"]["refusal_ref"]
        proof.write_bytes(proof.read_bytes() + b" ")
        with self.assertRaises(ValueError):
            self.wave(other)

    def test_tampering(self):
        args = self.fixture()
        rid, = self.wave(args)[0]
        with self.assertRaises(ValueError):
            self.wave((*args[:-1], {"demo.txt": b"different"}))
        folder = self.host.workbench.gdir(args[1])
        extra = folder / "files/unapproved"
        extra.touch()
        with self.assertRaises(ValueError):
            self.wave(args)
        extra.unlink()
        root, = (self.host.root / "units").iterdir()
        receipt, = (root / "runtime/receipts").glob("*.json")
        for path in (next((folder / "files").rglob("demo.txt")), next((root / "candidate").rglob("demo.txt")),
                     receipt, self.inbox / (rid + ".json")):
            with self.subTest(file=path.name):
                original = path.read_bytes()
                path.write_bytes(original + b" ")
                with self.assertRaises(ValueError):
                    self.wave(args)
                path.write_bytes(original)
        self.assertEqual(self.wave(args)[0].keys(), {rid})
        with sqlite3.connect(self.host.root / "budget-ledger.sqlite3") as db:
            db.execute("UPDATE leases SET payload_hash=?", ("f" * 64,))
        db.close()
        with self.assertRaises(ValueError):
            self.wave(args)


class TestWriteHistory(TestCase):
    def test_sibling_before_and_after_receipt(self):
        scope = {"goal_id": "g-1234567890"}
        rows = {uid: dict(invocation_id=uid, appointment_id=digest(["assignment", uid]))
                for uid in ("file-1", "file-2", "index")}
        one, two, index = [dict(runtime_id=uid, evidence_ref="receipt/" + uid, model_family="rust")
                           for uid in rows]
        early_one = dict(one, evidence_ref=rows["file-1"]["appointment_id"])
        early_two = dict(two, evidence_ref=rows["file-2"]["appointment_id"])

        def check(uid, *seen):
            hist = dict(scope=scope, participants=list(seen), coverage="registered_leases", legacy=False)
            _write_history(uid, rows, [one, two, index], scope, hist)

        check("file-1", one)
        check("file-1", one, early_two)
        check("file-2", early_one, two)
        check("file-1", one, two)
        check("index", one, two, index)
        for seen in ([early_one, two], [one, one], [two, one], [two], [one, index],
                     [one, dict(two, evidence_ref=early_one["evidence_ref"])],
                     [one, dict(early_two, model_family="other")]):
            self.assertRaises(ValueError, check, "file-1", *seen)
        self.assertRaises(ValueError, check, "index", one, early_two, index)
