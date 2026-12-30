"""Offline CLI regressions for helpers in a clean extracted tree. No model, account or server."""
from hashlib import sha256
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

SCRIPTS = Path(__file__).resolve().parent
sys.path.insert(0, str(SCRIPTS))
from zhan_local_kit import MODULES, ORDER_MODULES
import test_zhan_freshness_probe as freshness


ENTRY = ("scripts/learning_loop.py", "scripts/export_orca_evidence.py", "scripts/zhan_change_proof.py",
         "tools/zhan_freshness_probe.py", "tools/local_issue_intake.py", "tools/pull_issue_intake.py")


class PackagedPaths(unittest.TestCase):
    def setUp(self):
        self.home = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.kit = self.home / "installed" / "zhan-project"
        self.kit.mkdir(parents=True, mode=0o700)
        self.private = self.kit.parent / "zhan-project-private"
        self.private.mkdir(mode=0o700)
        self.alias = self.home / "alias"
        self.alias.symlink_to(self.kit, target_is_directory=True)
        # Copy the package's module lists. Nothing links back to the checkout.
        for groups, prefix in ((MODULES, "backend"), (ORDER_MODULES, "")):
            for folder, names in groups.items():
                for name in names.split():
                    path = Path(prefix) / folder / (name + ".py")
                    self.copy(path, path)
        for name in ("change_proof", "text_scope", "work_order"):
            path = Path("backend/stage_e") / (name + ".py")
            self.copy(path, path)
        for path in (*ENTRY, "tools/zhan_intake_export.py"):
            self.copy("scripts/" + Path(path).name, path)
        for path in ("scripts/zhan_review_order.py","backend/verification/review_mandate.py",
                     "backend/verification/review_live.py","backend/crewvela/crewvela_adapter.py","backend/hud/quota.py"):
            self.copy(path,path)
        self.copy("scripts/zhan_project.py", "start.py")
        self.copy("docs/batch2/ports.json", "docs/batch2/ports.json")
        (self.kit / "manifest.json").write_text(json.dumps({"sha256": self.tree()}))
        self.before = self.tree()

    def copy(self, src, dst):
        out = self.kit / dst
        out.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        shutil.copyfile(SCRIPTS.parent / src, out)

    def tree(self):
        return {str(p.relative_to(self.kit)): sha256(p.read_bytes()).hexdigest() if p.is_file() else None
                for p in self.kit.rglob("*")}

    def cli(self, entry, *args, code=0):
        # Omit -B deliberately. Even asking for help must leave a sealed tree unchanged.
        result = subprocess.run([sys.executable, "-I", entry, *args], cwd=self.kit, timeout=30,
                                env=dict(PATH=os.defpath, HOME=str(self.home), TMPDIR=str(self.home), LANG="C.UTF-8"),
                                stdin=subprocess.DEVNULL, capture_output=True, text=True)
        self.assertEqual(result.returncode, code, result.stderr[:500])
        self.assertEqual(self.tree(), self.before)
        return result.stdout + result.stderr

    def test_installed_adapter_is_not_the_legacy_client(self):
        for entry in ("backend/hud/quota.py","backend/crewvela/crewvela_adapter.py"):
            self.assertIn("安装版请在 V9",self.cli(entry,"--help",code=1))

    def test_rehearsal_never_writes_into_install(self):
        for data,record in ((self.kit/"data",self.private/"review"),(self.private/"data",self.alias/"review")):
            reply=self.cli("scripts/zhan_review_order.py","--allow","costs","--member","local-check",
                           "--originals",self.private,"--data",data,"--output",record,code=1)
            self.assertIn("放在安装包外",reply)
            self.assertFalse(record.exists() or data.exists())

    def test_help_does_not_add_bytecode(self):
        for entry in ENTRY:
            with self.subTest(entry=entry):
                self.assertIn("--help", self.cli(entry, "--help"))

    def test_learning_store_memory_and_selftest(self):
        learn = ENTRY[0]
        store = self.private / "store"
        for opts in ([], ["--store", self.alias / "candidate"], ["--repo-root", self.kit / "scripts"]):
            self.assertIn("安装包外", self.cli(learn, *opts, "eval-run", code=1))
        data = dict(trigger="review_reject", author="gongbu", fact="检查发现错误", lesson="先核对原件",
                    target="专业记忆:MEMORY.md", scope="交付", expiry="下次复审", evidence=["proof.md"])
        (self.private / "proof.md").write_text("检查原件")
        base = (learn, "--store", store, "--repo-root", self.private)
        cid = json.loads(self.cli(*base, "propose", "--data", json.dumps(data)))["id"]
        self.cli(*base, "review", "--id", cid, "--reviewer", "xingbu", "--decision", "pass", "--reason", "有依据")
        apply = ("apply", "--id", cid)
        self.assertIn("安装包外", self.cli(learn, "--store", store, *apply, code=1))
        self.assertIn("安装包外", self.cli(learn, "--store", store, "--repo-root", self.kit.parent, *apply,
                                          "--memory", "zhan-project/MEMORY.md", code=1))
        self.cli(*base, *apply)
        self.assertIn(cid, (self.private / "MEMORY.md").read_text())
        self.cli(learn, "selftest")

    def test_learning_lock_log_and_nested_baseline_stay_outside(self):
        for name, op in ((".lock", "eval-run"), ("routine-log.jsonl", "routine")):
            store = self.private / op
            store.mkdir()
            (store / name).symlink_to(self.kit / name)
            self.assertIn("安装包外", self.cli(ENTRY[0], "--store", store, op, code=1))
        base = (ENTRY[0], "--store", self.kit.parent, "--repo-root", self.private)
        (self.private / "note.md").write_text("已核对")
        self.cli(*base, "eval-add", "--scenario", "记录", "--expected", "已核对", "--check-type", "file_contains",
                 "--target-file", "note.md", "--pattern", "已核对", "--source-event", "离线记录")
        flags = ("eval-run", "--write-baseline", "--baseline-reviewer", "xingbu", "--baseline-reason", "初审")
        self.assertIn("安装包外", self.cli(*base, *flags, "--baseline", self.kit / "baseline.json", code=1))
        self.cli(*base, *flags, "--baseline", self.private / "baseline.json")
        self.assertTrue((self.private / "baseline.json").is_file())

    def test_freshness_report_private_and_outside(self):
        files = freshness.Freshness()
        files.setUp()
        self.addCleanup(files.doCleanups)
        base = (ENTRY[3], "--space-work", files.work, "--data", files.data, "--public", files.public, "--output")
        for folder in (self.kit, self.alias):
            self.cli(*base, folder / files.out.name, code=2)
        self.cli(*base, files.out)
        self.assertEqual(files.out.stat().st_mode & 0o777, 0o600)

    def test_evidence_paths_rejected_before_reading_missing_materials(self):
        cases = ((ENTRY[1], "--isolated-root", self.private, "--goal", "demo", "--out"),
                 (ENTRY[2], "--trusted", "public.json", "pack", "--trial", "trial.json", "--checks", "check.json",
                  "--evidence", "evidence.json", "--changes", "changes.zip", "--output"))
        for cmd in cases:
            for folder in (self.kit, self.alias, self.private / ".." / self.kit.name, Path(".")):
                target = folder if cmd[0] == ENTRY[1] else folder / "proof.zip"
                self.assertIn("安装包外", self.cli(*cmd, target, code=1))
            target = self.kit.parent if cmd[0] == ENTRY[1] else self.private / "proof.zip"
            self.assertNotIn("安装包外", self.cli(*cmd, target, code=1))


if __name__ == "__main__":
    unittest.main()
