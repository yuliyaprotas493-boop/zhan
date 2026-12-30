"""Offline tests. No account, network connection or planner is involved."""
import base64
from datetime import datetime, timezone
import hashlib
import hmac
import json
import os
from pathlib import Path
import secrets
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import pull_issue_intake as inbox
import zhan_intake_export as exporter


class Intake(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.store = self.root / "store"
        self.store.mkdir(mode=0o700)
        self.policy = self.root / "policy.json"
        self.keys = self.root / "credentials.json"
        self.out = self.root / "export.json"
        self.p = dict(schema="zhan.github-pull-policy/v1", accountId="a"*32, queueId="b"*32,
                      repository="Example/qa", store=str(self.store), expiresAt=int(time.time())+300,
                      ttlSeconds=3600, allowPull=True, includeTitles=False)
        self.c = dict(queueToken=secrets.token_hex(24), webhookSecret=secrets.token_hex(24))
        self.save(self.keys, self.c)
        self.save(self.policy, self.p)
        self.messages = [self.message()]
        self.calls = []
        self.transport = patch.object(inbox, "HTTPSConnection", side_effect=AssertionError("network disabled"))
        self.block = self.transport.start()
        self.addCleanup(self.transport.stop)
        self.adapter = patch.object(inbox, "post", side_effect=self.respond)
        self.adapter.start()
        self.addCleanup(self.adapter.stop)

    def save(self, path, data):
        path.write_text(json.dumps(data))
        path.chmod(0o600)

    def message(self, lease="lease1", *, repo="Example/qa", action="opened", **changes):
        issue = dict(id=73, number=17, title="本机标题🌼", body="private text",
                     created_at=datetime.now(timezone.utc).isoformat())
        issue.update(changes)
        raw = " \r\n" + json.dumps(dict(repository={"full_name":repo}, action=action, issue=issue),
                                  ensure_ascii=False, indent=2) + "\n"
        signature = "sha256=" + hmac.new(self.c["webhookSecret"].encode(), raw.encode(), hashlib.sha256).hexdigest()
        envelope = dict(version=1, event="issues", signature=signature, raw=raw)
        return dict(lease_id=lease, metadata={"CF-Content-Type":"json"},
                    body=base64.b64encode(json.dumps(envelope).encode()).decode())

    def respond(self, p, token, action, data):
        self.assertEqual(p, self.p)
        self.assertTrue(token == self.c["queueToken"])
        self.calls.append((action, data))
        if action == "pull":
            self.assertEqual(data, dict(batch_size=5, visibility_timeout_ms=60000))
            return {"messages": self.messages}
        self.assertEqual(action, "ack")
        self.assertEqual(data["retries"], [])
        return {"ackCount":len(data["acks"])}

    def pull(self):
        return inbox.pull_once(self.policy, self.keys)

    def test_installed_export_and_store_stay_outside_the_kit(self):
        kit = self.root / "zhan-project"
        kit.mkdir(mode=0o700)
        tools = kit / "tools"
        tools.mkdir(mode=0o700)
        with patch.object(exporter, "__file__", str(tools / "zhan_intake_export.py")):
            self.assertEqual(self.pull(), (1, 1, 1))
            self.calls.clear()
            with patch.object(exporter, "policy", side_effect=AssertionError("must reject before reading")):
                for directory in (kit, tools):
                    with self.assertRaises(ValueError):
                        inbox.export(self.policy, directory / "summary.json")
            self.assertEqual(inbox.export(self.policy, self.out), 1)
            self.save(self.policy, dict(self.p, store=str(tools)))
            with self.assertRaises(ValueError):
                self.pull()
            self.assertEqual(list(kit.rglob("*")), [tools])
            self.assertEqual(self.calls, [])

    def test_export_minimal_private_repeatable_never_calls_cloud(self):
        self.assertEqual(self.pull(), (1, 1, 1))
        self.assertEqual(self.pull(), (1, 0, 1))
        self.assertEqual(self.calls[-1][1]["acks"], [{"lease_id":"lease1"}])
        self.calls.clear()
        self.keys.unlink()
        self.save(self.policy, dict(self.p, allowPull=False))
        self.assertEqual(inbox.export(self.policy, self.out), 1)
        second = self.root / "other.json"
        self.assertEqual(inbox.export(self.policy, second), 1)
        self.assertEqual(self.out.read_bytes(), second.read_bytes())
        self.assertEqual(self.out.stat().st_mode & 0o777, 0o600)
        with self.assertRaises(FileExistsError):
            inbox.export(self.policy, self.out)
        self.assertEqual(self.calls, [])
        result = json.loads(self.out.read_bytes())
        self.assertEqual(result["schema"], "zhan.github-received/v1")
        item, = result["items"]
        self.assertIs(type(item["receivedAt"]), int)
        self.assertEqual(item, dict(id=hashlib.sha256(b"Example/qa\x00" + b"73").hexdigest(),
            repositoryTag=hashlib.sha256(b"example/qa").hexdigest(), receivedAt=item["receivedAt"],
            reference="#17", title="", status="received"))
        for data in (self.out.read_bytes(), (self.store/inbox.DB).read_bytes()):
            for text in ("本机标题", "private text", "Example/qa", "sha256=", *self.c.values()):
                self.assertFalse(text.encode() in data)

    def queue(self,name="queued.json"):
        target=self.root/name
        self.assertEqual(inbox.export(self.policy,target,confirmations=True),1)
        result=json.loads(target.read_bytes())
        self.assertEqual(result["schema"],"zhan.github-received/v2")
        for text in ("lease1","lease2","queueToken","webhookSecret",*self.c.values()):
            self.assertNotIn(text.encode(),target.read_bytes())
        return result["items"][0]["queue"]

    def test_lease_result_unknown_then_repeated(self):
        def lost(*args):
            if args[2]=="ack":
                raise TimeoutError
            return self.respond(*args)
        with patch.object(inbox,"post",side_effect=lost),self.assertRaises(TimeoutError):
            self.pull()
        self.assertEqual(self.queue(),dict(deliveries=1,confirmed=0,lastConfirmedAt=None))
        self.messages[0]["lease_id"]="lease2"
        self.assertEqual(self.pull(),(1,0,1))
        r=self.queue("next.json")
        self.assertEqual((r["deliveries"],r["confirmed"]),(2,1))
        self.assertGreater(r["lastConfirmedAt"],0)

    def test_confirmation_after_revocation_is_unconfirmed(self):
        def revoke(*args):
            reply=self.respond(*args)
            if args[2]=="ack":
                self.save(self.policy,dict(self.p,allowPull=False))
            return reply
        with patch.object(inbox,"post",side_effect=revoke),self.assertRaises(ValueError):
            self.pull()
        self.assertEqual(self.queue(),dict(deliveries=1,confirmed=0,lastConfirmedAt=None))

    def test_older_receipts_stay_unknown_until_observed_again(self):
        with inbox.store(self.p,True) as (db,_):
            with db:
                db.execute("INSERT INTO receipts VALUES (?,?,?,?,?)",("a"*64,"b"*64,"#17",17,""))
        before=(self.store/inbox.DB).read_bytes()
        self.assertIsNone(self.queue())
        self.assertEqual(before,(self.store/inbox.DB).read_bytes())

    def test_two_deliveries_are_one_ticket(self):
        self.messages.append(dict(self.messages[0],lease_id="lease2"))
        self.assertEqual(self.pull(),(2,1,2))
        row=self.queue()
        self.assertEqual((row["deliveries"],row["confirmed"]),(2,2))
        self.assertGreater(row["lastConfirmedAt"],0)

    def test_titles_need_opt_in_at_receipt_and_export(self):
        self.p["includeTitles"] = True
        self.save(self.policy, self.p)
        self.pull()
        inbox.export(self.policy, self.out)
        self.assertEqual(json.loads(self.out.read_bytes())["items"][0]["title"], "本机标题🌼")
        self.save(self.policy, dict(self.p, includeTitles=False))
        other = self.root / "hidden.json"
        inbox.export(self.policy, other)
        self.assertEqual(json.loads(other.read_bytes())["items"][0]["title"], "")

    def test_only_ack_valid_signed_opened_and_expiry(self):
        good, = self.messages
        stale = datetime.fromtimestamp(time.time()-3700, timezone.utc).isoformat()
        self.messages += [self.message("wrong", repo="other/qa"), self.message("edit", action="edited"),
                          self.message("old", created_at=stale), self.message("pr", pull_request={})]
        self.assertEqual(self.pull(), (5, 1, 1))
        self.assertEqual(self.calls[-1][1]["acks"], [{"lease_id":"lease1"}])
        envelope = json.loads(base64.b64decode(good["body"]))
        def changed(**fields):
            return base64.b64encode(json.dumps(dict(envelope, **fields)).encode()).decode()
        self.messages = [dict(good, lease_id="a", body=changed(raw=envelope["raw"]+" ")),
                         dict(good, lease_id="b", body=changed(secret="extra")),
                         dict(good, lease_id="c", body="bad"), dict(good, lease_id="d", metadata={}),
                         dict(good, lease_id="e", body=changed(version=True))]
        self.assertEqual(self.pull(), (5, 0, 0))
        self.assertEqual(self.calls[-1][0], "pull")

    def test_conflicts_and_ambiguous_leases(self):
        good, = self.messages
        conflict = self.message("other", title="不同内容")
        self.messages = [good, conflict]
        self.assertEqual(self.pull(), (2, 0, 0))
        self.messages = [good, good]
        self.assertEqual(self.pull(), (2, 0, 0))
        self.messages = [good, dict(good, lease_id="second")]
        self.assertEqual(self.pull(), (2, 1, 2))
        self.messages = [conflict, self.message("third", id=99)]
        self.assertEqual(self.pull(), (2, 0, 0))
        self.assertEqual(self.calls[-1][0], "pull")

    def test_ack_receipt_requires_real_counts_and_no_warnings(self):
        for result in ({}, {"ack_count": 0, "retry_count": 1}, {"ackCount": 0},
                       {"ackCount": True}, {"ackCount": 1, "retryCount": 1},
                       {"ackCount": 1, "warnings": {"lease1": "expired"}}):
            def respond(*args):
                return result if args[2]=="ack" else self.respond(*args)
            with patch.object(inbox, "post", side_effect=respond), self.assertRaises(ValueError):
                self.pull()
        self.assertEqual(inbox.export(self.policy,self.out),1)
        self.assertEqual(self.pull(),(1,0,1))

    def test_uncertain_ack_and_disk_failure_recover(self):
        def lost(*args):
            if args[2] == "ack":
                raise TimeoutError
            return self.respond(*args)
        with patch.object(inbox, "post", side_effect=lost), self.assertRaises(TimeoutError):
            self.pull()
        self.assertEqual(inbox.export(self.policy, self.out), 1)
        self.assertEqual(self.pull(), (1, 0, 1))
        self.calls.clear()
        self.messages = [self.message("new", number=18, id=81)]
        with patch.object(os, "fsync", side_effect=[None, OSError()]), self.assertRaises(OSError):
            self.pull()
        self.assertEqual([a for a,_ in self.calls], ["pull"])
        self.assertEqual(self.pull(), (1, 0, 1))

    def test_expiration_revocation_and_no_implicit_network(self):
        for p in (dict(self.p, allowPull=False), dict(self.p, expiresAt=1),
                  dict(self.p, queueId="bad"), dict(self.p, ttlSeconds=True)):
            self.save(self.policy, p)
            with self.assertRaises(ValueError):
                self.pull()
        self.assertEqual(self.calls, [])
        self.save(self.policy, self.p)
        def revoke(*args):
            self.save(self.policy, dict(self.p, allowPull=False))
            return self.respond(*args)
        with patch.object(inbox, "post", side_effect=revoke), self.assertRaises(ValueError):
            self.pull()
        self.assertEqual([a for a,_ in self.calls], ["pull"])
        self.assertEqual(inbox.export(self.policy, self.out), 0)

    def test_revoked_after_commit_never_ack_and_can_export_offline(self):
        real_sync = os.fsync
        def revoke(fd):
            real_sync(fd)
            if self.calls:
                self.save(self.policy, dict(self.p, allowPull=False))
        with patch.object(os, "fsync", side_effect=revoke), self.assertRaises(ValueError):
            self.pull()
        self.assertEqual([a for a,_ in self.calls], ["pull"])
        self.assertEqual(inbox.export(self.policy, self.out), 1)
        self.save(self.policy, self.p)
        self.assertEqual(self.pull(), (1, 0, 1))

    def test_concurrent_lock_and_store_scope(self):
        with inbox.store(self.p, True):
            with self.assertRaises(BlockingIOError):
                self.pull()
        self.save(self.policy, dict(self.p, repository="other/repo"))
        with self.assertRaises(ValueError):
            self.pull()
        self.assertEqual(self.calls, [])

    def test_private_paths(self):
        self.keys.chmod(0o640)
        with self.assertRaises(ValueError):
            self.pull()
        self.keys.chmod(0o600)
        (self.store/inbox.DB).symlink_to(self.keys)
        with self.assertRaises(ValueError):
            self.pull()
        self.assertEqual(self.calls, [])

    def test_direct_transport_rejects_redirect_or_false_success(self):
        self.adapter.stop()
        self.block.side_effect = None
        client = self.block.return_value
        response = client.getresponse.return_value
        for status, data in [(302,b""), (200,b'{"success":false,"errors":[]}'),
                             (200,b'{"success":true,"success":false,"errors":[]}')]:
            response.status = status
            response.read.return_value = data
            with self.assertRaises(ValueError):
                self.pull()
        self.assertEqual(client.request.call_count, 3)
        self.assertEqual(self.block.call_args.args, ("api.cloudflare.com",))
        self.assertEqual(client.request.call_args.args[:2], ("POST", "/client/v4/accounts/" +
            self.p["accountId"]+"/queues/"+self.p["queueId"]+"/messages/pull"))


if __name__ == "__main__":
    unittest.main()
