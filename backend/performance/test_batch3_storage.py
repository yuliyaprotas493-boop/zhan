"""Differential snapshots, isolation, transaction boundaries and damaged inputs."""
from dataclasses import replace
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from genorg.org_base import SCHEMA, _Store
from performance.atomic_state import StateJournal
from performance.indent_store import StateJson
from performance.pack import capture, materialize
from stage_g.artifacts import tree_hashes
from stage_g.org_runner import IGNORE


class Storage(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        temp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(temp.cleanup)
        cls.native = Path(temp.name).resolve()/"writer"
        lib = cls.native.with_name("indent.so")
        for name,out,flags in [("pack_writer.rs",cls.native,[]),("indent.rs",lib,["--crate-type","cdylib"])]:
            subprocess.run(["rustc","--edition=2021","-O",*flags,str(Path(__file__).with_name(name)),
                            "-o",str(out)],check=True)
        cls.fmt = StateJson(lib)

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.src = self.root/"source"
        self.src.mkdir()
        self.left,self.right = self.root/"base",self.root/"candidate"

    def test_two_copies_including_attributes(self):
        (self.src/"树").mkdir()
        for name in ["foo","树/a","empty"]:
            f = self.src/name
            f.write_bytes(b"\0x"*1000 if name!="empty" else b"")
            f.chmod(0o751)
            os.setxattr(f,"user.test",b"context")
        (self.src/"blank").mkdir()
        pack = capture(self.src,IGNORE)
        self.assertEqual(len(pack.contents),2)
        for native in [None,self.native]:
            materialize(pack,pack.key,self.left,self.right,native=native)
            for d in (self.left,self.right):
                self.assertEqual(tree_hashes(self.src),tree_hashes(d))
                self.assertTrue((d/"blank").is_dir())
                for f in ["foo","树/a","empty"]:
                    self.assertEqual((self.src/f).stat().st_mode,(d/f).stat().st_mode)
                    self.assertEqual((self.src/f).stat().st_mtime_ns,(d/f).stat().st_mtime_ns)
                    self.assertEqual(os.getxattr(d/f,"user.test"),b"context")
            (self.right/"foo").write_bytes(b"change")
            self.assertEqual((self.right/"树/a").read_bytes(),(self.left/"foo").read_bytes())
            self.assertEqual(tree_hashes(self.src),tree_hashes(self.left))
            for d in (self.left,self.right):
                shutil.rmtree(d)

    def test_pin_link_and_failure(self):
        (self.src/"a").write_bytes(b"a")
        p = capture(self.src,IGNORE)
        (self.src/"a").write_bytes(b"b")
        fresh = capture(self.src,IGNORE)
        for pack in (fresh,replace(p,contents=(b"x",))):
            with self.assertRaises(ValueError):
                materialize(pack,p.key,self.left,self.right)
        (self.src/"link").symlink_to("a")
        with self.assertRaises(ValueError):
            capture(self.src,IGNORE)
        with patch("os.write",return_value=0),self.assertRaises(OSError):
            materialize(p,p.key,self.left,self.right)
        self.assertFalse(self.left.exists() or self.right.exists())
        self.right.mkdir()
        with self.assertRaises(FileExistsError):
            materialize(p,p.key,self.left,self.right)
        self.assertTrue(self.right.exists())
        self.assertFalse(self.left.exists())

    def test_native_rejects_truncated_frame(self):
        self.left.mkdir()
        self.right.mkdir()
        result = subprocess.run([self.native,self.left,self.right],input=b"\1\0",capture_output=True)
        self.assertNotEqual(result.returncode,0)

    def test_journal_disallows_mixed_formats(self):
        ref = _Store(self.src)
        with ref.locked():
            ref.save(ref.load(),[])
        with self.assertRaises(ValueError):
            StateJournal(self.src,json)

    def test_exact_state_all_checkpoints_and_reopen(self):
        ref = _Store(self.src)
        for i in range(32):
            db = StateJournal(self.root,self.fmt)
            try:
                with ref.locked():
                    d = ref.load()
                    d["seq"] = i
                    d["board"].append({"n":i,"text":'["树"]\n\\,{}'})
                    events = [dict(seq=i,kind="new")] if i else []
                    db.save(json.loads(json.dumps(d)),events)
                    ref.save(d,events)
                    self.assertEqual(db.load(),ref.load())
                    self.assertEqual(db.evidence(),(ref.state.read_bytes(),ref.events.read_bytes() if i else b""))
            finally:
                db.close()

    def test_concurrent_stale_update_and_rollback(self):
        a,b = StateJournal(self.root,json),StateJournal(self.root,json)
        self.addCleanup(a.close)
        self.addCleanup(b.close)
        d = dict(schema=SCHEMA,revision=0,seq=0)
        stale = dict(d)
        a.save(d,[])
        with self.assertRaises(ValueError):
            b.save(stale,[])
        checkpoint = b.evidence()
        with self.assertRaises(ValueError):
            a.save(dict(d,seq=2),[dict(seq=1),dict(seq=3)])
        self.assertEqual(b.evidence(),checkpoint)
        b.save(dict(d,seq=1),[dict(seq=1)])
        a.db.execute("delete from events")
        with self.assertRaises(ValueError):
            b.evidence()
