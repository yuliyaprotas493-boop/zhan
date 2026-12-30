"""Local spool tests. Pass --workerd to also run the pinned official runtime.
No user environment, credentials, real repository, planner or cloud queue.
"""
import base64
from hashlib import sha256
import json
import os
from pathlib import Path
import subprocess
import sys
import time
import unittest
from unittest.mock import patch

SCRIPTS = Path(__file__).resolve().parent
sys.path.insert(0, str(SCRIPTS))
import local_issue_intake as local
import test_pull_issue_intake as fixtures
from zhan_intake_export import LOCAL, export


def setup(f, raw=None):
    p = dict(f.p, schema=LOCAL, allowQueue=True, includeTitles=True)
    del p["accountId"], p["queueId"]
    f.save(f.policy, p)
    f.save(f.keys, dict(webhookSecret=f.c["webhookSecret"]))
    msg = json.loads(base64.b64decode(f.messages[0]["body"]))
    msg.pop("version")
    if raw is not None:
        import hmac
        msg["raw"] = raw
        msg["signature"] = "sha256=" + hmac.new(f.c["webhookSecret"].encode(), raw.encode(), sha256).hexdigest()
    path = f.root / "event.json"
    f.save(path, msg)
    return path, msg, p


def runtime_flow(f, raw=None, *, crash=False):
    path, msg, p = setup(f, raw)
    env = dict(PATH=os.environ["PATH"], LANG="C.UTF-8", HOME=str(f.root), TMPDIR=str(f.root))
    if os.environ.get("NODE_PATH"):
        env["NODE_PATH"] = os.environ["NODE_PATH"]

    def invoke(*args, code=0):
        cmd = [sys.executable, "-IB", SCRIPTS/"local_issue_intake.py", "--policy", f.policy]
        if "--audit" not in args:
            cmd.extend(["--credentials", f.keys])
        result = subprocess.run([*cmd, *args], cwd=f.root, env=env, capture_output=True, timeout=45)
        assert result.returncode == code, (result.returncode, result.stderr[:200])
        assert not any(value.encode() in result.stdout+result.stderr
                       for value in [*f.c.values(), msg["signature"], "Example/qa", str(f.root)])
        return result.stdout

    def audit():
        return json.loads(invoke("--audit"))

    if crash:
        f.save(path, dict(msg, signature="sha256="+"0"*64))
        assert b"403" in invoke("--receive", path, code=1)
        assert audit()["events"] == []
        f.save(path, msg)
    invoke("--receive", path)
    original = audit()
    assert original["states"] == {"pending": 1}
    if crash:
        # End only the disposable consumer immediately after receipt commit, before ACK.
        stop = """
import os, sys
from pathlib import Path
sys.path.insert(0,sys.argv[1])
import local_issue_intake as q
real=q.transport
def interrupt(db,action,data):
    if action=="ack": os._exit(79)
    return real(db,action,data)
q.transport=interrupt
q.pull_once(Path(sys.argv[2]),Path(sys.argv[3]))
"""
        result = subprocess.run([sys.executable, "-IB", "-c", stop, SCRIPTS, f.policy, f.keys],
                                cwd=f.root, env=env, capture_output=True, timeout=10)
        assert result.returncode == 79
        leased = audit()
        assert leased["states"] == {"leased": 1}
        assert export(f.policy, f.root/"partial.json") == 1
        queue = json.loads((f.root/"partial.json").read_bytes())["items"][0]["queue"]
        assert queue == {"deliveries":1, "confirmed":0, "lastConfirmedAt":None}
        assert b"0/0" in invoke("--pull-once")
        time.sleep(max(0, (leased["events"][0]["atMs"] + local.LEASE_MS)/1000 - time.time()) + 0.05)
    assert b"1/1" in invoke("--pull-once")
    assert audit()["states"] == {"confirmed":1}
    invoke("--receive", path)
    assert b"1/1" in invoke("--pull-once")
    result = audit()
    assert result["states"] == {"confirmed":2}
    assert len({e["messageTag"] for e in result["events"]}) == 2
    assert [e["action"] for e in reversed(result["events"])] == (
        ["queued","leased"] + (["leased"] if crash else []) + ["confirmed","queued","leased","confirmed"])
    assert b"0/0" in invoke("--pull-once")
    f.save(f.policy, dict(p, allowQueue=False, allowPull=False))
    invoke("--pull-once", code=1)
    assert audit() == result
    return result


class ReceiptIdentity(unittest.TestCase):
    def test_original_issue_identity_and_distinct_event_namespaces(self):
        import github_issue_queue as legacy  # source-only compatibility oracle
        from issue_event import github_issue_opened_identity
        p = dict(source="github", repository="Example/qa")
        for identifier in [1, 73, 2**53-1]:
            event = dict(action="opened", issue={"id":identifier, "number":17})
            expected = sha256(b"Example/qa\0"+str(identifier).encode()).hexdigest()
            self.assertEqual(github_issue_opened_identity(p, event), expected)
            self.assertEqual(legacy._identity(p, json.dumps(event, indent=2).encode()), expected)
            self.assertNotEqual(github_issue_opened_identity(dict(p, repository="example/qa"), event), expected)
        for invalid in [0, -1, True, False, None, "73", 73.0]:
            event = dict(action="opened", issue={"id":invalid})
            with self.assertRaises(ValueError):
                github_issue_opened_identity(p, event)
            with self.assertRaises(ValueError):
                legacy._identity(p, json.dumps(event).encode())
        issue = dict(id=73)
        for event, prefix in [
            (dict(issue=issue, comment=issue), "issue_comment"),
            (dict(review=issue), "pull_request_review"),
            (dict(check_run=issue), "check_run"),
        ]:
            expected = sha256(b"Example/qa\0"+prefix.encode()+b"\0"+b"73").hexdigest()
            self.assertEqual(legacy._identity(p, json.dumps(event).encode()), expected)
        for action in ("edited", "closed", "reopened"):
            raw = json.dumps(dict(action=action, issue=issue)).encode()
            key = ["Example/qa", "issue_update" if action=="edited" else "issue_status", "73"]
            if action != "edited":
                key.append(action)
            key.append(sha256(raw).hexdigest())
            self.assertEqual(legacy._identity(p, raw), sha256("\0".join(key).encode()).hexdigest())


class LocalQueue(unittest.TestCase):
    def setUp(self):
        f = self.f = fixtures.Intake()
        f.setUp()
        self.addCleanup(f.doCleanups)
        self.path, self.msg, self.p = setup(f)
        self.job = 0
        runner = patch.object(local, "run_worker", side_effect=self.deliver)
        self.run = runner.start()
        self.addCleanup(runner.stop)

    def deliver(self, request, persist):
        self.job += 1
        persist(dict(id=f"{self.job:032x}", body=dict(self.msg, version=1), attempts=1))
        return 202

    def send(self):
        return local.receive(self.f.policy, self.f.keys, self.path)

    def pull(self):
        return local.pull_once(self.f.policy, self.f.keys)

    def audit(self):
        return local.audit(self.f.policy)

    def test_private_scope_and_revocation(self):
        f = self.f
        with self.assertRaises(ValueError):
            f.pull()  # local never falls through to cloud
        self.assertEqual(f.calls, [])
        f.save(f.policy, f.p)
        with self.assertRaises(ValueError):
            self.send()
        f.save(f.policy, dict(self.p, allowQueue=False))
        with self.assertRaises(ValueError):
            self.send()
        self.run.assert_not_called()
        f.save(f.policy, self.p)
        self.send()
        f.save(f.policy, dict(self.p, allowPull=False))
        with self.assertRaises(ValueError):
            self.pull()
        self.assertEqual(self.audit()["states"], {"pending": 1})
        f.save(f.policy, dict(self.p, repository="Other/qa"))
        with self.assertRaises(ValueError):
            self.audit()

    def test_revoke_during_worker_keeps_no_copy(self):
        def revoked(*args):
            self.f.save(self.f.policy, dict(self.p, allowQueue=False))
            self.deliver(*args)
        self.run.side_effect = revoked
        with self.assertRaises(ValueError):
            self.send()
        self.assertEqual(self.audit()["events"], [])

    def test_independent_lease_and_bounded_retries(self):
        f = self.f
        self.send()
        start = time.time()
        with local.inbox.store(self.p, True) as (db, _):
            leases = []
            for i in range(3):
                with patch.object(local.time, "time", return_value=start+i*6):
                    result = local.transport(db, "pull", {"batch_size":5, "visibility_timeout_ms":5000})
                    leases.append(result["messages"][0]["lease_id"])
                    if i:
                        bad = [{"lease_id":k} for k in (leases[-1], leases[0])]
                        with self.assertRaises(ValueError):
                            local.transport(db, "ack", {"acks":bad, "retries":[]})
                        self.assertEqual(db.execute("SELECT state FROM local_jobs").fetchone(), ("leased",))
        self.assertEqual(len(set(leases)), 3)
        with patch.object(local.time, "time", return_value=start+18):
            self.assertEqual(self.pull(), (0, 0, 0))
        self.assertEqual(self.audit()["states"], {"dead":1})
        self.assertEqual(export(f.policy, f.out), 0)
        self.check_private()

    def check_private(self):
        f = self.f
        for blob in ((f.store/local.inbox.DB).read_bytes(), json.dumps(self.audit()).encode()):
            for text in ["private text", "Example/qa", "sha256=", *f.c.values()]:
                self.assertFalse(text.encode() in blob)

    def test_dedup_and_limits(self):
        self.send()
        with patch.object(local,"MAX_PENDING",1), self.assertRaises(ValueError):
            self.send()
        self.send()
        self.assertEqual(self.pull(), (2,1,2))
        self.assertEqual(self.pull(), (0,0,0))
        with patch.object(local,"MAX_RECORDS",2), self.assertRaises(ValueError):
            self.send()
        self.assertEqual(self.audit()["states"], {"confirmed":2})
        self.assertEqual(export(self.f.policy,self.f.out),1)
        doc = json.loads(self.f.out.read_bytes())
        self.assertEqual(doc["schema"], "zhan.github-local-received/v1")
        self.assertEqual(doc["items"][0]["queue"]["confirmed"], 2)
        self.check_private()


if __name__ == "__main__":
    if "--workerd" in sys.argv:
        sys.argv.remove("--workerd")

        class InstalledRuntime(unittest.TestCase):
            def test_native_queue_process_restart_and_redelivery(self):
                f = fixtures.Intake()
                f.setUp()
                self.addCleanup(f.doCleanups)
                history = runtime_flow(f, crash=True)
                self.assertEqual(export(f.policy, f.out), 1)
                item, = json.loads(f.out.read_bytes())["items"]
                self.assertEqual((item["queue"]["deliveries"], item["queue"]["confirmed"]), (3,2))
                print(json.dumps(dict(source="Miniflare 5.20261217.1", cloud=False,
                                      receipts=1, queue=item["queue"], history=history)))
    unittest.main()
