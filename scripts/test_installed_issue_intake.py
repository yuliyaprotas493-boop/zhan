"""Check the installed Linux intake helpers using only disposable signed events.

python3 -IBS scripts/test_installed_issue_intake.py --app /absolute/zhan-project/start.py [--workerd]
No browser, planner, real account or public webhook. --workerd exercises the
installed local-only self-test using the pinned official developer dependency.
"""
import argparse
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

SOURCE = Path(__file__).resolve().parent


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--app", type=Path, required=True)
    parser.add_argument("--workerd", action="store_true")
    args = parser.parse_args()
    app = args.app
    assert app.name == "start.py" and app.is_absolute() and app.resolve(strict=True) == app
    kit = app.parent
    tools = kit / "tools"
    # Reject missing, stale or linked scripts before importing any installed code.
    paths = {
        "tools/" + name: SOURCE / name
        for name in ("local_issue_intake.py", "pull_issue_intake.py", "zhan_intake_export.py")
    }
    for name in ("backend/orca/issue_event.py", "backend/batch_check.py",
                 "integrations/github-issues/worker.mjs", "integrations/github-issues/local_queue.mjs"):
        paths[name] = SOURCE.parent / name
    for name, src in paths.items():
        path = kit / name
        assert path.resolve(strict=True) == path and src.read_bytes() == path.read_bytes(), name

    sys.path.insert(0, str(tools))
    import local_issue_intake as local
    import pull_issue_intake as consumer
    import issue_event
    import zhan_intake_export as exporter

    def check_modules():
        for module in (local, consumer, issue_event, exporter):
            assert Path(module.__file__).resolve().is_relative_to(kit)
        assert local.RUNNER == kit / "integrations/github-issues/local_queue.mjs"
        assert not {"github_issue_queue", "goal_intake", "goal_planner"} & set(sys.modules)
    check_modules()

    # The fixtures import the already-loaded installed helpers. Never run
    # source-only queue/planner tests as part of the installed kit check.
    sys.path.append(str(SOURCE))
    import test_local_issue_intake as spool
    import test_pull_issue_intake as cloud
    assert spool.local is local and cloud.inbox is consumer and spool.export is exporter.export

    class Installed(unittest.TestCase):
        def run_tool(self, name, *tail, code=0):
            with tempfile.TemporaryDirectory() as tmp:
                env = dict(PATH=os.environ["PATH"], HOME=tmp, TMPDIR=tmp, LANG="C.UTF-8")
                if os.environ.get("NODE_PATH"):
                    env["NODE_PATH"] = os.environ["NODE_PATH"]
                result = subprocess.run([sys.executable, "-IBS", tools/name, *tail],
                                        capture_output=True, env=env, cwd=tmp, timeout=60)
                self.assertEqual(result.returncode, code, result.stderr[:200])
                self.assertEqual(os.listdir(tmp), [])
                return (result.stdout+result.stderr).decode()

        def test_no_configuration_or_implicit_dispatch(self):
            for name in ("pull_issue_intake.py", "local_issue_intake.py"):
                self.assertIn("--policy", self.run_tool(name, "--help"))
                self.assertNotIn("sensitive-placeholder",
                                 self.run_tool(name, "--sensitive-placeholder", code=2))
            for option in ("--credentials", "--policy", "--page"):
                self.run_tool("local_issue_intake.py", "--self-test", option, "1", code=2)

        if args.workerd:
            def test_installed_worker_queue_receipt_and_export(self):
                self.assertIn("本机自测通过。合成工单", self.run_tool("local_issue_intake.py", "--self-test"))

    suite = unittest.TestSuite(unittest.defaultTestLoader.loadTestsFromTestCase(case)
                               for case in (cloud.Intake, spool.LocalQueue, Installed))
    with patch("socket.socket.connect", side_effect=AssertionError("network disabled")):
        result = unittest.TextTestRunner(verbosity=2).run(suite)
    check_modules()
    return int(not result.wasSuccessful())


if __name__ == "__main__":
    sys.exit(main())
