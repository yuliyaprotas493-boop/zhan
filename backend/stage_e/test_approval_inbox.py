"""Owner-only synthetic events. No accounts, external actions or real client data."""
from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
import tempfile
from unittest import TestCase
from unittest.mock import patch

from batch2_protocol import Refusal
from . import approval_inbox as inbox
from .dialogue_store import Conflict


INVALID_RECORDS = dict(rows=[],truncated=False,incomplete=True,
                       breakdown=dict(total=0,pending=0,scanLimited=False,nextExpiry=None,agents=[]))


class ApprovalInbox(TestCase):
    def setUp(self):
        self.home = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.root = self.home/"approval-inbox"
        self.time = 1_810_000_000_000
        self.clock = self.enterContext(patch.object(inbox,"now",return_value=self.time))
        inbox.prepare(self.root)
        self.rid = "3"*32
        self.pending = self.root/"pending"/(self.rid+".json")
        self.done = self.root/"done"/self.pending.name
        self.target = self.root/"decisions"/self.pending.name
        self.card = dict(id=self.rid, agent="codex",kind="permission",sessionId="private-session",
                         toolName="private-tool",detail="private-detail",summary="private-command",
                         answerable=True,evidence="live hook PermissionRequest",createdAtMs=self.time-100,
                         expiresAtMs=self.time+1000,cwd="private-path")
        self.write()

    def write(self,**changes):
        self.pending.write_text(json.dumps(dict(self.card,**changes)))

    def view(self):
        return inbox.view(self.root,lambda:None)

    def body(self):
        row, = self.view()["rows"]
        return dict(id=row["id"],choice="deny")

    def deny(self,body):
        return inbox.deny(self.root,body,lambda:None)

    def test_no_config_no_write_and_private_directory(self):
        self.assertEqual(inbox.view(None,lambda:None),dict(rows=[],truncated=False,incomplete=False))
        with self.assertRaises(Conflict):
            inbox.deny(None,self.body(),lambda:None)
        unused = self.home/"disabled"
        with self.assertRaises(Conflict):
            inbox.view(unused,lambda:None)
        self.assertFalse(unused.exists())
        for p in (self.root,*self.root.iterdir()):
            self.assertEqual(p.stat().st_mode & 0o777,0o700)
        self.root.chmod(0o755)
        with self.assertRaises(Conflict):
            inbox.prepare(self.root)
        self.assertEqual(self.root.stat().st_mode & 0o777,0o755)

    def test_exclusive_refusal_and_matching_receipt_only(self):
        body = self.body()
        def attempt(_):
            try:
                self.deny(body)
                return True
            except Conflict:
                return False
        with ThreadPoolExecutor(max_workers=2) as workers:
            self.assertEqual(sum(workers.map(attempt,range(2))),1)
        decision = json.loads(self.target.read_text())
        self.assertEqual(self.target.stat().st_mode & 0o777,0o600)
        self.assertEqual((decision["kind"],decision["approver"]),("deny","用户"))
        self.assertEqual(self.view()["rows"][0]["state"],"sent")
        for output in (decision,self.view()):
            self.assertNotIn("private-",str(output))
            self.assertNotIn(self.rid,str(output))
        receipt = dict(self.card,decision=decision,settledAtMs=self.time)
        self.done.write_text(json.dumps(receipt))
        self.pending.unlink()
        self.assertEqual(self.view()["rows"][0]["state"],"archived")
        for bad in (dict(decision=None),dict(detail="changed"),dict(settledAtMs=self.time+1),
                    dict(decision=dict(decision,kind="allow")),dict(settledAtMs=self.time-1)):
            self.done.write_text(json.dumps(dict(receipt,**bad)))
            self.assertEqual(self.view(),INVALID_RECORDS)
        self.assertEqual(json.loads(self.target.read_text()),decision)

    def test_expired_other_or_unsuitable_card_cannot_be_answered(self):
        body = self.body()
        for change in (dict(answerable=False),dict(toolName="AskUserQuestion",kind="question"),
                       dict(toolName="ExitPlanMode",kind="plan"),dict(questions=["private"])):
            self.write(**change)
            self.assertEqual(self.view()["rows"][0]["state"],"native")
            with self.assertRaises(Conflict):
                self.deny(self.body())
        self.write()
        self.clock.return_value = self.card["expiresAtMs"]
        self.assertEqual(self.view()["rows"][0]["state"],"expired")
        with self.assertRaises(Conflict):
            self.deny(body)
        self.done.write_text(json.dumps(dict(self.card,settledAtMs=self.clock.return_value,decision=None)))
        self.assertEqual(self.view()["rows"][0]["state"],"other")
        self.assertFalse(self.target.exists())

    def test_untrusted_fields_do_not_control_destination_or_choice(self):
        body = self.body()
        for bad in (dict(id=self.rid),dict(choice="allow"),dict(choice="always"),dict(choice="leave"),
                    dict(path="private"),dict(approver="用户"),dict(kind="deny")):
            with self.assertRaises(Conflict):
                self.deny(dict(body,**bad))
        for bad in (dict(id="../target"),dict(kind="unknown"),dict(agent="unknown"),dict(sessionId=""),dict(decisionFile="private"),
                    dict(toolName="ExitPlanMode"),dict(evidence="snapshot"),dict(createdAtMs=self.time+1),
                    dict(expiresAtMs=True),dict(agent="gemini"),dict(decision=None)):
            self.write(**bad)
            self.assertEqual(self.view(),INVALID_RECORDS)
        self.assertFalse(self.target.exists())

    def test_authority_request_and_directory_rechecked_before_publish(self):
        body = self.body()
        def refuse():
            raise Refusal("PERSONAL_SPACE_REQUIRED")
        with self.assertRaises(Refusal):
            inbox.view(self.root,refuse)
        def replace():
            self.root.rename(self.home/"old")
            inbox.prepare(self.root)
            self.write()
        for change, error in ((refuse,Refusal),(lambda:self.write(summary="changed"),Conflict),
                              (lambda:self.clock.configure_mock(return_value=self.time+1000),Conflict),
                              (replace,Conflict)):
            calls = []
            def verify():
                calls.append(True)
                if len(calls)==2:
                    change()
            with self.assertRaises(error):
                inbox.deny(self.root,body,verify)
            self.assertEqual(list(self.home.glob("*/decisions/*")),[])
            self.clock.return_value = self.time
            self.write()
        with self.assertRaises(Conflict):
            self.deny(body)

    def test_existing_reply_symlink_hardlink_and_corrupt_records_are_never_used(self):
        body = self.body()
        outside = self.home/"outside"
        outside.write_text(self.pending.read_text())
        self.target.symlink_to(outside)
        with self.assertRaises(Conflict):
            self.deny(body)
        self.assertEqual(json.loads(outside.read_text()),self.card)
        self.target.unlink()
        self.target.write_text('{"kind":"leave"}')
        with self.assertRaises(Conflict):
            self.deny(body)
        self.assertEqual(self.target.read_text(),'{"kind":"leave"}')
        self.target.unlink()
        self.pending.unlink()
        for link in (os.symlink,os.link):
            link(outside,self.pending)
            self.assertTrue(self.view()["incomplete"])
            self.pending.unlink()
        for raw in ('{"agent":"codex",'+outside.read_text()[1:],"x"*65537,"{}","[broken"):
            self.pending.write_text(raw)
            self.assertTrue(self.view()["incomplete"])
        self.pending.unlink()
        self.pending.parent.rmdir()
        self.pending.parent.symlink_to(self.home)
        with self.assertRaises(Conflict):
            inbox.prepare(self.root)

    def test_open_code_legacy_never_writes_and_v9_requires_bound_event(self):
        self.pending.unlink()
        rid = "b"*16
        path = self.pending.parent/(rid+".json")
        card = dict(self.card,id=rid,agent="opencode",evidence="live opencode plugin permission.asked",
                    expiresAtMs=self.card["createdAtMs"]+86400001)
        path.write_text(json.dumps(card))
        self.assertEqual(self.view()["rows"][0]["state"],"native")
        with self.assertRaises(Conflict):
            self.deny(self.body())
        path.write_text(json.dumps(dict(card,v9="deny-only/v1",requestId="x",nonce="e"*32)))
        self.assertTrue(self.view()["incomplete"])
        self.assertFalse(list(self.target.parent.iterdir()))

    def test_multiple_active_same_provider_and_second_always_return_to_native(self):
        body = self.body()
        path = self.pending.parent/("a"*32+".json")
        def duplicate():
            path.write_text(json.dumps(dict(self.card,id=path.stem,sessionId="different",
                                            createdAtMs=self.card["createdAtMs"]+1)))
        def after_scan():
            if list(self.target.parent.iterdir()):
                duplicate()
        with self.assertRaises(Conflict):
            inbox.deny(self.root,body,after_scan)
        self.assertEqual([r["state"] for r in self.view()["rows"]],["native","native"])
        with self.assertRaises(Conflict):
            self.deny(body)
        self.assertFalse(self.target.exists())
        path.write_text(json.dumps(dict(self.card,id=path.stem,createdAtMs=self.time-2000)))
        self.assertEqual([r["state"] for r in self.view()["rows"]],["pending","pending"])

    def test_sent_without_acknowledgement_becomes_unconfirmed(self):
        body = self.body()
        self.assertEqual(self.deny(body)["rows"][0]["state"],"sent")
        self.clock.return_value = self.card["expiresAtMs"]
        self.assertEqual(self.view()["rows"][0]["state"],"unconfirmed")
        row, = inbox.view(self.root,lambda:None,audit=True)["rows"]
        self.assertEqual((row["sentAtMs"],row["settledAtMs"]),(self.time,None))
        with self.assertRaises(Conflict):
            self.deny(body)

    def test_audit_uses_verified_event_clocks_without_changing_the_action_view(self):
        def times():
            row, = inbox.view(self.root,lambda:None,audit=True)["rows"]
            self.assertNotIn("private-",str(row))
            self.assertNotIn(self.rid,str(row))
            self.assertNotIn("sentAtMs",self.view()["rows"][0])
            return (row["createdAtMs"],row["sentAtMs"],row["settledAtMs"])
        created = self.card["createdAtMs"]
        self.assertEqual(times(),(created,None,None))
        self.deny(self.body())
        self.assertEqual(times(),(created,self.time,None))
        self.clock.return_value = self.time+30
        decision = json.loads(self.target.read_text())
        self.done.write_text(json.dumps(dict(self.card,decision=decision,settledAtMs=self.time+20)))
        self.assertEqual(times(),(created,self.time,self.time+20))
        self.done.write_text(json.dumps(dict(self.card,decision=decision,settledAtMs=self.time-1)))
        self.assertEqual(inbox.view(self.root,lambda:None,audit=True),
                         dict(rows=[],truncated=False,incomplete=True))

    def test_missing_receipt_and_late_archive_are_not_confirmed(self):
        self.deny(self.body())
        decision = json.loads(self.target.read_text())
        self.pending.unlink()
        self.assertEqual(self.view(),INVALID_RECORDS)
        self.clock.return_value = self.card["expiresAtMs"]+1000
        self.done.write_text(json.dumps(dict(self.card,decision=decision,settledAtMs=self.clock.return_value)))
        self.assertEqual(self.view(),INVALID_RECORDS)

    def test_revocation_and_tampering_during_staging(self):
        body = self.body()
        def refuse():
            if list(self.target.parent.iterdir()):
                raise ValueError("revoked")
        with self.assertRaisesRegex(ValueError,"revoked"):
            inbox.deny(self.root,body,refuse)
        def corrupt():
            for tmp in self.target.parent.glob("*.tmp"):
                tmp.write_text('{"kind":"other"}')
        with self.assertRaises(Conflict):
            inbox.deny(self.root,body,corrupt)
        self.assertFalse(list(self.target.parent.iterdir()))

    def test_bounded_projection_indicates_incomplete_and_truncated(self):
        for i in range(50):
            rid = f"{i:032x}"
            (self.pending.parent/(rid+".json")).write_text(json.dumps(dict(self.card,id=rid)))
        (self.pending.parent/"invalid.json").write_text("null")
        result = self.view()
        self.assertEqual(len(result["rows"]),48)
        self.assertTrue(result["incomplete"] and result["truncated"])
        events = inbox.view(self.root,lambda:None,audit=True)
        self.assertEqual(len(events["rows"]),51)
        self.assertTrue(events["incomplete"])
        self.assertFalse(events["truncated"])

    def test_distribution_precedes_page_and_does_not_expand_approval_scope(self):
        self.write(createdAtMs=self.time-60000)
        old=self.body()
        for i in range(50):
            rid=f"{i:032x}"
            card=dict(self.card,id=rid,agent="claude-code",createdAtMs=self.time-(i+1)*1000,
                      expiresAtMs=self.time+5000)
            (self.pending.parent/(rid+".json")).write_text(json.dumps(card))
        page=self.view()
        self.assertEqual((len(page["rows"]),page["truncated"],page["incomplete"]),(48,True,False))
        self.assertTrue(all(r["agent"]=="claude-code" for r in page["rows"]))
        items=page["breakdown"]
        self.assertFalse(items["scanLimited"])
        self.assertEqual((items["total"],items["pending"],items["nextExpiry"]),(51,51,self.time+1000))
        self.assertEqual([(r["agent"],r["pending"]) for r in items["agents"]],[("claude-code",50),("codex",1)])
        for private in ("private-",self.rid,old["id"],"createdAtMs","sessionId","toolName","source"):
            self.assertNotIn(private,str(items))
        # A previously visible id on the second page must still be refused.
        with self.assertRaises(Conflict):
            self.deny(old)
        self.assertFalse(self.target.exists())
        self.clock.return_value+=1000
        updated=self.view()["breakdown"]
        self.assertEqual((updated["pending"],updated["nextExpiry"]),(50,self.time+5000))
        self.assertEqual(updated["agents"][1]["expired"],1)
        self.assertNotIn("breakdown",inbox.view(self.root,lambda:None,audit=True))

    def test_distribution_distinguishes_refusal_unconfirmed_and_archived(self):
        result=self.deny(self.body())
        self.assertEqual(result["breakdown"]["agents"][0]["sent"],1)
        self.assertEqual(result["breakdown"]["nextExpiry"],self.time+1000)
        decision=json.loads(self.target.read_text())
        self.clock.return_value+=1001
        counts=self.view()["breakdown"]
        self.assertEqual((counts["agents"][0]["unconfirmed"],counts["agents"][0]["archived"]),(1,0))
        self.assertIsNone(counts["nextExpiry"])
        # The same original, decision and acknowledgment in three folders count once.
        self.done.write_text(json.dumps(dict(self.card,decision=decision,settledAtMs=self.time+5)))
        counts=self.view()["breakdown"]
        self.assertEqual((counts["total"],counts["pending"],counts["agents"][0]["archived"]),(1,0,1))
        self.assertEqual(sum(v for k,v in counts["agents"][0].items() if k!="agent"),1)

    def test_distribution_keeps_native_ambiguity_and_scan_limit(self):
        path=self.pending.parent/("f"*32+".json")
        path.write_text(json.dumps(dict(self.card,id=path.stem,sessionId="other private")))
        counts=self.view()["breakdown"]
        self.assertEqual((counts["agents"][0]["native"],counts["pending"]),(2,0))
        path.write_text(json.dumps(dict(self.card,id=path.stem,agent="qoder-cn")))
        with patch.object(inbox,"_SCAN",1):
            page=self.view()
        self.assertTrue(page["truncated"] and page["breakdown"]["scanLimited"])
        self.assertEqual((page["breakdown"]["pending"],page["breakdown"]["agents"][0]["native"]),(0,1))
        self.assertEqual(page["breakdown"]["total"],1)
