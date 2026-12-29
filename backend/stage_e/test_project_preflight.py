"""Launch boundary only. Temporary local Git trees, no model, server or live project."""
from contextlib import redirect_stderr
from io import StringIO
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
from unittest import TestCase, mock

from . import development, planner, project_server as server
from .continuity import test_trial, verify


class ReachedSetup(Exception):
    """Stop at ordinary engine configuration or project setup, before either is run."""


class ProjectPreflight(TestCase):
    def setUp(self):
        self.tmp = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.repo, self.workspace = self.tmp/"app", self.tmp/"work"
        self.repo.mkdir()
        self.enterContext(mock.patch.object(planner, "REPO", self.repo))
        self.enterContext(mock.patch.dict(os.environ, {
            "GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": os.devnull,
            "GIT_CEILING_DIRECTORIES": str(self.tmp), "GIT_TERMINAL_PROMPT": "0",
        }))
        for key in ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE", "GIT_OPTIONAL_LOCKS"):
            os.environ.pop(key, None)
        self.configure = self.enterContext(mock.patch.object(development, "configuration", side_effect=ReachedSetup))
        self.open_project = self.enterContext(mock.patch.object(server, "open_project", side_effect=ReachedSetup))
        self.reviewer = self.tmp/"reviewer.json"
        self.reviewer.write_text("{}")

    def git(self, *args):
        subprocess.run(["git", "-C", str(self.repo), "-c", "user.name=Testing", "-c",
                        "user.email=test@example.invalid", *args], capture_output=True, check=True, timeout=10)

    def commit(self):
        self.git("init", "-q", "-b", "another-branch")
        (self.repo/"file").write_text("base")
        self.git("add", "file")
        self.git("commit", "--no-gpg-sign", "-qm", "fixture")

    def launch(self, *, development_mode=True, trial=None, blocked=False):
        argv = ["project_server", "--workspace", str(self.workspace), "--project", str(self.tmp/"source"),
                "--reviewer", str(self.reviewer)]
        if development_mode:
            argv.extend(["--develop", str(self.tmp/"engine")])
        if trial is not None:
            argv.append("--rehearsal")
        out = StringIO()
        with redirect_stderr(out), mock.patch.object(sys, "argv", argv):
            with self.assertRaises(SystemExit if blocked else ReachedSetup) as stopped:
                server.main(trial=trial)
            if blocked:
                self.assertEqual(stopped.exception.code, 2)
        return out.getvalue()

    def assert_boundary(self, expected):
        report = verify.verify({"repo": str(self.repo), "allowed_write_roots": [], "commands": []})
        self.assertEqual("authorization_boundary" not in report["failing"], expected)
        self.assertEqual(server._development_issue() is None, expected)

    def test_unversioned_or_empty_checkout_blocks_before_new_workspace(self):
        self.reviewer.unlink()  # No reviewer or project read should be needed.
        for mode in ("archive", "no HEAD"):
            with self.subTest(mode=mode):
                if mode == "no HEAD":
                    self.git("init", "-q", "-b", "empty")
                self.assert_boundary(False)
                warning = self.launch(blocked=True)
                self.assertIn("Git", warning)
                self.assertIn("未调用模型", warning)
                self.assertFalse(self.workspace.exists())
                self.assertNotIn("GIT_OPTIONAL_LOCKS", os.environ)
        self.configure.assert_not_called()
        self.open_project.assert_not_called()

    def test_no_extra_branch_cleanliness_remote_or_git_directory_requirement(self):
        self.commit()
        for branch in verify.PROTECTED_BRANCHES:
            self.git("branch", "-m", branch)
            self.assert_boundary(False)
            self.assertIn("受保护", self.launch(blocked=True))
        self.git("branch", "-m", "local-work")
        (self.repo/"untracked").write_text("not part of the program")
        self.assert_boundary(True)
        self.assertEqual(self.launch(), "")
        worktree = self.tmp/"detached"
        self.git("worktree", "add", "--detach", str(worktree), "HEAD")
        self.assertTrue((worktree/".git").is_file())
        with mock.patch.object(planner, "REPO", worktree):
            self.assertEqual(self.launch(), "")

    def test_index_not_refreshed_and_environment_restored(self):
        self.commit()
        index = self.repo/".git/index"
        before = index.stat()
        os.utime(self.repo/"file", (100, 100))
        os.environ["GIT_OPTIONAL_LOCKS"] = "1"
        self.assertEqual(self.launch(), "")
        after = index.stat()
        self.assertEqual((before.st_ino, before.st_mtime_ns), (after.st_ino, after.st_mtime_ns))
        self.assertEqual(os.environ["GIT_OPTIONAL_LOCKS"], "1")
        with mock.patch.dict(os.environ, {"PATH": str(self.tmp)}):
            self.assertIn("Git", self.launch(blocked=True))
        self.assertEqual(os.environ["GIT_OPTIONAL_LOCKS"], "1")

    def test_checkout_changed_during_check_and_status_timeout(self):
        self.commit()
        measure = verify._git_status_paths

        def changing(repo):
            snapshot = measure(repo)
            (self.repo/"file").write_text("changed")
            return snapshot

        with mock.patch.object(verify, "_git_status_paths", side_effect=changing):
            self.assertIn("发生了变化", self.launch(blocked=True))
        with mock.patch.object(verify, "_git_status_paths", side_effect=subprocess.TimeoutExpired("git", 30)):
            self.assertIn("Git", self.launch(blocked=True))
        self.assertNotIn("GIT_OPTIONAL_LOCKS", os.environ)
        self.assertEqual(self.launch(), "")

    def test_prior_workspace_warns_and_keeps_original_authority_checks(self):
        self.workspace.mkdir()
        (self.workspace/"order.json").touch()
        with self.assertRaisesRegex(ValueError, "missing authority"):
            self.launch()
        for name in ("authority.json", ".owner"):
            (self.workspace/name).touch()
        warning = self.launch()
        self.assertIn("可能自动继续", warning)
        self.assertIn("重新核验", warning)
        self.configure.assert_called_once()
        self.commit()
        self.assertEqual(self.launch(), "")

    def test_ordinary_mode_and_intact_trial_do_not_need_git(self):
        fixture = test_trial.TrustedTrial()
        self.addCleanup(fixture.doCleanups)
        fixture.setUp()
        with mock.patch.object(server, "_development_issue", side_effect=AssertionError):
            self.assertEqual(self.launch(development_mode=False), "")
            self.open_project.assert_called_once()
            with mock.patch.object(planner, "REPO", fixture.root):
                self.assertEqual(self.launch(trial=fixture.seal), "")
                self.configure.assert_called_once()
                (fixture.root/"extra").touch()
                self.assertIn("invalid packaged trial", self.launch(trial=fixture.seal, blocked=True))
