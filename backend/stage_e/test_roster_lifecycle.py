from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

from batch2_protocol import Refusal
from .local_project import open_project
from .roster import WORKERS


class Lifecycle(TestCase):
    def setUp(self):
        self.base = Path(self.enterContext(TemporaryDirectory()))
        self.org = self.base / "org"
        self.source = self.base / "source"
        self.source.mkdir()
        (self.source / "a").write_text("one")

    def project(self, name, shared=True):
        host = open_project(self.base / name, self.source, "清单", organization=self.org if shared else None)
        self.addCleanup(host.close)
        return host

    def test_inactive_not_replaced(self):
        host = self.project("first")
        db = host.ports["C"].target.registry(host.scope["org_id"])
        db.retire_member(WORKERS[0])
        db.pause_member(WORKERS[1])
        db.sleep_member(WORKERS[2])
        old = [db.get_member(mid) for mid in WORKERS]
        host.close()
        second = self.project("second")
        self.assertEqual(second.plan(second.roster_ref)["worker_ids"], [WORKERS[3]])
        self.assertEqual(old, [db.get_member(mid) for mid in WORKERS])
        with self.assertRaises(Refusal):
            self.project("first", False)

    def test_missing_registry_never_rebuilt(self):
        host = self.project("first")
        file = host.ports["C"].target.registry_path(host.scope["org_id"])
        host.close()
        file.rename(self.base / "backup")
        for name in ("first", "second"):
            with self.assertRaises(Refusal):
                self.project(name)
            self.assertFalse(file.exists())
