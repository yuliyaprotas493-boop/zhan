"""Use the installed text programs on a temporary project, never a user's receipt."""
import json
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from batch2_protocol import Refusal
from . import handoff, personal_intake, personal_space, project_acceptance, project_verification
from . import project_versions, text_programs
from . import test_text_commission_qa as fixture
from .project_shelf import Shelf


class VersionWithdrawal(fixture.Commission):
    test_unedited_page_break = test_resume_until_receipts = None

    def test_stop_before_publish(self):
        # The verifier must walk the installed tree whose manifest it checks.
        self.assertEqual(Path(handoff.__file__).read_bytes(),
                         (self.seal.root/"backend/stage_e/handoff.py").read_bytes())
        self.enterContext(patch.object(handoff, "REPO", self.seal.root))
        source = {"terms.md": "云朵\n".encode(), "note.txt": b"unmodified\n"}
        self.project(source)
        self.request()
        f, gid = self.f, self.gid
        host = f.host
        self.service.tick()
        f.queue._step(gid)
        self.service.tick()
        f.queue._step(gid)
        for _ in range(6):
            view = host.advance(gid)
            if view["status"] == "completed":
                break
            self.assertEqual(view["status"], "awaiting_review")
            self.service.tick()
        self.assertEqual(view["status"], "completed")
        # Exercise acceptance only on the disposable, verified fixture.
        self.assertTrue(f.data.resolve().is_relative_to(self.profile.parent))
        changed = self.folder/"files/work"/gid/"candidate/terms.md"
        self.assertEqual(changed.read_bytes(), "棉花云\n".encode())
        capsule = host.workbench.meta(gid)["capsule"]["integrity"]
        report = project_verification.verify(host, gid, refresh=True)
        self.assertEqual(report["verdict"], "PASS", report)
        self.assertFalse((self.folder/"acceptance.json").exists())
        project_acceptance.accept(host, gid, capsule)
        stamp = self.folder/"acceptance.json"
        receipt = stamp.read_bytes()
        self.assertIs(json.loads(receipt)["pending"], False)
        personal_intake.attach(host, personal_space.open_space(self.profile))
        current = self.service.workspace
        current.personal, current.session = False, "a"*32
        current.info = dict(title=self.plan["title"], versioning=True)
        current.continuations = SimpleNamespace(booked=self.plan["id"])
        trial = json.loads((self.folder/"trial-1.json").read_bytes())
        offer = dict(session=current.session, goal=gid, capsuleSha256=capsule,
                     title="temporary second version", trial=trial)
        view = project_versions.prepare(current, offer)
        create = dict(offer, preview=view["preview"])
        root = self.shelf.root
        before = set(root.iterdir())
        original_save = Shelf._save
        for marker in (text_programs.location(self.profile)/"reviewer/STOP",
                       f.work/"DEVELOPMENT_REVOKED", self.profile/"desk/REVOKED"):
            with self.subTest(stop=marker.name):
                def blocked(shelf, owner, plan, copies, *, before_publish):
                    def withdraw():
                        marker.touch(exist_ok=False)
                        before_publish()
                    return original_save(shelf, owner, plan, copies, before_publish=withdraw)

                try:
                    with patch.object(Shelf, "_save", blocked), self.assertRaises((ValueError, Refusal)):
                        project_versions.prepare(current, create, commit=True)
                    self.assertTrue(marker.is_file())
                    self.assertEqual(set(root.iterdir()), before)
                    self.assertEqual(stamp.read_bytes(), receipt)
                finally:
                    marker.unlink(missing_ok=True)  # Only this test's disposable grants.
                self.assertEqual(self.remaining(), 0)
        self.assertFalse((root/view["id"]).exists())
        for name, data in source.items():
            self.assertEqual((f.data/"samples"/name).read_bytes(), data)
