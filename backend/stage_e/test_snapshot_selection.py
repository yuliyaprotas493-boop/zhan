"""Ephemeral test owners and synthetic interchange bytes only."""
from base64 import b64encode
from concurrent.futures import ThreadPoolExecutor
import gc
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch
from weakref import ref

from batch2_protocol import Refusal
from verification.review_sources import checksum
from . import dialogue, orca_replay, personal_space, snapshot_selection as selection, source_watch
from .dialogue_store import Conflict
from .legacy_source import LegacyInvalid, MAX_SELECTION, SELECTABLE, Selection, read_snapshot

NAME = "queue.json"
RAW = b'{"entries": [], "sample":"private-fixture"}'


def upload(name=NAME, raw=RAW):
    return dict(name=name, size=len(raw), sha256=checksum(raw), data=b64encode(raw).decode("ascii"))


def select(view, *rows):
    return dict(op="select", expected=view["stamp"], files=list(rows))


def disconnect(view):
    return dict(op="disconnect", expected=view["stamp"])


class Snapshots(TestCase):
    def setUp(self):
        self.home = Path(self.enterContext(TemporaryDirectory()))
        self.host = personal_space.open_space(self.home,create=True)
        self.wb = self.host.workbench
        self.service = dialogue.Dialogue(self.host)
        self.addCleanup(self.service.close)

    def handle(self, body=None):
        return selection.handle(self.service, body)

    def test_identity_and_read(self):
        files = {NAME:RAW, "cost-live.json":b"{}"}
        a, b = Selection(files), Selection(dict(reversed(files.items())))
        self.assertNotEqual(a,b)
        self.assertEqual(a.stamp,b.stamp)
        self.assertRegex(a.stamp,r"^[0-9a-f]{64}$")
        self.assertNotIn("private-fixture",repr(a))
        files.clear()
        with self.assertRaises(AttributeError):
            a.stamp = "x"
        self.assertEqual(a.fingerprint(NAME),checksum(RAW))
        self.assertIsNone(a.fingerprint("quota-live.json"))
        doc = read_snapshot(a,NAME,sha256=checksum(RAW))
        doc["entries"].append(1)
        self.assertEqual(read_snapshot(a,NAME),json.loads(RAW))
        self.assertIsNone(read_snapshot(a,"quota-live.json"))
        with self.assertRaises(LegacyInvalid):
            read_snapshot(a,NAME,limit=3)
        with self.assertRaises(LegacyInvalid):
            read_snapshot(a,NAME,sha256="f"*64)

    def test_select_disconnect_and_aba(self):
        initial = self.handle()
        self.assertEqual(initial["mode"],"none")
        self.assertEqual(initial["allowed"],sorted(SELECTABLE))
        before = {p:p.read_bytes() for p in self.home.rglob("*") if p.is_file()}
        first = self.handle(select(initial,upload()))
        self.assertEqual(self.handle(),first)
        self.assertEqual(first["mode"],"selected")
        self.assertEqual(first["files"],[dict(name=NAME,size=len(RAW),sha256=checksum(RAW))])
        self.assertIs(first["actionAllowed"],False)
        self.assertIs(first["liveDispatch"],False)
        self.assertNotIn("private-fixture",str(first))
        empty = self.handle(disconnect(first))
        self.assertEqual(empty["mode"],"none")
        self.assertIsNone(self.wb.legacy_source)
        with self.assertRaises(Conflict):
            self.handle(select(initial,upload()))
        latest = self.handle(select(empty,upload()))
        with self.assertRaises(Conflict):
            self.handle(disconnect(first))
        self.assertEqual(self.handle(),latest)
        self.assertEqual(before,{p:p.read_bytes() for p in self.home.rglob("*") if p.is_file()})

    def test_two_windows(self):
        initial = self.handle()
        def change(n):
            try:
                return self.handle(select(initial,upload(raw=json.dumps(dict(n=n)).encode())))
            except Conflict:
                return None
        with ThreadPoolExecutor(2) as pool:
            replies = list(pool.map(change,(1,2)))
        self.assertCountEqual(replies,[None,self.handle()])

    def test_invalid_group_never_replaces_previous(self):
        current = self.handle(select(self.handle(),upload()))
        source = self.wb.legacy_source
        row = upload("cost-live.json")
        # A PEM boundary without key material, in an otherwise valid JSON document.
        pem_label = "PRIVATE KEY"
        boundary = json.dumps({"k":f"-----BEGIN {pem_label}-----"}).encode()
        for bad in (dict(row,size=True),dict(row,sha256="0"*64),dict(row,data="!"*len(row["data"])),
                    dict(row,extra="x"),dict(row,name="../queue.json"),dict(row,name="credentials.json"),
                    dict(row,name="orca-evidence.json"),dict(row,name="orca-replay.json"),
                    upload("cost-live.json",b'{"n":1,"n":2}'),upload("cost-live.json",b'[]'),
                    upload("cost-live.json",b'{"n":NaN}'),upload("cost-live.json",b'\xff'),
                    upload("cost-live.json",b'{"n":"\\uD800"}'),
                    upload("cost-live.json",b'{"k":[{"api\\u004bey":"private-fixture"}]}'),
                    upload("cost-live.json",b'{"k":"Bearer private-fixture"}'),
                    upload("cost-live.json",boundary),
                    upload()):
            with self.assertRaises(Conflict) as error:
                self.handle(select(current,upload(),bad))
            self.assertNotIn("private-fixture",str(error.exception))
            self.assertIs(self.wb.legacy_source,source)
        for invalid in (select(current),dict(select(current,upload()),directory="/ignored"), {},
                        dict(op="select",expected=current["stamp"],files="path")):
            with self.assertRaises(Conflict):
                self.handle(invalid)
        self.assertEqual(self.handle(),current)

    def test_aggregate_limit(self):
        initial = self.handle()
        full = upload(raw=b"{}"+b" "*(MAX_SELECTION-2))
        with self.assertRaises(Conflict):
            self.handle(select(initial,full,upload("cost-live.json",b"{}")))
        self.assertEqual(self.handle(select(initial,full))["mode"],"selected")

    def test_folder_owned_by_launcher(self):
        self.wb.legacy_source = self.home
        with patch.object(Path,"iterdir",side_effect=AssertionError):
            current = self.handle()
        self.assertEqual((current["mode"],current["files"]),("folder",[]))
        self.assertNotIn(str(self.home),str(current))
        for body in (disconnect(current),select(current,upload())):
            with self.assertRaises(Conflict):
                self.handle(body)
        selection.close(self.service)
        self.assertIs(self.wb.legacy_source,self.home)
        for name in ("orca-evidence.json","orca-replay.json"):
            self.assertNotIn(name,current["allowed"])
            with self.assertRaises(LegacyInvalid):
                Selection({name:RAW})

    def test_revoke_at_switch_and_closed_session(self):
        current = self.handle(select(self.handle(),upload()))
        source = self.wb.legacy_source
        with patch.object(self.host.deliberations,"authorize",side_effect=[True,True,False]):
            with self.assertRaises(Refusal):
                self.handle(select(current,upload("cost-live.json",b"{}")))
        self.assertIs(self.wb.legacy_source,source)
        with patch.object(self.host,"personal_space",False), self.assertRaises(Refusal):
            self.handle()
        with patch.object(self.host.deliberations,"binding","other"), self.assertRaises(Refusal):
            self.handle()
        self.service.close()
        self.assertIsNone(self.wb.legacy_source)
        for body in (None,select(current,upload())):
            with self.assertRaises(Refusal):
                self.handle(body)

    def test_monitor_release(self):
        current = self.handle(select(self.handle(),upload()))
        old = ref(self.wb.legacy_source)
        view = source_watch.handle(self.service,None)
        self.assertTrue(view["selection"])
        self.assertNotIn("private-fixture",str(view))
        source_watch.handle(self.service,dict(op="start",scope=view["monitor"]["scope"]))
        watch = self.service.source_watch
        self.assertTrue(watch._active())
        self.assertFalse(orca_replay.handle(self.service,{})["connected"])
        self.handle(disconnect(current))
        self.assertFalse(watch.worker.is_alive())
        self.assertFalse(watch.cache)
        self.assertIsNone(watch.scope)
        self.assertIsNone(watch.ticket)
        gc.collect()
        self.assertIsNone(old())

    def test_routed_change_notifies_once(self):
        self.host.dialogue = self.service
        with patch.object(self.service,"changed") as notify:
            def route(request):
                code, view, kind = dialogue.dispatch(self.host, "snapshots", request)
                self.assertEqual((code,kind),(200,"json"))
                return view
            initial = route(None)
            notify.assert_not_called()
            view = route(select(initial,upload()))
            self.assertEqual(view["mode"],"selected")
            notify.assert_called_once_with()
            self.assertEqual(dialogue.dispatch(self.host,"snapshots",disconnect(initial))[0],409)
            notify.assert_called_once_with()
