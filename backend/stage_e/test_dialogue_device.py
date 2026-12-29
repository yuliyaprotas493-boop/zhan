from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch

from batch2_protocol import Refusal
from . import dialogue_device as device
from .deliberations import Deliberations
from .dialogue_store import Conflict


class Device(TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)

    def test_current_partition_read_only_and_revocation(self):
        host = SimpleNamespace(root=self.root, scope={"project_id":"private-project"},
                               roster_ref="my-roster", check_discussion_grant=lambda: True)
        host.deliberations = Deliberations(host, create=True)
        with host.deliberations._db() as db:
            size = db.execute("PRAGMA page_count").fetchone()[0] * db.execute("PRAGMA page_size").fetchone()[0]
        before = host.deliberations.revision_hint
        result = device.handle(host, None)
        self.assertIs(host.deliberations.revision_hint, before)
        self.assertIs(result["actionAllowed"], False)
        self.assertEqual(result["space"]["journal"], size)
        self.assertGreater(result["space"]["volume"]["total"], 0)
        for private in (str(self.root), "private-project", "my-roster", ".sqlite", "/sys/", "/proc/"):
            self.assertNotIn(private, str(result))
        with self.assertRaises(Conflict):
            device.handle(host, {})
        host.deliberations.authorize = lambda: False
        with self.assertRaises(Refusal):
            device.handle(host, None)

    def test_visible_ancestors_and_unavailable_readings(self):
        proc, root = self.root/"proc", self.root/"groups"
        leaf = root/"leaf"
        leaf.mkdir(parents=True)
        (proc/"self").mkdir(parents=True)
        membership = proc/"self/cgroup"
        membership.write_text("0::/leaf\n")
        (root/"cpu.max").write_text("75000 100000")
        (leaf/"cpu.max").write_text("200000 100000")
        (root/"memory.max").write_text("4096")
        (leaf/"memory.max").write_text("max")
        (leaf/"memory.current").write_text("512")
        data = device._running(proc,root)
        self.assertEqual((data["cpu"],data["memory"],data["current"]), (0.75,4096,512))
        (root/"memory.max").write_text("max")
        (leaf/"cpu.max").write_text("100 0")
        (leaf/"memory.current").write_text("-1")
        data = device._running(proc,root)
        self.assertEqual((data["cpu"],data["memory"],data["current"]), (None,"max",None))
        membership.write_text("0::/../groups/leaf")
        self.assertIsNone(device._running(proc,root)["memory"])

    def test_host_and_volume_do_not_estimate_missing_data(self):
        (self.root/"meminfo").write_text("MemTotal: 100 kB\nMemFree: 3 kB\n")
        self.assertIsNone(device._memory(self.root))
        (self.root/"meminfo").write_text("MemTotal: 100 kB\nMemAvailable: 45 kB\n")
        self.assertEqual(device._memory(self.root),dict(total=102400, available=46080))
        stat = SimpleNamespace(f_frsize=1024,f_blocks=200,f_bavail=30,f_bfree=80)
        with patch.object(device.os, "statvfs", return_value=stat):
            self.assertEqual(device._volume(self.root),dict(total=204800,available=30720))
        with patch.object(device.os, "getloadavg", return_value=(1,float("nan"),0)):
            self.assertIsNone(device._loads())
