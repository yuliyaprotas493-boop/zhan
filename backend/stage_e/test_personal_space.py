"""First use never creates a project, a worker, an approver or a job."""
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
import json

from batch2_protocol import Refusal
from .browser_launch import _eligible
from .project_routes import dispatch
from .routes import PREFIX
from . import personal_space, session_reuse


class PersonalSpace(TestCase):
    def setUp(self):
        container = TemporaryDirectory()
        self.addCleanup(container.cleanup)
        self.root = Path(container.name)
        self.host = personal_space.open_space(self.root, create=True)

    def action(self, suffix, data=None, status=200):
        code, result, kind = dispatch(self.host, PREFIX + "/" + suffix, data)
        self.assertEqual((code, kind), (status, "json"), result)
        return result

    def test_real_charter_and_private_discussion_survive_restart(self):
        self.assertTrue(_eligible(self.host))
        self.assertIsNone(self.host.workbench.delegation)
        self.assertFalse(hasattr(self.host, "auto_flow"))
        self.assertEqual(set(self.host.ports), {"C"})
        first = self.action("workspaces")
        self.assertEqual(first, dict(session=self.host.workbench.session, workspaces=[],
                                     personalSpace="discussion-only", deliberations=True))
        charter = self.action("constitution")
        self.assertEqual(len(charter["seats"]), 7)
        directory = self.action("directory")
        ids = {row["founder"] for row in charter["seats"]}
        self.assertEqual(len(ids), 7)
        text = "下周只有两天能陪家人，想想怎么安排。"
        body = dict(requestId="user:001", text=text)
        idea = self.action("deliberations", body)
        self.assertIs(idea["actionAllowed"], False)
        self.assertFalse((self.root/"work").exists())
        self.assertFalse((self.root/"project.json").exists())
        self.assertFalse((self.root/"samples").exists())
        self.host = personal_space.open_space(self.root)
        self.assertNotEqual(self.action("workspaces")["session"], first["session"])
        self.assertEqual(self.action("constitution"), charter)
        self.assertEqual(self.action("directory"), directory)
        for mid in ids:
            detail = self.action("members/" + mid)
            self.assertIn(mid, detail.values())
            self.assertIsNone(detail["office"])
        self.assertEqual(self.action("deliberations", body), idea)
        self.assertEqual(self.action("deliberations/"+idea["id"]), idea)
        self.assertIn(text, json.dumps(self.action("deliberations"), ensure_ascii=False))
        self.assertEqual(self.action("workspaces")["workspaces"], [])
        self.assertEqual(personal_space.orders(self.root), dict(limit=0,goals=[],personalSpace="discussion-only"))

    def test_no_operational_authority_even_when_a_discussion_exists(self):
        idea = self.action("deliberations", dict(requestId="abc", text="请处理这个问题"))
        founder = self.action("constitution")["seats"][0]["founder"]
        for path, data in [
            ("goals", dict(text="请处理这个问题", requestId="abc")),
            ("goals", dict(projectPlanRef=self.host.roster_ref, requestId="abc")),
            ("intent-preview", dict(text="修改文件")),
            ("workspaces/g-0123456789/accept", {}),
            ("workspaces/g-0123456789/verify", {}),
            ("members/"+founder+"/office", {}),
            ("deliberations", dict(requestedWork=True, requestId="z", text="直接交办")),
            ("deliberations/from-costs", {}),
            ("deliberations/"+idea["id"]+"/orders", {}),
        ]:
            self.action(path, data, 403)
        self.assertFalse(list(self.host.workbench.root.iterdir()))
        self.assertEqual(self.action("deliberations/"+idea["id"]), idea)
        self.assertEqual(self.action("workspaces")["workspaces"], [])

    def test_revoked_and_incomplete_spaces_do_not_reseed(self):
        marker = self.host.root.parent/"DELIBERATIONS_REVOKED"
        marker.touch()
        self.assertFalse(_eligible(self.host))
        self.action("deliberations", dict(text="x", requestId="a"), 403)
        self.action("deliberations", status=403)
        self.assertFalse(self.action("workspaces")["deliberations"])
        marker.unlink()
        for path in [self.root/"personal.json", self.root/"organization"/"roster-v1.json",
                     self.root/"organization"/"organization.json", self.host.root.parent/".owner",
                     self.host.root.parent/"authority.json", next((self.host.root/".decisions").glob("*.sqlite"))]:
            with self.subTest(path=path.name):
                saved = path.with_suffix(path.suffix+".bak")
                path.rename(saved)
                try:
                    with self.assertRaises((Refusal, ValueError, OSError)):
                        personal_space.open_space(self.root)
                    self.assertFalse(path.exists())
                finally:
                    saved.rename(path)
        (self.host.root.parent/"REVOKED").touch()
        self.assertFalse(_eligible(self.host))
        self.action("directory", status=403)
        self.action("workspaces", status=403)
        with self.assertRaises((Refusal, ValueError)):
            personal_space.open_space(self.root)

    def test_observed_revoke_rotates_all_local_draft_partitions_once(self):
        wb=self.host.workbench
        previous=self.action("workspaces")["session"]
        def open_box():
            key=session_reuse.issue()
            self.addCleanup(session_reuse.revoke,key)
            headers={"Cookie":session_reuse.COOKIE+"="+key}
            self.assertTrue(session_reuse.draft_key(headers,wb) is not None)
            return headers,session_reuse.delivery_box(headers,wb)
        boxes=[open_box(),open_box()]
        self.assertTrue(boxes[0][1] and boxes[0][1]!=boxes[1][1])
        revoked=self.host.root.parent/"DELIBERATIONS_REVOKED"
        revoked.touch()
        self.assertFalse(self.action("workspaces")["deliberations"])
        after=wb.session
        self.assertNotEqual(after,previous)
        self.assertEqual(self.action("workspaces")["session"],after)
        for headers,_ in boxes:
            self.assertIsNone(session_reuse.delivery_box(headers,wb))
        revoked.unlink()
        self.assertTrue(self.action("workspaces")["deliberations"])
        self.assertEqual(self.action("workspaces")["session"],after)
        for headers,old in boxes:
            self.assertTrue(session_reuse.draft_key(headers,wb) is not None)
            self.assertTrue(session_reuse.delivery_box(headers,wb)!=old)

    def test_existing_unrelated_directory_is_not_a_new_space(self):
        when = (self.root/"personal.json").read_bytes()
        with self.assertRaises((Refusal, ValueError, OSError)):
            personal_space.open_space(self.root, create=True)
        self.assertEqual((self.root/"personal.json").read_bytes(), when)
        with TemporaryDirectory() as home:
            location = Path(home)
            (location/"project.json").write_text("{}")
            with self.assertRaises((Refusal, ValueError, OSError)):
                personal_space.open_space(location, create=True)
            self.assertEqual([p.name for p in location.iterdir()], ["project.json"])
