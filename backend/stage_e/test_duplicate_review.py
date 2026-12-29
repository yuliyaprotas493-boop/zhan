"""Independent byte comparison for inventory reports. Never signs a review."""
import json
import os
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from batch2_protocol import Refusal
from . import test_project_host
from .local_review import _duplicate_bytes, check_inventory, verify_inventory


class DuplicateBytes(TestCase):
    def setUp(self):
        self.project = Path(self.enterContext(TemporaryDirectory()))

    def entry(self, name, data):
        path = self.project / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        return dict(path=name, sha256=sha256(data).hexdigest(), ref=name)

    def test_canonical_result_for_empty_binary_and_unique_files(self):
        items = [self.entry("子目录/空", b""), self.entry("二", b"\xff"), self.entry("零", b""),
                 self.entry("b", b"\xff"), self.entry("a", b"\xff"), self.entry("c", b"other")]
        output, rows = _duplicate_bytes(self.project, items)
        self.assertEqual(output.decode(), '''{
  "filesChecked": 6,
  "groups": [
    [
      "a",
      "b",
      "二"
    ],
    [
      "子目录/空",
      "零"
    ]
  ]
}
''')
        self.assertCountEqual([row["size"] for row in rows], [0, 1, 0, 1, 1, 5])
        self.assertEqual(json.loads(_duplicate_bytes(self.project, items[:2])[0]),
                         {"filesChecked": 2, "groups": []})

    def test_requires_actual_equal_bytes_after_digest_check(self):
        items = [self.entry(name, b"same") for name in ("a", "b", "c")]
        # Inject an inconsistent final read at the comparison boundary.
        with patch("stage_e.local_review.read_source", side_effect=[b"same", b"same", b"else"]):
            with self.assertRaisesRegex(Refusal, "DUPLICATE_BYTES_DIFFER"):
                _duplicate_bytes(self.project, items)

    def test_unique_inputs_are_rechecked_too(self):
        items = [self.entry("a", b"a"), self.entry("b", b"b")]
        (self.project / "b").write_bytes(b"a")
        with self.assertRaisesRegex(Refusal, "SOURCE_CHANGED"):
            _duplicate_bytes(self.project, items)


class DuplicateIndex(TestCase):
    def test_rust_index_and_revalidation(self):
        # Existing synthetic file reviews enable the index only. It stays unsigned.
        case = test_project_host.Project()
        case.setUp()
        self.addCleanup(case.doCleanups)
        self.enterContext(patch.dict(os.environ, GENAI_SPANS_DB=str(case.root / "ledger.db")))
        items = case.inventory(3, 2)
        ref = case.material(items[1]["path"], b"material 0")
        case.per_unit["file-2"] = [ref]
        items[1].update(ref=ref, sha256=items[0]["sha256"])
        case.ref = case.store("plan", dict(case.resolve(case.ref), inventory=items, report="duplicates"))
        checks = []

        def lookup(key, bundle):
            if key["unit_id"] != "index":
                return case.fixture_review(key, bundle)
            checks.append(check_inventory(case.core, key, bundle))
            return None

        case.core.review_for = lookup
        view = case.core.submit(case.ref, request_id="duplicate-review")
        self.assertEqual(view["status"], "awaiting_review", case.wb.meta(view["id"])["log"])
        self.assertFalse(view["task_passed"])
        self.assertEqual(len(case.raw()), 4)
        check, = checks
        self.assertTrue(verify_inventory(case.core, check))
        report = case.wb.gdir(view["id"]) / "files" / "work" / view["id"] / "DUPLICATES.json"
        self.assertEqual(json.loads(report.read_bytes()),
                         {"filesChecked": 3, "groups": [["data-0.txt", "data-1.txt"]]})
        (case.project / items[1]["path"]).write_bytes(b"changed")
        self.assertFalse(verify_inventory(case.core, check))
        self.assertEqual(len(case.raw()), 4)
