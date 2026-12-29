"""Delivery stages consume owner projections. They do not write or replace any workflow fact."""
from copy import deepcopy
from unittest import TestCase

from . import test_fixed_roster
from .project_acceptance import delivery_progress
from .project_intent import DUPLICATES


class DeliveryCount(TestCase):
    def check(self, view, expected):
        original = deepcopy(view)
        delivery_progress(view)
        p = view["projectDelivery"].get("progress")
        if expected is None:
            self.assertIsNone(p)
        else:
            self.assertEqual(p["done"],expected)
            self.assertEqual(len(set(p["steps"])),5)
        view["projectDelivery"].pop("progress",None)
        original["projectDelivery"].pop("progress",None)
        self.assertEqual(view,original)

    def test_actual_unreviewed_inputs(self):
        f = test_fixed_roster.FixedRoster()
        self.addCleanup(f.doCleanups)
        f.setUp()
        host = f.open("progress",2,duplicates=True)
        job = host.submit_text(DUPLICATES,request_id="progress-check")
        if job["status"]=="running":
            self.assertEqual(job["projectDelivery"]["progress"]["done"],1)
            job=host.advance(job["id"])
        self.assertEqual(job["status"],"awaiting_review")
        self.assertEqual(job["projectDelivery"]["progress"]["done"],2)
        self.check(job,2)
        self.assertFalse(job["projectDelivery"]["accepted"])
        work = job["projectDelivery"]["work"]
        work["unsettled"]=True
        self.check(job,None)
        work.update(unsettled=False,summaryReady=True,pendingInputs=0,pendingSummary=True)
        self.check(job,3)
        job.update(status="completed")
        self.check(job,None)
        work.update(pendingSummary=False)
        self.check(job,4)
        job["projectDelivery"]["verified"] = True
        self.check(job,None)
        job.update(task_passed=True,integrity_passed=True)
        self.check(job,5)

    def test_only_current_version_receives_credit(self):
        state = dict(verified=False,accepted=False)
        dev = dict(phase="queued")
        view = dict(status="running",development=dev,projectDelivery=state)
        self.check(view,1)
        dev.update(phase="trial")
        self.check(view,None)
        dev.update(paths=["index.tsx"])
        self.check(view,2)
        dev.update(phase="revision",feedback="有一项没有达到")
        self.check(view,1)
        dev.update(phase="preparing",attempt=2)
        self.check(view,1)
        dev.update(phase="changing")
        self.check(view,None)
        dev.update(review="功能独审通过")
        self.check(view,3)
        dev.update(phase="review")
        view.update(status="awaiting_review")
        self.check(view,3)
        dev.update(phase="verification")
        view.update(status="completed")
        self.check(view,4)
        dev.update(phase="delivery")
        view.update(task_passed=True,integrity_passed=True)
        state.update(verified=True)
        self.check(view,5)
        for field in ("releaseChanged","attention","checkFailed"):
            self.check(dict(view,projectDelivery=dict(state,**{field:True})),None)
        for altered in (dict(paused=True),dict(status="blocked"),dict(integrity_passed=False),
                        dict(task_passed=False),dict(unknownUnits=["write"])):
            self.check(dict(view,**altered),None)
        self.assertFalse(state["accepted"])
