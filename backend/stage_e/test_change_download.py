"""Read authenticated bytes and reject unreviewed requests. No fake acceptances or model runs."""
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event, Thread
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch

from batch2_protocol import Refusal
from stage_g.dispatch import manifest
from . import test_development
from .change_download import _collect
from .change_set import compile_changes
from .local_project import _Records, _inventory
from .project_routes import dispatch
from .request_identity import Busy, command


class Download(TestCase):
    def test_archive_may_wait_but_other_commands_still_fail_fast(self):
        with TemporaryDirectory() as temp:
            wb = SimpleNamespace(gdir=lambda gid:Path(temp))
            entered,ready,done = Event(),Event(),Event()
            def reader():
                ready.set()
                with command(wb,"g",wait=2):
                    entered.set()
                done.set()
            with command(wb,"g"):
                with self.assertRaises(Busy):
                    with command(wb,"g"):
                        self.fail("conflicting command ran")
                with self.assertRaises(Busy):
                    with command(wb,"g",wait=.01):
                        self.fail("lock not released")
                worker = Thread(target=reader)
                worker.start()
                self.assertTrue(ready.wait(1))
                self.assertFalse(entered.wait(.05))
            worker.join(3)
            self.assertTrue(done.is_set() and entered.is_set())

    def test_revocation_while_a_download_waits_is_effective(self):
        case = test_development.DevelopmentAdmission()
        self.addCleanup(case.doCleanups)
        with patch.object(test_development, "ASSETS", None):
            case.setUp()
        gid = case.send()[1]["goalId"]
        path = "/api/stage-e/workspaces/"+gid+"/archive"
        body = dict(capsuleSha256="a"*64,trial="b"*64)
        results,waiting = [],Event()
        from . import request_identity
        real = request_identity.time.sleep
        def pause(delay):
            waiting.set()
            real(delay)
        with patch.object(request_identity.time,"sleep",pause):
            with command(case.host.workbench,gid):
                worker = Thread(target=lambda:results.append(dispatch(case.host,path,body)))
                worker.start()
                self.assertTrue(waiting.wait(2))
                (case.root/"DEVELOPMENT_REVOKED").touch()
            worker.join(3)
        self.assertEqual([result[0] for result in results],[403])
        self.assertFalse((case.host.workbench.gdir(gid)/"acceptance.json").exists())

    def test_no_download_before_review_or_after_revocation(self):
        case = test_development.DevelopmentAdmission()
        self.addCleanup(case.doCleanups)
        with patch.object(test_development, "ASSETS", None):
            case.setUp()
        code, view, _ = case.send()
        self.assertEqual(code,200)
        gid = view["goalId"]
        path = "/api/stage-e/workspaces/"+gid+"/archive"
        body = dict(capsuleSha256="a"*64,trial="b"*64)
        for request in (None, {}, body, dict(body,path="source")):
            code, data, mime = dispatch(case.host,path,request)
            self.assertIn(code,(403,404,409))
            self.assertEqual(mime,"json")
            self.assertEqual(set(data),{"error"})
        (case.root/"DEVELOPMENT_REVOKED").touch()
        self.assertEqual(dispatch(case.host,path,body)[0],403)
        self.assertFalse((case.host.workbench.gdir(gid)/"acceptance.json").exists())

    def test_collection_uses_the_actual_artifact_and_authorized_original(self):
        with TemporaryDirectory() as temp:
            root = Path(temp)
            project = root/"base"
            project.mkdir()
            (project/"a.md").write_bytes(b"initial\r\n")
            (project/"b.md").write_bytes(b"unrelated")
            inventory = _inventory(project,_Records(root))
            edits = [dict(path="a.md",old="initial",new="final")]
            plan = dict(jobs=compile_changes(project,inventory,edits))
            gid = "g-1234567890"
            name = f"work/{gid}/candidate/a.md"
            path = root/name
            path.parent.mkdir(parents=True)
            path.write_bytes(b"final\r\n")
            artifacts,_ = manifest(root,[name])
            def collect():
                return _collect(project,root,gid,inventory,plan,{"file-1":{"artifacts":artifacts}})
            self.assertEqual(collect(),{"a.md":(b"initial\r\n",b"final\r\n")})
            artifacts[0]["path"] = "base/b.md"
            self.assertRaises(Refusal,collect)
            artifacts[0]["path"] = name
            path.write_bytes(b"later")
            self.assertRaises(Refusal,collect)
            path.write_bytes(b"final\r\n")
            (project/"a.md").write_bytes(b"other")
            self.assertRaises(Refusal,collect)
