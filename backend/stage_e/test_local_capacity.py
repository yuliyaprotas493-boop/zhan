"""Offline project sizing and real multi-wave execution without reviewer credentials."""
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from .local_project import _lanes, open_project


class Capacity(TestCase):
    def test_cpu_and_inventory_bounds(self):
        with patch("os.sched_getaffinity", return_value=set(range(8)), create=True):
            for quota, files, expected in [
                ("max 100000", 1, 1), ("max 100000", 99, 4),
                ("250000 100000", 12, 2), ("50000 100000", 12, 1),
                ("200000 0", 12, 1), ("", 12, 1),
            ]:
                with self.subTest(quota=quota, files=files), patch.object(Path, "read_text", return_value=quota):
                    self.assertEqual(_lanes(files), expected)
        with patch("os.sched_getaffinity", return_value={1, 5, 6}, create=True):
            with patch.object(Path, "read_text", side_effect=FileNotFoundError):
                self.assertEqual(_lanes(16), 3)
            with patch.object(Path, "read_text", side_effect=PermissionError):
                self.assertEqual(_lanes(16), 1)

    def test_reuse_and_reopen(self):
        base = Path(self.enterContext(TemporaryDirectory()))
        root, src = base / "state", base / "src"
        src.mkdir()
        for i in range(7):
            (src / f"{i}.txt").write_text(str(i))
        text = "生成文件摘要清单"
        with patch("stage_e.local_project._lanes", return_value=4):
            host = open_project(root, src, text)
        try:
            view = host.submit_text(text, request_id="capacity")
            self.assertEqual(view["status"], "awaiting_review")
            gid = view["id"]
            m = host.workbench.meta(gid)
            history = m["delegation"]["history"]
            self.assertEqual(len(history), 7)
            self.assertEqual(len(m["delegation"]["stations"]), 5)
            self.assertEqual(len({r["station"] for r in history}), 4)
            self.assertEqual(len({r["member_id"] for r in history}), 4)
            self.assertEqual(len({r["appointment_id"] for r in history}), 7)
            units = m["proposal"]["units"]
            self.assertEqual(units[-1]["id"], "index")
            self.assertEqual(set(units[-1]["dependsOn"]), {r["unit_id"] for r in history})
            self.assertFalse((host.workbench.gdir(gid) / "files/work" / gid / "SHA256SUMS").exists())
            original = {p: p.read_bytes() for p in host.root.glob("units/*/runtime/receipts/*.json")}
            self.assertEqual(len(original), 7)
        finally:
            host.close()
        with patch("stage_e.local_project._lanes", side_effect=AssertionError):
            host = open_project(root, src, text)
        self.addCleanup(host.close)
        self.assertEqual(host.delegation.parallelism, 4)
        self.assertEqual(host.submit_text(text, request_id="capacity")["id"], gid)
        self.assertEqual(host.workbench.meta(gid)["delegation"]["history"], history)
        self.assertEqual({p: p.read_bytes() for p in host.root.glob("units/*/runtime/receipts/*.json")}, original)
