"""Synthetic owner files only. Never invoke the legacy process scanner or default paths."""
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import time
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import zhan_freshness_probe as cli
from orca import freshness_core as core, freshness_probe as original


def iso(now, age):
    return datetime.fromtimestamp(now-age,timezone.utc).isoformat()


class Freshness(unittest.TestCase):
    def setUp(self):
        self.root=Path(self.enterContext(TemporaryDirectory()))
        self.work=self.root/"work"
        self.trial=self.work/"orca-trial"
        self.data=self.root/"data"
        self.public=self.root/"public"
        for directory in (self.work,self.trial,self.data,self.public):
            directory.mkdir(mode=0o700)
        self.out=self.root/"freshness-live.json"
        self.paths=dict(sessions=self.trial/"sessions-live.json",feed=self.work/"u05-space-feed.json",
                        mirror=self.data/"sessions-live.json",snapshot=self.data/"console-snapshot.json",
                        published=self.public/"console-snapshot.json")
        self.args=type("Args",(),dict(space_work=self.work,data=self.data,public=self.public,output=self.out))()
        self.now=time.time()
        stamp=iso(self.now,6)
        self.docs=dict(sessions=dict(generatedAt=stamp,counts=dict(running=1,active=2,unverified=0)),
                       feed=dict(updatedAt=stamp,generatedAt=iso(self.now,400),dataStatus=dict(running=1)),
                       mirror=dict(generatedAt=stamp),snapshot=dict(generatedAt=stamp,working=dict(sessionsRunning=1)),
                       published=dict(generatedAt=stamp))
        for key,doc in self.docs.items():
            self.paths[key].write_text(json.dumps(dict(doc,name="fixture-private",pid=876789,cmd="fixture-private",
                                                       unrelated=dict(path=str(self.root)))))

    def command(self, *extra, expected=2):
        args=[sys.executable,"-IB",cli.__file__,"--space-work",self.work,"--data",self.data,
              "--public",self.public,"--output",self.out,*extra]
        result=subprocess.run(args,timeout=10,capture_output=True,
                              env=dict(PATH=os.defpath,HOME=str(self.root),TMPDIR=str(self.root)))
        self.assertEqual(result.returncode,expected)
        text=(result.stdout+result.stderr).decode()
        for value in (str(self.root),"fixture-private","876789","Traceback"):
            self.assertNotIn(value,text)
        return text

    def test_result_is_private_and_never_overwritten(self):
        before={p:p.read_bytes() for p in self.paths.values()}
        text=self.command(expected=0)
        self.assertIn("身份未核对",text)
        self.assertEqual(self.out.stat().st_mode & 0o777,0o600)
        raw=self.out.read_text()
        for value in (str(self.root),"fixture-private","876789","pid","cmd","detail","writers","sessions-live"):
            self.assertNotIn(value,raw)
        report=json.loads(raw)
        self.assertEqual(report["running"],dict(sessions=1,feed=1,snapshot=1))
        self.assertEqual(report["level"],"warn")
        self.assertEqual([c for c in report["checks"] if c["level"]!="ok"],
                         [dict(name="writerUnverified",level="warn")])
        self.assertIn("没有覆盖",self.command())
        self.assertEqual(self.out.read_text(),raw)
        self.assertEqual(before,{p:p.read_bytes() for p in self.paths.values()})

    def test_only_owner_fixed_files(self):
        self.command("--private=fixture-private")
        self.command("--public",self.data)
        self.command("--public",Path("relative"))
        self.command("--output",self.root/"wrong.json")
        self.public.chmod(0o750)
        self.command()
        self.public.chmod(0o700)
        source=self.paths["published"]
        source.chmod(0o666)
        self.command()
        source.chmod(0o600)
        alias=self.root/"alias"
        alias.symlink_to(self.public)
        self.command("--public",alias)
        shadow=self.root/"shadow"
        source.rename(shadow)
        self.command()
        source.symlink_to(shadow)
        self.command()
        self.assertFalse(self.out.exists())

    def test_refuses_linked_and_nonregular_files(self):
        source=self.paths["mirror"]
        (self.root/"another").hardlink_to(source)
        self.command()
        self.assertFalse(self.out.exists())

    def test_nonregular_input_not_opened(self):
        source=self.paths["published"]
        source.rename(self.root/"existing")
        os.mkfifo(source)
        self.command()
        self.assertFalse(self.out.exists())

    def test_reject_ambiguous_and_oversize_input(self):
        source=self.paths["published"]
        for raw in (b'{"x":1,"x":1}',b'{"n":NaN}',b'{"n":1e999}',b'[{}]',b'\xff',
                    b'{"password":"fixture-private"}',b'{}'+b' '*cli.MAX_SELECTION):
            source.write_bytes(raw)
            self.command()
            self.assertFalse(self.out.exists())

    def test_replaced_after_read_never_makes_a_report(self):
        ordinary=cli.read
        def swap(parent,name,stage):
            sample=ordinary(parent,name,stage)
            if stage=="published":
                self.paths["sessions"].rename(self.root/"earlier")
                self.paths["sessions"].write_text("{}")
            return sample
        with patch.object(cli,"read",side_effect=swap):
            self.assertRaises(ValueError,cli.run,self.args)
        self.assertFalse(self.out.exists())

    def test_projection_retains_old_thresholds_without_scanning(self):
        for feed_age,expected in ((41,"alarm"),(42,"warn"),(126,"warn"),(-7,"alarm")):
            self.docs["feed"].update(updatedAt=iso(self.now,feed_age),dataStatus=dict(running=2))
            self.paths["feed"].write_text(json.dumps(self.docs["feed"]))
            projected={key:core.project(key,doc) for key,doc in self.docs.items()}
            with patch.object(original,"scan_writers",side_effect=AssertionError("process scan")), \
                 patch.object(original,"default_paths",side_effect=AssertionError("unselected paths")):
                baseline=original.probe(self.paths,[],now=self.now)
                actual=core.evaluate(projected,self.now)
            checks=actual["checks"][:-1]
            names={c["name"] for c in checks}
            old=[{k:c[k] for k in c if k!="detail"} for c in baseline["checks"] if c["name"] in names]
            self.assertEqual(checks,old)
            self.assertEqual(next(c["level"] for c in checks if c["name"]=="runningConsistency"),expected)

    def test_absence_never_becomes_file_age_or_zero(self):
        self.docs["sessions"]["counts"]={"running":True,"active":-1}
        self.docs["published"]={}
        projected={key:core.project(key,doc) for key,doc in self.docs.items()}
        result=core.evaluate(projected,self.now)
        self.assertIsNone(result["running"]["sessions"])
        levels={c["name"]:c["level"] for c in result["checks"]}
        self.assertEqual(levels["published"],"alarm")
        self.assertEqual(levels["runningUnknown"],"warn")
        self.assertEqual(levels["sessionsFormat"],"alarm")
        self.assertNotIn("runningConsistency",levels)
        self.assertNotIn("writers",result)


if __name__=="__main__":
    unittest.main()
