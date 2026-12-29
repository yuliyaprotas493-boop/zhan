"""A partial workbench backup must never make a consumed review available again."""
from unittest import TestCase

from . import test_addendum_qa as cases, test_review_meter_qa as meter


class AddendumConflicts(TestCase):
    def setUp(self):
        t = self.t = cases.AddendumQA()
        self.addCleanup(t.doCleanups)
        t.setUp()
        t.prepare()

    def test_stale_stage_pointers_stop_preview_and_dispatch(self):
        t = self.t
        # Restore only one later workbench file. Neither reviewer has its counterpart.
        for name in ("decision-1", "proposal-2", "trial-2", "decision-2"):
            with self.subTest(name=name), meter.altered(t.f.folder / (name + ".json"), b"{}"):
                with self.assertRaises(meter.REFUSED):
                    t.read()
                t.blocked()
        t.generate.assert_not_called()
        t.m.no_release()

    def test_execution_rechecks_stage_even_after_a_clean_preview(self):
        t = self.t
        with meter.altered(t.f.folder / "decision-1.json", b"{}"):
            t.blocked()
        t.generate.assert_not_called()
        t.m.no_release()
