"""Cold restart from disk with current local Git tracking refs, offline and unsigned."""
from hashlib import sha256
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch


GOAL = "比较方案A、方案B和方案C的本地检索效果，给出选型建议，定稿前请我确认"


def prepare(root):
    from stage_e import control
    from stage_e.orchestrator import Workbench

    wb = Workbench(root)
    view = wb.submit(GOAL)
    if view["status"] != "awaiting_decision":
        raise RuntimeError(view["status"])
    gid = view["id"]
    control.pause(wb, gid)
    control.decide(wb, gid, "d-decide", "approved")
    print(gid)


class CurrentHandoff(TestCase):
    def test_resume_after_producer_exits(self):
        root = Path(self.enterContext(TemporaryDirectory()))
        self.enterContext(patch.dict(os.environ, CONSOLE_DATA_DIR=str(root / "data"),
                                    GENAI_SPANS_DB=str(root / "spans.sqlite3"),
                                    STAGE_E_MODEL_ROUTE_FILE="", STAGE_E_MODEL_ALLOW_PAID="0"))
        from stage_e import control, handoff
        from stage_e.orchestrator import Workbench

        repo = Path(handoff.__file__).resolve().parents[2]
        env = dict(os.environ, PYTHONPATH=str(repo / "backend"))
        workspace = root / "workbench"
        gid = subprocess.check_output([sys.executable, __file__, str(workspace)],
                                      env=env, text=True, timeout=90).strip()
        wb = Workbench(workspace)
        before = wb.meta(gid)
        self.assertTrue(before["paused"])
        self.assertNotIn("deliver", before["receipts"])
        for probe in ("probe-1", "probe-2", "probe-3"):
            self.assertEqual(before["receipts"][probe]["sandbox"], "bwrap")
        view = handoff.cold_handoff(wb, gid)
        entry = view["handoff"]
        self.assertEqual(view["status"], "paused")
        self.assertTrue(entry["chainOk"])
        self.assertFalse(entry["userExplanationRequired"])
        self.assertEqual(entry["drift"], [])
        self.assertEqual(entry["rerunCompletedUnits"], [])
        self.assertNotEqual(entry["fromSession"], entry["toSession"])
        self.assertEqual(entry["capsuleIntegrity"], before["capsule"]["integrity"])
        fresh = Workbench(workspace)
        final = control.resume_goal(fresh, gid)
        self.assertEqual(final["status"], "completed")
        after = fresh.meta(gid)
        self.assertFalse(after["modelCalls"])
        for unit, receipt in before["receipts"].items():
            self.assertEqual(after["attempts"][unit], before["attempts"][unit])
            self.assertEqual(after["receipts"][unit], receipt)
        self.assertEqual(after["receipts"]["deliver"]["sandbox"], "bwrap")
        self.assertEqual(after["receipts"]["review"]["status"], "succeeded")
        goal = fresh.gdir(gid)
        self.assertIn(GOAL, (goal / "files" / after["deliverable"]).read_text())
        capsule = handoff.resume_mod.load_latest(goal / "continuity")
        self.assertEqual(capsule["integrity"], after["capsule"]["integrity"])
        sources = {f["ref"]: f["sha256"] for f in capsule["workbench"]["sourceFingerprints"]}
        # meta.json gains its capsule pointer after sealing. Check the stable source files.
        for ref in ("kernel-plan.json", "kernel-state.json", "org/organization-state.json"):
            self.assertEqual(sha256((goal / ref).read_bytes()).hexdigest(), sources[ref])
        self.assertIn(after["deliverable"], [a["path"] for a in capsule["artifacts"]])
        for artifact in capsule["artifacts"]:
            data = (goal / "files" / artifact["path"]).read_bytes()
            self.assertEqual(sha256(data).hexdigest(), artifact["sha256"])
        report = handoff.independent_verify(fresh, gid)
        self.assertEqual(report, json.loads((goal / "verification-report.json").read_text()))
        self.assertEqual(report["verifiedCapsule"], capsule["integrity"])
        self.assertTrue(report["task_passed"])
        self.assertTrue(report["integrity_passed"], report["failing"])
        evidence = report["workbench"]
        self.assertEqual(evidence["extraPaidSpendUsd"], 0)
        self.assertEqual(evidence["runtimeReceipts"], len(after["receipts"]))
        # Enumerate Git's local tracking refs independently of the verifier's rev-parse.
        lines = subprocess.check_output(
            ["git", "for-each-ref", "--format=%(refname:strip=2) %(objectname)", "refs/remotes/origin"],
            cwd=repo, text=True).splitlines()
        refs = dict(line.split() for line in lines)
        expected = {k: refs.get(k, "") for k in ("origin/main", "origin/task/d3-muse-validation", "origin/HEAD")}
        self.assertEqual(evidence["remoteRefs"], expected)
        self.assertCountEqual(evidence["missingRemoteRefs"], [k for k, value in expected.items() if not value])
        self.assertEqual(evidence["head"], subprocess.check_output(
            ["git", "show", "-s", "--format=%H", "HEAD"], cwd=repo, text=True).strip())


if __name__ == "__main__":
    prepare(Path(sys.argv[1]))
