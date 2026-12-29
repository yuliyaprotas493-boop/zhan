"""Temporary Rust orders and *existing public* rehearsal evidence only."""
from contextlib import closing, redirect_stdout
from io import StringIO
import json
import os
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
from stage_e.local_project import _publish, open_project
from stage_e.project_intent import confirm, preview
from . import review_packet as rp
from .review_sources import DUPLICATES, HANDOVER, checksum, digest, parse, Mismatch

DOCS = Path(__file__).resolve().parents[2] / "docs"
R6 = DOCS / "batch3/round6/evidence"
R8 = DOCS / "batch3/round8/evidence"
TITLE = "生成项目文件校验清单"


class Packet(TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.enterContext(patch.dict(os.environ, GENAI_SPANS_DB=str(self.root / "spans.sqlite3"),
                                     CONSOLE_DATA_DIR=str(self.root / "data"),
                                     STAGE_E_MODEL_ALLOW_PAID="0", STAGE_E_MODEL_ROUTE_FILE=""))
        self.work, self.project = self.root / "workspace", self.root / "project"
        self.project.mkdir()
        self.first = self.project / "private-name-A"
        self.first.write_bytes(b"private source body")
        (self.project / "private-name-B").write_bytes(self.first.read_bytes())
        self.folder = self.work / "private/review-requests"
        self.args = ["--workspace", str(self.work), "--project", str(self.project)]
        self.org = None

    def start(self, *, dual=False, shared=False):
        if shared:
            self.org = self.root / "org"
            self.args.extend(["--organization", str(self.org)])
        trust = parse((R8 / "review/r8reviewer.json").read_bytes())
        with closing(open_project(self.work, self.project, TITLE, duplicates=dual, organization=self.org)) as host:
            host.trusted_reviewer = trust
            host.approved_objective = TITLE
            binding = dict(reviewer=trust, rehearsal=True)
            if shared:
                binding["manageSeats"] = host.scope
            _publish(self.work / "authority.json", binding)
            text = "请帮我生成一份项目文件校验清单"
            info, _ = preview(host, text)
            view = confirm(host, dict(text=text, confirmation=info["confirmation"], requestId="test-order"))
            self.assertEqual(view["status"], "awaiting_review")
            self.gid = view["id"]
            self.meta = self.work / "goals" / self.gid / "meta.json"
            self.registry = host.ports["C"].target.registry_path(host.scope["org_id"])
            if dual:
                other = host.submit_text(DUPLICATES, request_id="other-order")
                self.assertEqual(other["status"], "awaiting_review")
        self.request = next(self.folder.glob("*.json"))
        self.check = parse(self.request.read_bytes())["check"]
        self.unit = self.work / "private/units" / digest(self.check["key"])

    def cli(self, code=0, json_mode=True):
        stdout = StringIO()
        with redirect_stdout(stdout):
            actual = rp.main(self.args + (["--json"] if json_mode else []))
        output = stdout.getvalue()
        self.assertEqual(actual, code, output)
        for secret in ("private-name", "private source body", str(self.root), "Traceback"):
            self.assertNotIn(secret, output)
        if not json_mode:
            return output
        result = json.loads(output)
        self.assertIs(result["recomputed"], code == 0)
        if code:
            self.assertNotIn("goals", result)
        return result

    def test_read_only_current_requests_and_two_orders(self):
        self.start(dual=True, shared=True)
        (self.work / ".owner").mkdir()
        def snapshot():
            return {p: (p.stat().st_size, p.stat().st_mtime_ns) for p in self.root.rglob("*")}
        before = snapshot()
        with patch("stage_e.local_review.check_inventory", side_effect=AssertionError), \
                patch("stage_e.project_host.ProjectHost.review", side_effect=AssertionError):
            result = self.cli()
            text = self.cli(json_mode=False)
        self.assertEqual(snapshot(), before)
        self.assertEqual(len(result["goals"]), 2)
        self.assertEqual({g["report"] for g in result["goals"]}, {"清单", "查重"})
        for goal in result["goals"]:
            self.assertEqual(goal["summary"], "尚未生成")
            self.assertEqual(goal["paraphrased"], goal["report"] == "清单")
            self.assertEqual(goal["matchingFileNumbers"], [[1, 2]] if goal["report"] == "查重" else [])
            self.assertEqual(len(goal["units"]), 2)
            for unit in goal["units"]:
                version, = unit["versions"]
                self.assertEqual(version["signature"], "未签署")
                self.assertTrue(version["current"])
                self.assertIn(version["request"] + ".json", text)
        self.assertIn("另行签署", text)
        with self.assertRaises(Mismatch):
            rp.packet(self.work, self.project)

    def test_source_authority_before_read_and_no_indirect_file(self):
        self.start()
        revoked = self.work / "REVOKED"
        revoked.touch()
        with patch.object(rp.Sources, "recompute", side_effect=AssertionError):
            self.cli(2)
        revoked.unlink()
        other = self.root / "other"
        other.mkdir()
        with self.assertRaises(Mismatch):
            rp.packet(self.work, other)
        self.first.rename(other / "same")
        self.first.symlink_to(other / "same")
        self.cli(2)
        self.first.unlink()
        os.link(other / "same", self.first)
        self.cli(2)
        self.first.unlink()
        self.first.write_bytes(b"changed")
        self.cli(2)

    def test_untrusted_signature_invalid_request_and_missing_unit(self):
        self.start()
        sig = self.request.with_suffix(".sig")
        sig.write_bytes(bytes(64))
        self.cli(2)
        sig.unlink()
        raw = self.request.read_bytes()
        self.request.write_bytes(raw + b" ")
        self.cli(2)
        req = parse(raw)
        req["signing_means"] = "other purpose"
        altered = rp.pretty(req)
        self.request.unlink()
        self.cli(2)
        (self.folder / (checksum(altered) + ".json")).write_bytes(altered)
        self.cli(2)

    def test_changed_claim_and_owner_scope(self):
        self.start(dual=True, shared=True)
        ref = parse(self.request.read_bytes())["plan_ref"]
        claim = self.work / "private/orders" / ref
        old_claim = claim.read_bytes()
        claim.write_bytes(b'"other"')
        self.cli(2)
        claim.write_bytes(old_claim)
        auth = self.work / "authority.json"
        obj = parse(auth.read_bytes())
        obj["manageSeats"]["org_id"] = "local"
        auth.write_text(json.dumps(obj))
        self.cli(2)

    def test_bound_records_original_and_two_output_copies(self):
        self.start()
        iid = self.check["key"]["invocation_id"]
        output, = parse(self.request.read_bytes())["output"]
        records = self.work / "records"
        for path in (self.unit / "runtime/receipts" / (iid + ".json"), self.unit / "candidate" / output,
                     self.meta.parent / "files" / output, records / self.check["inputs"][0]["ref"],
                     *(records / self.check["bundle"][field] for field in
                       ("history_ref", "contract_ref", "candidate_ref", "manifest_ref"))):
            with self.subTest(path=path.relative_to(self.work)):
                raw = path.read_bytes()
                path.write_bytes(raw + b" ")
                self.cli(2)
                path.write_bytes(raw)
        self.cli()
        unexpected = self.unit / "candidate/unbound"
        unexpected.write_bytes(b"extra")
        self.cli(2)
        unexpected.unlink()
        self.cli()
        meta = parse(self.meta.read_bytes())
        meta["text"] = "另一项请求"
        self.meta.write_text(json.dumps(meta))
        self.cli(2)

    def test_member_facts_are_rechecked(self):
        self.start()
        with closing(sqlite3.connect(self.registry)) as db, db:
            db.execute("UPDATE responsibility_facts SET late=1 WHERE event_type='receipt'")
        self.cli(2)

    def test_mismatched_participation_and_independence(self):
        self.start()
        authority = self.work / "authority.json"
        orig = authority.read_bytes()
        obj = parse(orig)
        obj["reviewer"]["family"] = "rust"
        authority.write_text(json.dumps(obj))
        self.cli(2)
        authority.write_bytes(orig)
        with closing(sqlite3.connect(self.registry)) as db, db:
            db.execute("DELETE FROM lease_history WHERE unit_ref='file-2'")
        self.cli(2)


class Handover(TestCase):
    """Build order records only, independently of the submitting host."""
    def store(self, kind, obj):
        record = [kind, obj]
        ref = digest(record)
        (self.work / "records" / ref).write_bytes(rp.encode(record))
        return ref

    def setUp(self):
        root = Path(self.enterContext(TemporaryDirectory()))
        self.work, self.project = root / "work", root / "project"
        self.work.mkdir(mode=0o700)
        self.project.mkdir()
        (self.work / "records").mkdir()
        private = self.work / "private"
        private.mkdir(mode=0o700)
        self.claims = private / "orders"
        self.claims.mkdir(mode=0o700)
        (private / "members" / checksum(b"local")).mkdir(mode=0o700, parents=True)
        (self.work / "authority.json").write_bytes(rp.encode(dict(reviewer={}, rehearsal=True)))
        items = []
        for name, data in (("a", b""), ("b", b"other"), ("目录/空", b"")):
            file = self.project / name
            file.parent.mkdir(exist_ok=True)
            file.write_bytes(data)
            descriptor = dict(path=name, sha256=checksum(data))
            ref = self.store("source", dict(text=json.dumps(descriptor, sort_keys=True)))
            items.append(dict(descriptor, ref=ref))
        project = digest(str(self.project))
        self.base = dict(org_id="local", project_id="p-" + project[:24], project_root_digest=project,
                         index_ref=self.store("source", {"text": '{"index": true}'}), lanes=1,
                         inventory=items, policy_version=1, objective=TITLE)
        self.dual = self.store("plan", dict(self.base, objective=DUPLICATES, report="duplicates"))
        self.report = dict(self.base, objective=HANDOVER, report="handover")
        self.ref = self.store("plan", self.report)
        self.primary = dict(self.base, duplicates_ref=self.dual, handover_ref=self.ref)
        self.order = self.work / "order.json"
        self.main = self.store("plan", self.primary)
        self.order.write_bytes(rp.encode(self.main))
        (self.claims / self.ref).write_bytes(b'"handover"')

    def sources(self):
        return rp.Sources(self.work, self.project, None)

    def test_nested_bytes_and_canonical_input_order(self):
        s = self.sources()
        s.recompute()
        name, raw, rows, method = rp.expected(s, self.report, "index")
        self.assertEqual((name, method), ("HANDOVER.json", "handover.python-byte-comparison-and-sums.v1"))
        self.assertEqual([r["ref"] for r in rows], [s.items[i]["ref"] for i in (1, 0, 2)])
        duplicates = '{\n  "filesChecked": 3,\n  "groups": [\n    [\n      "a",\n      "目录/空"\n    ]\n  ]\n}\n'
        sums = f'{checksum(b"")}  a\n{checksum(b"other")}  b\n{checksum(b"")}  目录/空\n'
        expected = {"DUPLICATES.json": duplicates, "SHA256SUMS": sums}
        self.assertEqual(raw, (json.dumps(expected, ensure_ascii=False, indent=2) + "\n").encode())
        self.assertEqual(rp.expected(s, self.report, "file-2"), rp.expected(s, self.base, "file-2"))
        self.assertEqual(s.proof, [dict(paths=["a", "目录/空"], bytesPerFile=0, identical=True)])

    def test_claims_mutually_exclusive_unique_and_bound(self):
        s = self.sources()
        for ref in (self.main, self.dual, "a" * 64):
            path = self.claims / ref
            path.write_bytes(b'"second"')
            with self.assertRaises(Mismatch):
                s.read_claims()
            path.unlink()
        (self.claims / self.ref).unlink()
        (self.claims / self.main).write_bytes(b'"first"')
        (self.claims / self.dual).write_bytes(b'"first"')
        with self.assertRaises(Mismatch):
            self.sources()
        (self.claims / self.dual).write_bytes(b'"second"')
        (self.claims / "temporary").touch()
        self.assertEqual(self.sources().claims, {self.main: "first", self.dual: "second"})

    def test_no_extra_authority_or_unlinked_plan(self):
        for plan in (dict(self.base, handover_ref=self.ref), dict(self.primary, objective="其他"),
                     dict(self.primary, handover_ref=self.dual),
                     dict(self.primary, handover_ref=self.store("plan", dict(self.report, duplicates_ref=self.dual))),
                     dict(self.primary, handover_ref=self.store("plan", dict(self.report, inventory=[])))):
            self.order.write_bytes(rp.encode(self.store("plan", plan)))
            with self.assertRaises(Mismatch):
                self.sources()

    def test_orphan_registration_survives_missing_goal_and_claim(self):
        s = self.sources()
        root = self.work / "goals"
        (root / "g-1234567890").mkdir(parents=True)
        ledger = root / ".requests.sqlite3"
        with closing(sqlite3.connect(ledger)) as db, db:
            db.execute("CREATE TABLE requests(request, digest, goal)")
            db.execute("INSERT INTO requests VALUES ('handover', 'd', 'g-1234567890')")
        self.assertEqual(s.registrations(), [("handover", "d", "g-1234567890")])
        with closing(sqlite3.connect(ledger)) as db, db:
            db.execute("INSERT INTO requests VALUES ('orphan', 'b', 'g-1234567891')")
        with self.assertRaises(Mismatch):
            s.registrations()
        (root / "g-1234567891").mkdir()
        with self.assertRaises(Mismatch):
            s.registrations()

    def test_exact_first_wave_byte_proof_is_required_even_when_empty(self):
        for count in (3, 2):
            s = self.sources()
            s.items = s.items[:count]
            s.recompute()
            output, raw, inputs, method = rp.expected(s, self.report, "index")
            fields = dict(method=method, inputs=inputs, output_sha256=checksum(raw))
            correct = dict(fields, byteProof=s.proof)
            ref = self.store("inventory-check", correct)
            self.assertEqual(rp.checked_record(s, ref, output, **fields), correct)
            for changed in (fields, dict(correct, inputs=inputs[::-1]),
                            dict(fields, byteProof=[dict(paths=["a", "目录/空"], bytesPerFile=0, identical=1)])):
                with self.assertRaises(Mismatch):
                    rp.checked_record(s, self.store("inventory-check", changed), output, **fields)

    def test_old_return_or_supplement_cannot_apply(self):
        s = self.sources()
        for extra in (None, {}, {"round": 1}):
            with self.assertRaises(Mismatch):
                rp.check_versions(s, self.work, set(), None, [(self.ref, {"supplement": extra}, True, "汇总")], None)
        (self.work / (self.ref + ".return.sig")).touch()
        with self.assertRaises(Mismatch):
            rp.check_versions(s, self.work, set(), None, [(self.ref, {}, True, "汇总")], None)


class PublicRehearsals(TestCase):
    def test_older_round_is_stale_even_with_valid_signature(self):
        directory = R8 / "review"
        trust = parse((directory / "r8reviewer.json").read_bytes())
        public = Ed25519PublicKey.from_public_bytes(bytes.fromhex(trust["public_key"]))
        goal = parse((R8 / "goal.json").read_bytes())
        row, = (r for r in goal["history"] if r["unit_id"] == "file-1")
        versions = []
        for path in directory.glob("*.json"):
            if path.name == "r8reviewer.json":
                continue
            request = parse(path.read_bytes())
            check = request["check"]
            if check["key"]["unit_id"] == "file-1":
                current = check["bundle"]["history_ref"] == row["verification"]["history_ref"]
                versions.append((path.stem, request, current, "历史更新" if current else "文件初审"))
        scope = SimpleNamespace(w=Path(self.enterContext(TemporaryDirectory())))
        states = rp.check_versions(scope, directory, set(), public, versions, None)
        self.assertEqual([v["current"] for v in states], [False, True])
        self.assertTrue(all(v["signature"] == "现有签名有效" for v in states))

    def test_public_signatures_existing_return_and_aggregate_bytes(self):
        for base, reviewer, report in ((R6, "reviewer6.json", "SHA256SUMS"), (R8, "r8reviewer.json", "DUPLICATES.json")):
            directory = base / "review"
            trust = parse((directory / reviewer).read_bytes())
            public = Ed25519PublicKey.from_public_bytes(bytes.fromhex(trust["public_key"]))
            temp = Path(self.enterContext(TemporaryDirectory()))
            work = temp / "private"
            work.mkdir()
            index, signed = [], set()
            inputs = base / "input" if base == R8 else DOCS / "batch2"
            names = ["CONTRACT.md", "copy.md", "ports.json"] if base == R8 else ["CONTRACT.md", "ports.json"]
            data = {n: (inputs / n).read_bytes() for n in names}
            scope = SimpleNamespace(w=temp, items=[dict(path=n, ref=n, sha256=checksum(data[n])) for n in names],
                                    sizes={n: len(data[n]) for n in names}, proof=[])
            if base == R8:
                self.assertEqual(data["CONTRACT.md"], data["copy.md"])
                scope.proof.append(dict(paths=names[:2], bytesPerFile=len(data[names[0]]), identical=True))
                returned, = directory.glob("*.return.sig")
                (work / ("returned-" + returned.name[:64] + ".json")).write_text(json.dumps(returned.read_bytes().hex()))
            plan = dict(report="duplicates") if base == R8 else {}
            name, value, _, _ = rp.expected(scope, plan, "index")
            self.assertEqual(name, report)
            self.assertEqual(value, ((base / "browser" if base == R8 else base) / report).read_bytes())
            for path in directory.glob("*.json"):
                if path.name == reviewer:
                    continue
                payload = path.read_bytes()
                self.assertEqual(path.stem, checksum(payload))
                request = parse(payload)
                if request["check"]["key"]["unit_id"] == "index":
                    self.assertEqual(checksum(value), request["check"]["output_sha256"])
                    index.append((path.stem, request, True, "汇总"))
                else:
                    rp.verify(public, path.with_suffix(".sig").read_bytes(), payload)
            states = rp.check_versions(scope, directory, signed, public, index, scope.proof if base == R8 else None)
            self.assertEqual(len(signed), 1)
            self.assertEqual(sum(r["current"] for r in states), 1)
            if base == R8:
                self.assertEqual([r["wave"] for r in states], ["汇总", "补证"])
                self.assertEqual(states[0]["signature"], "已退回")
                with self.assertRaises(Mismatch):
                    rp.check_versions(scope, directory, set(), public, index, [])
