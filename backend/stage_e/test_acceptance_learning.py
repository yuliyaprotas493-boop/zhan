"""Lifecycle tests using the established synthetic review fixture, never signing."""
from unittest import TestCase
from unittest.mock import patch
from . import test_project_host
from .project_acceptance import accept
from .project_verification import verify


class AcceptanceLearning(TestCase):
    def setUp(self):
        self.p = p = test_project_host.Project()
        p.setUp()
        self.addCleanup(p.doCleanups)
        p.signed = True
        p.inventory(2, 2)
        self.host = p.core
        self.host.accept_retain = lambda *_: True
        view = p.core.submit(p.ref, request_id="learning")
        self.gid = view["id"]
        self.sha = view["capsuleIntegrity"]
        self.assertEqual(view["status"], "completed")
        self.assertEqual(verify(self.host, self.gid, refresh=True)["verdict"], "PASS")
        self.assertEqual(self.rows(), [])

    def rows(self):
        return self.p.db.list_experiences(self.p.lead, "p", include_candidates=True)

    def test_resume_after_member_commit_before_progress(self):
        learn = self.host.learn
        def lost_ack(*args, **kwargs):
            result = learn(*args, **kwargs)
            if result.startswith("exp_"):
                raise OSError("lost acknowledgement")
            return result
        with patch.object(self.host, "learn", lost_ack), self.assertRaises(OSError):
            accept(self.host, self.gid, self.sha)
        partial = self.host.view(self.gid)["projectDelivery"]
        self.assertTrue(partial["accepted"] and partial["pending"])
        self.assertEqual(len(self.rows()), 1)
        state = accept(self.host, self.gid, self.sha)["projectDelivery"]
        self.assertFalse(state["pending"])
        self.assertEqual(state["learned"], 1)
        self.assertEqual([x["status"] for x in self.rows()], ["candidate"])
        self.assertFalse(self.p.db.list_experiences(self.p.lead, "p"))

    def test_learning_permission_separate_from_acceptance(self):
        self.host.accept_retain = lambda *_: False
        state = accept(self.host, self.gid, self.sha)["projectDelivery"]
        self.assertTrue(state["accepted"])
        self.assertEqual(state["learned"], 0)
        self.assertEqual(self.rows(), [])
