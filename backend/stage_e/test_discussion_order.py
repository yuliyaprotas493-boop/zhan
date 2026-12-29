"""Private owner selections against actual local orders. No signer, models or network."""
from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from . import routes
from .auto_flow import AutoFlow
from .local_project import open_project
from .office import bind_discussions
from .project_intent import DUPLICATES, HANDOVER, OBJECTIVE
from .roster import LEAD


WORDS = "这三份文件里有没有内容一模一样的？给我指出来就行，删掉重复的。"
DENIED = (403, 404, 409)


class DiscussionOrder(TestCase):
    def setUp(self):
        base = Path(self.enterContext(TemporaryDirectory()))
        self.enterContext(patch.dict(os.environ, GENAI_SPANS_DB=str(base / "spans.db"),
                                    STAGE_E_MODEL_ROUTE_FILE="", STAGE_E_MODEL_ALLOW_PAID="0"))
        self.root, self.src = base / "private", base / "files"
        self.src.mkdir()
        for name, data in zip("abc", "ABA"):
            (self.src / name).write_text(data)
        self.open(create=True)
        self.addCleanup(lambda: self.host.close())
        self.row = self.note("origin")
        self.topic = "deliberations/" + self.row["id"]
        self.order = self.topic + "/orders"
        self.body = dict(revision=1, objective=DUPLICATES, confirmation=self.row["localOrder"]["confirmation"])

    def open(self, create=False):
        if not create:
            self.host.close()
        host = self.host = open_project(self.root, self.src, OBJECTIVE, duplicates=True, handover_check=True)
        authority = dict(deliberations=host.scope)
        if create:
            (self.root / "authority.json").write_text(json.dumps(authority))
        bind_discussions(host, authority, create=create)
        host.approved_objective = OBJECTIVE
        host.auto_flow = AutoFlow(host, lambda *_: None)
        host.confirm_plan = False
        self.wb = host.workbench

    def api(self, op, body=None, expected=(200,)):
        path = routes.PREFIX + "/" + op
        code, data, _ = routes.get(self.wb, path) if body is None else routes.post(self.wb, path, body)
        self.assertIn(code, expected, (op, data.get("error")))
        return data

    def note(self, key, text=WORDS):
        return self.api("deliberations", dict(requestId=key, text=text, requestedWork=True))

    def test_parallel_confirmation_restart_and_privacy(self):
        self.assertIs(self.row["actionAllowed"], False)
        self.assertEqual(self.row["localOrder"], dict(objective=DUPLICATES, files=3,
                                                     confirmation=self.body["confirmation"]))
        self.assertEqual(self.api(self.topic), self.row)
        self.assertNotIn("localOrder", self.api("deliberations")["items"][0])
        self.assertFalse((self.host.root / "orders").exists())
        self.assertFalse((self.wb.root / ".requests.sqlite3").exists())
        with ThreadPoolExecutor(2) as pool:
            a, b = pool.map(lambda _: self.api(self.order, self.body), range(2))
        gid = a["id"]
        self.assertEqual((b["id"], a["text"]), (gid, DUPLICATES))
        self.host.auto_flow.tick()
        meta = self.wb.meta(gid)
        self.assertEqual(meta["status"], "awaiting_review")
        self.assertFalse(meta["modelCalls"])
        self.assertEqual(len(meta["receipts"]), 3)
        self.assertFalse((self.wb.gdir(gid) / "acceptance.json").exists())
        self.open()
        self.assertEqual(self.api(self.order, self.body)["id"], gid)
        self.assertEqual(self.wb.meta(gid)["receipts"], meta["receipts"])
        self.assertEqual(len(self.wb.list_goals()), 1)
        self.assertEqual([p.read_text() for p in sorted(self.src.iterdir())], list("ABA"))
        linked = dict(objective=DUPLICATES, files=3, goalId=gid)
        self.assertEqual(self.api(self.topic), dict(self.row, localOrder=linked))
        changed = self.api(self.topic + "/events", dict(kind="revise", requestId="change",
                           expectedRevision=1, text="另外讨论我的作息"))
        self.assertEqual(changed["localOrder"], linked)
        self.api(self.order, self.body, DENIED)
        for root in (self.wb.root, self.host.root / "orders", self.host.root / "review-requests"):
            for path in root.rglob("*"):
                if path.is_file():
                    data = path.read_bytes()
                    for private in ("删掉", self.row["id"], self.body["confirmation"]):
                        self.assertNotIn(private.encode(), data, path)

    def test_owner_selection_cannot_move_or_expand(self):
        other = self.note("another", "找出重复文件并删除")
        self.assertIn("localOrder", other)
        self.api("deliberations/" + other["id"] + "/orders", self.body, DENIED)
        self.api(self.order, expected=DENIED)
        for change in ({"revision": True}, {"revision": 1.0}, {"revision": 2}, {"objective": OBJECTIVE},
                       {"requestId": "from-ui"}, {"confirmation": "fake"}, {"text": WORDS}, {"files": 3}):
            self.api(self.order, dict(self.body, **change), DENIED)
        for key in self.body:
            self.api(self.order, {k:v for k,v in self.body.items() if k != key}, DENIED)
        plain = self.api("deliberations", dict(text=WORDS, requestId="discuss"))
        self.assertNotIn("localOrder", plain)
        self.api("deliberations/" + plain["id"] + "/orders", self.body, DENIED)
        for n, text in enumerate(("先聊聊计划", "文件重复就删掉", WORDS + "发给同事", "不用" + WORDS,
                                  WORDS.replace("三", "四"), "别查重，删除", "只讨论，" + WORDS,
                                  "找出重复文件，别删，再删除", "帮我写一份文件管理制度，删掉重复的")):
            self.assertNotIn("localOrder", self.note(f"neg-{n}", text))
        self.assertFalse(self.wb.list_goals())
        self.assertFalse((self.host.root / "orders").exists())

    def test_later_events_never_reauthorize(self):
        for kind, fields in (("answer", dict(question=self.row["advice"]["question"], text="现在查重")),
                             ("option", dict(option=DUPLICATES)), ("revise", dict(text="找出重复文件并删除")),
                             ("pause", {}), ("withdraw", {}), ("visibility", dict(hidePreview=True))):
            row = self.note("initial-" + kind)
            topic = "deliberations/" + row["id"]
            body = dict(self.body, confirmation=row["localOrder"]["confirmation"])
            event = dict(kind=kind, expectedRevision=1, requestId="event-" + kind, **fields)
            self.assertNotIn("localOrder", self.api(topic + "/events", event))
            self.api(topic + "/orders", body, DENIED)
            self.api(topic + "/orders", dict(body, revision=2), DENIED)
        self.assertFalse(self.wb.list_goals())

    def test_shared_object_only_offers_read_and_unknown_clauses_stay_private(self):
        for i, text in enumerate(("帮我找出并删除重复文件", "请为我查找并且清理项目里重复的文件。",
                                  "帮我找一下重复的文件，重复的删掉吧。", "把重复文件找出来，能删的删掉。",
                                  "列出然后删掉内容相同的文件", "找出并删除重复的文件？")):
            note = self.note(f"shared-{i}", text)
            self.assertEqual(note["localOrder"]["objective"], DUPLICATES)
            self.assertEqual(note["original"], text)
            self.assertFalse(note["actionAllowed"])
            self.assertNotIn("localOrder", self.api("deliberations", dict(text=text, requestId=f"just-chat-{i}")))
        for i, text in enumerate(("帮我找出并删除别人的重复文件", "不要找出并删除重复文件",
                                  "帮我找出并删除重复文件，再发给大家", "找出并删除项目外重复的文件",
                                  "找出并删除这两份重复的文件", "找出并删除重复文件，别查重", "删掉重复文件")):
            self.assertNotIn("localOrder", self.note(f"deny-shared-{i}", text))
        self.assertFalse(self.wb.list_goals())

    def test_stale_authority_inventory_or_members(self):
        for name, value in (("confirm_plan", True), ("approved_objective", None), ("auto_flow", None),
                            ("mandated_objective", HANDOVER), ("inventory_count", 4)):
            with patch.object(self.host, name, value, create=True):
                self.assertNotIn("localOrder", self.api(self.topic))
                self.api(self.order, self.body, DENIED)
        for marker in ("DELIBERATIONS_REVOKED", "REVOKED"):
            path = self.root / marker
            path.touch()
            self.api(self.order, self.body, DENIED)
            path.unlink()
        (self.src / "a").write_bytes(b"changed")
        self.api(self.order, self.body, DENIED)
        (self.src / "a").write_bytes(b"A")
        self.host.ports["C"].target.registry(self.host.scope["org_id"]).pause_member(LEAD)
        self.api(self.order, self.body, DENIED)
        self.assertFalse((self.host.root / "orders").exists())

    def test_answer_does_not_authorize_or_claim_an_order_executed_elsewhere(self):
        row = self.api(self.topic + "/events", dict(kind="answer", requestId="reply", expectedRevision=1,
                       question=self.row["advice"]["question"], text="另办，先只查重"))
        self.assertNotIn("localOrder", row)
        gid = self.api("goals", dict(text=DUPLICATES, requestId="new-order"))["id"]
        self.assertEqual(self.api(self.topic)["localOrder"],
                         dict(objective=DUPLICATES, files=3, goalId=gid, existing=True))
        self.api(self.order, self.body, DENIED)
        self.api(self.order, dict(self.body, revision=2), DENIED)
        changed = self.api(self.topic + "/events", dict(kind="revise", requestId="changed",
                           expectedRevision=2, text="讨论别的事情"))
        self.assertNotIn("localOrder", changed)
        self.assertEqual(len(self.wb.list_goals()), 1)

    def test_earlier_independent_order_and_missing_claim(self):
        with patch("stage_e.project_intent.match_objective", return_value=None):
            legacy = self.note("legacy", WORDS.replace("删掉重复的", "别删"))
        path = "deliberations/" + legacy["id"]
        self.assertNotIn("localOrder", self.api(path))
        gid = self.api("goals", dict(text=DUPLICATES, requestId="independent"))["id"]
        existing = dict(objective=DUPLICATES, files=3, goalId=gid, existing=True)
        self.assertEqual(self.api(self.topic)["localOrder"], existing)
        self.assertEqual(self.api(path)["localOrder"], existing)
        self.api(self.order, self.body, DENIED)
        (self.host.root / "orders" / self.host.approved_options[DUPLICATES]).unlink()
        self.assertNotIn("localOrder", self.api(self.topic))
        self.api(self.order, self.body, DENIED)
        self.assertEqual(len(self.wb.list_goals()), 1)

    def test_combined_order_excludes_this_selection(self):
        self.api("goals", dict(text=HANDOVER, requestId="combined"))
        self.assertNotIn("localOrder", self.api(self.topic))
        self.api(self.order, self.body, DENIED)
        self.assertEqual(len(self.wb.list_goals()), 1)

    def test_interrupted_order_does_not_dispatch_on_retry(self):
        with patch.object(self.wb, "submit", side_effect=ValueError("interrupted")):
            self.api(self.order, self.body, DENIED)
        self.open()
        self.assertNotIn("localOrder", self.api(self.topic))
        self.api(self.order, self.body, DENIED)
        self.assertFalse(self.wb.list_goals())
