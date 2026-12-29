"""Choosing a local editor must not read ordinary commissioned source files."""
import os
from pathlib import Path
from unittest import TestCase, mock, skipUnless

from . import engineering, project_commission, project_shelf, test_idea_authority_qa as qa
from .continuity.trial import ProjectSeal


@skipUnless(os.environ.get("ZHAN_QA_PACKAGE"), "an installed project seal is required")
class CommissionReadScope(TestCase):
    def test_ordinary_files_not_loaded(self):
        t = qa.FollowUps()
        self.addCleanup(t.doCleanups)
        t.setUp()
        note = t.idea("把「目录」改成「成员名册」。")
        key = t.create("普通受托源码")
        t.back()
        desk = t.w.servers[-1].desktop_turn
        # The loopback test normally runs from a checkout. Supply the actual
        # distribution seal for the query only, without opening a local worker.
        package = Path(os.environ["ZHAN_QA_PACKAGE"]).resolve(strict=True)
        seal = ProjectSeal(package,(package/"manifest.json").read_bytes())
        body = dict(session=desk.session,topicId=note["id"],revision=note["revision"])
        root = t.projects[key][1]/"samples"
        reads = []
        original = project_shelf.read
        material = engineering.materials

        def watch(path,*args,**kwargs):
            if path.is_relative_to(root):
                reads.append(path.name)
            return original(path,*args,**kwargs)

        def watch_tree(path,*args,**kwargs):
            if path == root:
                reads.append("tree")
            return material(path,*args,**kwargs)

        with (mock.patch.object(desk.continuations, "seal", seal),
              mock.patch.dict(desk.info, commission=True),
              mock.patch.object(project_shelf,"read",watch),
              mock.patch.object(engineering,"materials",watch_tree)):
            listing = project_commission.prepare(desk,"commissions/projects",body)
            self.assertEqual(listing,dict(items=[],blocked=0))
            with self.assertRaises(ValueError):
                project_commission.prepare(desk,"commissions/preview",dict(body,id=key))
            self.assertEqual(reads, [])
            # A separate, explicit request for this project still reads it.
            self.assertEqual(desk.shelf.inspect(key)["id"], key)
            self.assertIn("tree", reads)
            self.assertTrue(any(name != "tree" for name in reads))
