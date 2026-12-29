"""Exercise actual Git in a disposable owner directory, with no inherited Git config."""
from concurrent.futures import ThreadPoolExecutor
import os
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
import threading
import unittest
from unittest.mock import patch

from . import project_git as engine


class LocalWorktrees(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.binding = "f"*64
        self.home = self.root/self.binding
        self.files = {"测试/同一份.txt": "签收\r\n".encode(), "a b.md": b"data 0\ndone\n"}
        self.repo = self.home/"repo.git"

    def apply(self, operation="list", station=0, verify=lambda: None, *, expected=None):
        return engine.operate(self.root,self.binding,self.files,operation,station,verify,expected=expected)

    def test_stale_preview(self):
        empty = self.apply()
        with self.assertRaises(ValueError):
            self.apply("create",1,expected=dict(empty,available=False))
        self.assertFalse(self.home.exists())
        self.apply("create",1,expected=empty)
        old = self.apply()
        (self.home/"w-1"/"a b.md").write_text("another saved version")
        self.git(1,"commit","-am","local edit")
        current = self.apply()
        self.assertFalse(current["stations"][0]["dirty"])
        self.assertNotEqual(old["stations"][0]["head"],current["stations"][0]["head"])
        with self.assertRaises(ValueError):
            self.apply("archive",1,expected=old)
        self.assertEqual(self.apply(),current)
        self.assertEqual(self.apply("archive",1,expected=current)["stations"][0]["state"],"archived")

    def test_withdraw_during_last_check(self):
        preview = self.apply("create",1)
        original = engine._row
        withdrawn = False
        def observe(*args, **kwargs):
            nonlocal withdrawn
            row = original(*args, **kwargs)
            if kwargs.get("publishing"):
                withdrawn = True
            return row
        def verify():
            if withdrawn:
                raise PermissionError("withdrawn")
        with patch.object(engine,"_row",observe), self.assertRaises(PermissionError):
            self.apply("archive",1,verify,expected=preview)
        self.assertEqual(self.apply(),preview)

    def git(self, n, *args):
        return subprocess.run(["/usr/bin/git","-c","user.name=Local","-c","user.email=test@zhan.invalid",
                                "-c","core.hooksPath=/dev/null",*args],cwd=self.home/f"w-{n}",
                              env=engine._ENV, capture_output=True, timeout=10, check=True).stdout

    def test_two_workers(self):
        self.assertEqual(self.apply(), dict(available=True, base=None, stations=[]))
        self.assertFalse(self.home.exists())
        barrier = threading.Barrier(2, timeout=15)
        def create(n):
            barrier.wait()
            return self.apply("create",n)
        def commit(n):
            path = self.home/f"w-{n}"/"测试/同一份.txt"
            self.assertEqual(path.read_bytes(),self.files["测试/同一份.txt"])
            path.write_text(str(n))
            self.git(n, "add", "--", "测试/同一份.txt")
            barrier.wait()
            self.git(n, "commit", "-m", str(n))
            return self.git(n, "rev-parse", "HEAD").decode().strip()
        with ThreadPoolExecutor(2) as pool:
            first, second = pool.map(create, (1, 2))
            self.assertEqual(first["base"],second["base"])
            before = self.apply()
            self.assertEqual(before,self.apply("create",1))
            heads = list(pool.map(commit, (1, 2)))
        self.assertNotEqual(*heads)
        result = self.apply()
        self.assertEqual(result["base"], before["base"])
        for i, row in enumerate(result["stations"], 1):
            self.assertEqual(row, dict(number=i,state="ready",branch=f"zhan/w-{i}",head=heads[i-1],
                                       dirty=False,ahead=1,path=str(self.home/f"w-{i}")))
            self.assertEqual(self.git(i,"show","HEAD:测试/同一份.txt"),str(i).encode())
            self.assertEqual(self.git(i,"show","zhan/base:测试/同一份.txt"),self.files["测试/同一份.txt"])
        archived = self.apply("archive",1)
        self.assertEqual(archived["stations"][0], dict(result["stations"][0],state="archived"))
        self.assertEqual(archived,self.apply("archive",1))
        self.assertEqual(archived,self.apply("create",1))
        self.assertEqual(result,self.apply("restore",1))
        self.assertEqual(result,self.apply("restore",1))

    def test_drafts_and_misleading_index(self):
        self.apply("create",1)
        draft = self.home/"w-1"/"a b.md"
        def dirty():
            row, = self.apply()["stations"]
            self.assertEqual((row["state"],row["dirty"]),("ready",True))
            with self.assertRaises(ValueError):
                self.apply("archive",1)
            self.assertTrue((self.home/"w-1.ready").is_file())
        extra = self.home/"w-1"/"draft.md"
        extra.write_text("untracked")
        dirty()
        extra.rename(draft)
        dirty()
        self.git(1,"add","--","a b.md")
        dirty()
        self.git(1,"commit","-m","saved")
        self.git(1,"update-index","--assume-unchanged","a b.md")
        draft.write_text("hidden")
        self.assertEqual(self.apply()["stations"][0]["state"],"changed")
        with self.assertRaises(ValueError):
            self.apply("archive",1)
        self.assertEqual(draft.read_text(),"hidden")

    def test_binding_and_git_metadata(self):
        normal = self.apply("create",1)
        def blocked():
            row, = self.apply()["stations"]
            self.assertEqual(row["state"],"changed")
            self.assertIsNone(row["path"])
            with self.assertRaises(ValueError):
                self.apply("archive",1)
        with patch.dict(self.files,{"a b.md":b"different"}):
            blocked()
        for path, extra in ((self.repo/"config",b"[core]\n\tfsmonitor = /bin/false\n"),
                            (self.home/"w-1"/".git",b"x"),
                            (self.repo/"worktrees/w-1/HEAD",b"x"),
                            (self.repo/"worktrees/w-1/gitdir",b"x")):
            original = path.read_bytes()
            path.write_bytes(original+extra)
            blocked()
            path.write_bytes(original)
        self.assertEqual(self.apply(),normal)
        self.git(1,"checkout","-b","another")
        blocked()

    def test_no_links(self):
        self.apply("create",1)
        extra = self.home/"w-1"/"link"
        extra.symlink_to(self.root)
        self.assertEqual(self.apply()["stations"][0]["state"],"changed")
        with self.assertRaises(ValueError):
            self.apply("archive",1)
        self.assertTrue(extra.is_symlink())
        (self.repo/"objects/info/alternates").symlink_to(self.root)
        with patch.object(engine, "_git", side_effect=AssertionError):
            self.assertIsNone(self.apply()["base"])
            with self.assertRaises(ValueError):
                self.apply("create",2)

    def test_preserve_interrupted_creation(self):
        def revoke():
            if (self.home/"w-1"/".git").exists():
                raise PermissionError("withdrawn")
        with self.assertRaises(PermissionError):
            self.apply("create",1,revoke)
        path = self.home/"w-1"/"a b.md"
        path.write_text("owned draft")
        row, = self.apply()["stations"]
        self.assertEqual(row["state"],"incomplete")
        for operation in ("create","archive","restore"):
            with self.assertRaises(ValueError):
                self.apply(operation,1)
        self.assertEqual(path.read_text(),"owned draft")

    def test_scoping(self):
        for op, number in (("list",1),("restore",0),("archive",9),("create",True),("delete",1)):
            with self.assertRaises(ValueError):
                self.apply(op,number)
        self.assertEqual(list(self.root.iterdir()),[])
        with patch.object(engine, "available", return_value=False):
            self.assertEqual(self.apply(),dict(available=False,base=None,stations=[]))
            with self.assertRaises(ValueError):
                self.apply("create",1)
        with patch.dict(os.environ,{"GIT_DIR":str(self.root),"HOME":str(self.root),
                                    "GIT_CONFIG_COUNT":"6","GIT_INDEX_FILE":str(self.root/"oops"),
                                    "GIT_ALTERNATE_OBJECT_DIRECTORIES":str(self.root/"objects")}):
            self.apply("create",8)
        self.assertEqual(list(self.root.iterdir()),[self.home])
        self.assertEqual(self.apply()["stations"][0]["number"],8)

    def test_verify_before_archiving(self):
        self.apply("create",1)
        draft = self.home/"w-1"/"a b.md"
        checks = 0
        def edit():
            nonlocal checks
            checks += 1
            if checks == 2:
                draft.write_text("late edit")
        with self.assertRaises(ValueError):
            self.apply("archive",1,edit)
        self.assertEqual(draft.read_text(),"late edit")
        row, = self.apply()["stations"]
        self.assertEqual((row["state"],row["dirty"]),("ready",True))

    def test_alias_and_wrong_history(self):
        self.apply("create",1)
        ref = self.repo/"refs/heads/zhan/w-1"
        initial = ref.read_bytes()
        ref.write_bytes(b"ref: refs/heads/zhan/base\n")
        self.assertEqual(self.apply()["stations"][0]["state"],"changed")
        ref.write_bytes(initial)
        unrelated = self.git(1,"commit-tree","HEAD^{tree}","-m","different root").strip()
        ref.write_bytes(unrelated+b"\n")
        self.assertEqual(self.apply()["stations"][0]["state"],"changed")
        with self.assertRaises(ValueError):
            self.apply("archive",1)
        self.assertEqual(ref.read_bytes(),unrelated+b"\n")

    def interrupt(self, marker):
        def stop():
            if marker.exists():
                raise PermissionError("withdrawn")
        with self.assertRaises(PermissionError):
            self.apply("create",1,stop)
        current = self.apply()
        self.assertEqual(current["stations"][0]["state"], "incomplete")
        return current

    def test_marker_recovery(self):
        current = self.interrupt(self.home/"w-1.incomplete")
        self.assertFalse(self.repo.exists())
        extra = self.home/"another"
        extra.write_bytes(b"preserve")
        with self.assertRaises(ValueError):
            self.apply("recover",1,expected=current)
        self.assertFalse(self.repo.exists())
        extra.rename(self.root/"another")
        result = self.apply("recover",1,expected=current)
        self.assertEqual(result["stations"][0]["state"],"ready")
        self.assertEqual(result["stations"][0]["head"],result["base"])
        with self.assertRaises(ValueError):
            self.apply("recover",1)

    def test_incomplete_repository(self):
        current = self.interrupt(self.repo/"config")
        self.assertIsNone(current["base"])
        before = set(self.repo.iterdir())
        with self.assertRaises(ValueError):
            self.apply("recover",1,expected=current)
        self.assertEqual(set(self.repo.iterdir()),before)
        self.assertEqual(self.apply(),current)

    def test_recover_before_checkout(self):
        original = engine._git
        def stop(repo, *args, **kwargs):
            if args[:2] == ("worktree","add"):
                raise PermissionError("withdrawn")
            return original(repo,*args,**kwargs)
        with patch.object(engine,"_git",stop), self.assertRaises(PermissionError):
            self.apply("create",1)
        self.assertFalse((self.home/"w-1").exists())
        current = self.apply()
        self.assertIsNotNone(current["base"])
        row, = self.apply("recover",1,expected=current)["stations"]
        self.assertEqual((row["state"],row["head"]),("ready",current["base"]))

    def test_recover_only_publishes(self):
        tree = self.home/"w-1"
        current = self.interrupt(tree/".git")
        draft = tree/"a b.md"
        identity = (tree.stat().st_ino,draft.stat().st_ino,draft.stat().st_mtime_ns)
        original = engine._git
        def observe(repo, *args, **kwargs):
            self.assertNotIn(args[0], {"init","worktree","fast-import"})
            return original(repo,*args,**kwargs)
        with patch.object(engine,"_git",observe):
            row, = self.apply("recover",1,expected=current)["stations"]
        self.assertEqual(row["state"],"ready")
        self.assertEqual(identity,(tree.stat().st_ino,draft.stat().st_ino,draft.stat().st_mtime_ns))

    def test_interrupted_sibling(self):
        tree = self.home/"w-1"
        self.interrupt(tree/".git")
        draft = tree/"a b.md"
        draft.write_bytes(b"draft")
        with self.assertRaises(ValueError):
            self.apply("recover",1)
        result = self.apply("create",2,expected=self.apply())
        self.assertEqual([r["state"] for r in result["stations"]],["incomplete","ready"])
        self.assertEqual(draft.read_bytes(),b"draft")
        self.assertEqual((self.home/"w-2"/draft.name).read_bytes(),self.files[draft.name])
        self.git(1,"commit","-am","retain independent history")
        with self.assertRaises(ValueError):
            self.apply("recover",1)
        self.assertEqual(self.git(1,"show","HEAD:a b.md"),b"draft")
        self.git(2,"checkout","-b","unexpected")
        with self.assertRaises(ValueError):
            self.apply("create",3)
        self.assertFalse((self.home/"w-3.incomplete").exists())
