"""Exercise the in-memory exporter on two disposable orders and independent test keys."""
from contextlib import contextmanager
from io import BytesIO
from pathlib import Path
import subprocess
import sys
from unittest import TestCase
from zipfile import ZipFile

from stage_e.change_archive import archive
from stage_e.request_identity import command
from . import test_review_delivery
from .delivery_packet import build, read_packet
from .review_sources import checksum, encode, parse


@contextmanager
def altered(path, replacement):
    original = path.read_bytes()
    if replacement is None:
        path.unlink()
    else:
        path.write_bytes(replacement)
    try:
        yield
    finally:
        path.write_bytes(original)


class TestPacket(TestCase):
    @classmethod
    def setUpClass(cls):
        f = cls.case = test_review_delivery.TestDelivery()
        cls.addClassCleanup(f.doCleanups)
        f.setUp()
        cls.trust = f.trust
        cls.orders = []
        for count in (1, 2):
            args = f.fixture(count)
            work, gid, trial, _, _, tested = args
            changes = archive({k: (b"before\n", v) for k, v in tested.items()}, checksum(trial))
            requests = []
            for _ in range(1 if count == 1 else 3):
                wave, _ = f.wave(args)
                requests.extend(f.inbox / (rid + ".json") for rid in wave)
                f.attach(wave)
                f.host.advance(gid)
            if f.host.workbench.meta(gid)["status"] != "completed":
                raise AssertionError("temporary order incomplete")
            cls.orders.append((work, gid, changes, checksum(trial), requests))

    def packet(self, n=1, *, changes=None):
        work, gid, current, _, _ = self.orders[n]
        with command(self.case.host.workbench, gid):
            return build(work, gid, current if changes is None else changes, self.trust)

    def test_cli_byte_for_byte_and_isolation(self):
        script = Path(__file__).resolve().parents[2] / "scripts/zhan_change_proof.py"
        for n, (work, gid, changes, trial, requests) in enumerate(self.orders):
            raw = self.packet(n)
            outcome = read_packet(raw, self.trust)
            self.assertEqual((outcome["goal"], outcome["trial"], outcome["reviewSignatures"]),
                             (gid, trial, (1, 5)[n]))
            root = work.parent / gid
            root.mkdir()
            trust, delta, target = root / "public.json", root / "changes.zip", root / "proof.zip"
            trust.write_bytes(encode(self.trust))
            delta.write_bytes(changes)
            request = work / "private/trial-requests" / (trial + ".json")
            subprocess.run([sys.executable, "-B", script, "--trusted", trust, "pack", "--trial", request,
                            "--checks", *requests, "--evidence", request.with_suffix(".evidence"),
                            "--changes", delta, "--output", target], capture_output=True, check=True)
            self.assertEqual(target.read_bytes(), raw)
            with ZipFile(BytesIO(raw)) as z:
                self.assertEqual(set(z.namelist()), {"trial.json", "trial.decision", "evidence.json", "changes.zip",
                    *("review/" + p.name for r in requests for p in (r, r.with_suffix(".sig")))})
                self.assertEqual(z.read("changes.zip"), changes)
        # A malformed sibling record is outside the selected order.
        with altered(self.orders[0][4][0], b"broken"):
            self.assertEqual(read_packet(self.packet(), self.trust)["goal"], self.orders[1][1])

    def test_stale_or_unfinished_order(self):
        work, gid, _, _, _ = self.orders[1]
        stage = work / "goals" / gid
        meta = stage / "meta.json"
        other = work / "goals" / self.orders[0][1]
        for name in ("trial-1.json", "approved-plan.json", "decision-1.json"):
            with self.subTest(name=name), altered(stage / name, (other / name).read_bytes()):
                self.assertRaises(ValueError, self.packet)
        with altered(meta, encode(dict(parse(meta.read_bytes()), status="awaiting_review"))):
            self.assertRaises(ValueError, self.packet)
        later = stage / "trial-2.json"
        later.write_bytes((stage / "trial-1.json").read_bytes())
        try:
            self.assertRaises(ValueError, self.packet)
        finally:
            later.unlink()
        self.assertRaises(ValueError, self.packet, changes=self.orders[0][2])

    def test_missing_swapped_or_changed_materials(self):
        work, _, _, trial, requests = self.orders[1]
        for req in requests:
            with self.subTest(name=req.name), altered(req.with_suffix(".sig"), None):
                self.assertRaises(ValueError, self.packet)
        with altered(requests[0].with_suffix(".sig"), self.orders[0][4][0].with_suffix(".sig").read_bytes()):
            self.assertRaises(ValueError, self.packet)
        with altered(work / "private/trial-requests" / (trial + ".evidence"), b'{}'):
            self.assertRaises(ValueError, self.packet)
        self.assertEqual(read_packet(self.packet(), self.trust)["reviewSignatures"], 5)

    def test_invalid_inputs_and_untrusted_archive(self):
        work, _, changes, _, _ = self.orders[0]
        self.assertRaises(ValueError, build, work, "../goals", changes, self.trust)
        self.assertRaises(ValueError, self.packet, changes=b"")
        raw = self.packet()
        self.assertRaises(ValueError, read_packet, raw, dict(self.trust, public_key="00"*32))
        for bad in (None, b"bad", raw[1:], raw[:-1], b"prefix"+raw, raw+b"extra",
                    raw.replace(b"evidence.json", b"evidence.old!", 1)):
            self.assertRaises(ValueError, read_packet, bad, self.trust)
