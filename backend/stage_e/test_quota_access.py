"""Private temporary spaces only. No host connector, token or Internet request."""
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
from threading import Event, Thread
from unittest import TestCase
from unittest.mock import patch

from batch2_protocol import Refusal
from . import dialogue, funding_view, personal_space, quota_access as access
from .dialogue_store import Conflict


def stamp(ms):
    return datetime.fromtimestamp(ms/1000,timezone.utc).isoformat()


def fixture(source,lanes=None,*,at,status="ok"):
    provider = access._FAMILY.get(source,source)
    item = dict(provider=provider,ok=status=="ok",status=status,lanes=lanes or [])
    if provider!=source:
        item["source"] = source
    return dict(fetched_at=stamp(at),providers=[item],pending={} if status=="ok" else {provider:"PRIVATE"})


def complete(doc):
    return subprocess.CompletedProcess([],int(bool(doc["pending"])),json.dumps(doc).encode(),b"PRIVATE")


class Query(TestCase):
    def setUp(self):
        self.home = Path(self.enterContext(TemporaryDirectory()))
        self.host = personal_space.open_space(self.home,create=True)
        self.service = dialogue.Dialogue(self.host)
        self.host.dialogue = self.service
        self.wb = self.host.workbench
        self.wb.quota_providers = access._ALLOWED
        self.at = 1796123456789
        self.enterContext(patch.object(access,"now",side_effect=lambda:self.at))
        self.run_child = self.enterContext(patch.object(access.subprocess,"run"))
        self.run_child.side_effect = AssertionError("offline only")

    def view(self):
        result = access.handle(self.service,dict(op="quota"))
        self.assertIs(result["actionAllowed"],False)
        self.assertIs(result["liveDispatch"],False)
        self.assertNotIn("PRIVATE",str(result))
        return result

    def request(self,source="glm",action="read",view=None):
        return dict(op="quota",source=source,action=action,expected=(view or self.view())["revision"])

    def read(self,source,lanes=None,*,status="ok",doc=None):
        self.run_child.side_effect = [complete(doc or fixture(source,lanes,at=self.at,status=status))]
        result = access.handle(self.service,self.request(source))
        self.assertNotIn("PRIVATE",str(result))
        self.assertEqual(result,self.view())
        return next(row for row in result["readings"] if row["source"]==source)

    def test_closed_by_default_and_only_known_owner_fields(self):
        del self.wb.quota_providers
        self.assertEqual(self.view()["allowed"],[])
        with self.assertRaises(Refusal):
            access.handle(self.service,self.request())
        self.run_child.assert_not_called()
        self.wb.quota_providers = ("glm",)
        with self.assertRaises(Refusal):
            self.view()
        good = self.request()
        for item in (dict(good,source="zcode"),dict(good,source="glm-cn"),dict(good,source=["glm"]),
                     dict(good,action="login"),dict(good,endpoint="PRIVATE"),dict(good,expected=None),
                     dict(good,cookie="PRIVATE"),dict(good,provider="glm"),dict(good,action="clear")):
            with self.assertRaises((Conflict,Refusal)):
                access.handle(self.service,item)
        with patch.object(self.host,"personal_space",False),self.assertRaises(Refusal):
            self.view()
        self.wb.quota_providers = ("zcode",)
        with self.assertRaises(Refusal):
            self.view()
        self.run_child.assert_not_called()

    def test_clean_process_command_and_no_replay_or_disk_cache(self):
        names = set(self.home.rglob("*"))
        previous = self.request()
        row = self.read("glm",[dict(unit=6,percentage=75,next_reset_time=stamp(self.at+10_000))])
        self.assertEqual(row["status"],"ok")
        self.assertEqual(row["rows"][0]["value"],"剩余 25%，已用 75%")
        self.assertEqual(row["expiresAt"],self.at+10_000)
        self.assertEqual(set(self.home.rglob("*")),names)
        args,kwargs = self.run_child.call_args
        self.assertEqual(args[0][1],"-IB")
        self.assertEqual(args[0][3:],["--read-once","--provider","glm","--json"])
        self.assertEqual(kwargs["timeout"],8)
        self.assertIs(kwargs["stderr"],subprocess.DEVNULL)
        with self.assertRaises(Conflict):
            access.handle(self.service,previous)
        self.run_child.assert_called_once()
        self.service = self.host.dialogue = dialogue.Dialogue(self.host)
        self.assertEqual(self.view()["readings"],[])
        with self.assertRaises(Conflict):
            access.handle(self.service,previous)
        self.run_child.assert_called_once()

    def test_window_names_zero_counts_and_region_separation(self):
        limited = self.read("minimax",[dict(unlimited_5h=True,remain_week_pct=0)])
        self.assertEqual([r["value"] for r in limited["rows"]],["无此限制","剩余 0%"])
        overseas = self.read("minimax-io",[dict(remain_5h_pct=81.5,reset_5h=stamp(self.at+26000))])
        self.assertEqual(overseas["rows"][0]["value"],"剩余 81.5%")
        self.assertEqual(overseas["expiresAt"],self.at+26000)
        cn = self.read("glm-cn",[dict(type="TOKENS_LIMIT",percentage=0,number=5),
                                 dict(type="TIME_LIMIT",percentage=1)])
        self.assertEqual([r["name"] for r in cn["rows"]],["5 小时","工具调用"])
        go = self.read("opencode-go",[dict(window="weekly",used_pct=100)])
        self.assertEqual(go["rows"][0]["value"],"剩余 0%，已用 100%")
        kimi = self.read("kimi",[dict(window="limit_7d",total=20,used=5,remaining=15,used_ratio=.25)])
        self.assertEqual(kimi["rows"][0]["value"],"剩余 15，总额 20")
        for name in ("qoder","qoder-cn"):
            q = self.read(name,[dict(window="credits",remaining=0)])
            self.assertEqual(q["rows"][0]["value"],"剩余 0")
        self.assertEqual(len(self.view()["readings"]),7)
        self.assertEqual(self.run_child.call_count,7)

    def test_refresh_and_clear_and_expiry_never_restore_an_older_number(self):
        self.read("glm",[dict(percentage=10)])
        stale = self.request()
        self.at += 900_000
        row, = self.view()["readings"]
        self.assertEqual((row["status"],row["rows"]),("expired",[]))
        with self.assertRaises(Conflict):
            access.handle(self.service,stale)
        for state in ("unavailable","pending_registration","read_failed","limited","denied"):
            self.read("glm",[dict(percentage=10)])
            row = self.read("glm",status=state)
            self.assertEqual((row["status"],row["rows"]),(state,[]))
        self.read("glm",[dict(percentage=10)])
        calls = self.run_child.call_count
        clear = self.request(action="clear")
        self.assertEqual(access.handle(self.service,clear)["readings"],[])
        with self.assertRaises(Conflict):
            access.handle(self.service,clear)
        self.assertEqual(self.run_child.call_count,calls)

    def test_reset_early_clock_rollback_or_unknown(self):
        row = self.read("glm",[dict(percentage=99,next_reset_time=stamp(self.at-100))])
        self.assertEqual((row["status"],row["rows"]),("expired",[]))
        row = self.read("glm",[dict(percentage=99,next_reset_time="unknown")])
        self.assertEqual((row["status"],row["rows"]),("read_failed",[]))
        self.read("glm",[dict(percentage=99,next_reset_time=stamp(self.at+8000))])
        self.at += 8000
        self.assertEqual(self.view()["readings"][0]["status"],"expired")
        self.read("glm",[dict(percentage=99)])
        self.at -= 1
        self.assertEqual(self.view()["readings"][0]["status"],"expired")

    def test_untrusted_result_or_explicit_failure_has_no_reading(self):
        def value(**kw):
            return fixture("glm",[dict(percentage=1)],at=self.at,**kw)
        docs = [value(status="denied"),dict(value(),pending={"glm":"PRIVATE"}),
                dict(value(),fetched_at=stamp(self.at+1)),dict(value(),fetched_at=stamp(self.at-1)),
                fixture("glm-cn",[dict(percentage=1)],at=self.at),
                fixture("glm",[dict(percentage=-1)],at=self.at),
                fixture("glm",[dict(percentage=10,ok=False)],at=self.at)]
        for doc in docs:
            with self.subTest(doc=doc):
                row = self.read("glm",doc=doc)
                self.assertEqual((row["status"],row["rows"]),("read_failed",[]))
        self.run_child.side_effect = subprocess.TimeoutExpired(["PRIVATE"],8)
        row, = access.handle(self.service,self.request())["readings"]
        self.assertEqual((row["status"],row["rows"]),("timeout",[]))
        self.assertNotIn("PRIVATE",str(row))

    def test_late_response_after_scope_or_session_change_and_duplicate_while_running(self):
        for change in ("session","grant"):
            self.wb.quota_providers = ("glm",)
            self.read("glm",[dict(percentage=99)])
            request = self.request()
            started,done = Event(),Event()
            def pause(*args,**kwargs):
                started.set()
                self.assertTrue(done.wait(5))
                return complete(fixture("glm",[dict(percentage=96)],at=self.at))
            self.run_child.side_effect = pause
            errors = []
            def run():
                try:
                    access.handle(self.service,request)
                except Exception as error:
                    errors.append(error)
            thread = Thread(target=run)
            thread.start()
            try:
                self.assertTrue(started.wait(5))
                during = self.view()
                self.assertEqual((during["readings"],during["running"]),([],"glm"))
                for duplicate in (request,self.request(view=during)):
                    with self.assertRaises(Conflict):
                        access.handle(self.service,duplicate)
                if change=="session":
                    self.wb.session = "new-session"
                else:
                    self.wb.quota_providers = ()
            finally:
                done.set()
                thread.join(5)
            self.assertFalse(thread.is_alive())
            self.assertEqual(len(errors),1)
            self.assertIsInstance(errors[0],Refusal)
            self.assertEqual(self.view()["readings"],[])

    def test_original_snapshot_is_read_only_and_separate_from_provider_read(self):
        root = Path(self.enterContext(TemporaryDirectory()))
        self.wb.legacy_source = root
        path = root/"quota-live.json"
        data = json.dumps(dict(providers=[
            dict(provider="zcode",ok=True,lanes=[dict(remaining=5)]),
            dict(provider="glm",ok=True,lanes=[dict(percentage=1)])]))
        path.write_text(data)
        row = self.read("glm",status="denied")
        self.assertEqual((row["status"],row["rows"]),("denied",[]))
        rows = funding_view.handle(self.service,{})["quota"]["groups"][0]["rows"]
        self.assertEqual([r["value"] for r in rows],["剩余 5","剩余 99%，已用 1%"])
        self.assertEqual(path.read_text(),data)

    def test_isolated_child_without_a_system_connector(self):
        # A non-default path is always refused before any connector lookup.
        # Capture the unmocked runner using a minimal clean process environment.
        from subprocess import Popen
        root = Path(__file__).resolve().parents[2]
        with Popen([os.sys.executable,"-IB",str(root/"scripts/zhan_quota_snapshot.py"),
                    "--read-once","--provider","minimax","--json"],
                   stdout=subprocess.PIPE,stderr=subprocess.PIPE,cwd=self.home,
                   env=dict(HOME=str(self.home),PATH=os.defpath,CONNECTOR_PROXY_BIN="/disabled")) as child:
            out,err = child.communicate(timeout=8)
        self.assertEqual((child.returncode,err),(1,b""))
        self.assertEqual(json.loads(out)["providers"][0]["status"],"unavailable")
