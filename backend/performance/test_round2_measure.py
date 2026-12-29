"""Resource telemetry must not turn missing data into an admission grant."""
from pathlib import Path
import runpy
from unittest import TestCase
from unittest.mock import patch
from .measure import hardware


class ResourceTests(TestCase):
    def test_partial_cgroup(self):
        original = Path.read_text
        def read(path):
            if path.name == "cpu.max":
                raise FileNotFoundError
            if path.name == "memory.max":
                return "max\n"
            return original(path)
        with patch.object(Path, "read_text", read):
            result = hardware()
        self.assertIsNone(result["quota"])
        self.assertEqual(result["memory"], "max")

    def test_unreadable_and_empty(self):
        original = Path.read_text
        def read(path):
            if path.name == "memory.max":
                raise PermissionError
            return "" if path.name == "cpu.max" else original(path)
        with patch.object(Path, "read_text", read):
            result = hardware()
        self.assertIsNone(result["memory"])
        self.assertIsNone(result["quota"])

    def test_missing_capacity_blocks_load(self):
        script = Path(__file__).resolve().parents[2]/"scripts"/"benchmark-batch3-performance-width.py"
        with patch("performance.measure.cgroup_value", return_value=None):
            with self.assertRaisesRegex(RuntimeError, "unknown cgroup capacity"):
                runpy.run_path(str(script))["guard"](4)
