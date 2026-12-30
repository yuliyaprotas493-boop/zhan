"""Storage/admission tests only. Real model and browser checks are separate."""
from contextlib import ExitStack
from copy import deepcopy
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event
from unittest import TestCase
from unittest.mock import patch
from uuid import uuid4

from . import crewvela_codex as codex, crewvela_pair as pair, crewvela_service as service, dialogue, personal_space
from .dialogue_store import Conflict


def request(view, **changes):
    return dict(dict(op="start", requestId=str(uuid4()), revision=view["revision"],
                     choice="group", text="图书角需要哪些书？", maxCalls=2), **changes)


class CrewOwner(TestCase):
    def setUp(self):
        self.stack = stack = ExitStack()
        self.addCleanup(stack.close)
        self.root = Path(stack.enter_context(TemporaryDirectory()))
        self.open(create=True)

    def open(self, create=False, limit=None):
        host = personal_space.open_space(self.root, create=create)
        if limit is not None:
            # A non-executable marker. _run is replaced only with a failed worker.
            host.workbench.crew_config = service._Configuration(None, None, (), limit)
        self.stack.enter_context(dialogue.opened(host))
        self.dialogue = host.dialogue
        self.dialogue.start()

    def call(self, body=None):
        return service.handle(self.dialogue, body)

    def test_default_closed_and_no_credentials_or_user_paths(self):
        view = self.call()
        self.assertEqual(view["items"], [])
        for key in ("enabled","liveDispatch","actionAllowed"):
            self.assertIs(view[key], False)
        with self.assertRaisesRegex(Conflict, "未启用"):
            self.call(request(view))
        for changed in (dict(choice="all"), dict(route="path"), dict(maxCalls=True), dict(maxCalls=1),
                        dict(choice="codex",maxCalls=True), dict(text="改到@gemini"), dict(text="有 空格"),
                        dict(text="私有api_key=sample"), dict(text="请执行;echo"), dict(text="--提问"),
                        dict(text="读取/home"), dict(text="更改\n角色"), dict(text="书"*81)):
            with self.assertRaises(Conflict):
                self.call(request(view, **changed))
        self.assertEqual(self.call(), view)
        for n in (None, -1, 0, True, 1, 1001):
            with self.assertRaises(ValueError):
                service.configure({}, [], n)

    def test_local_calculation_needs_no_clients_and_cannot_create_a_grant(self):
        before=self.call()
        body=dict(op="calculate",revision=before["revision"],text="预算100.25元，买4本，每本25元，余额多少元？")
        with patch.object(service,"_run") as invoke:
            ans=self.call(body)
            self.assertEqual(ans["calculation"],"支出 100 元，结余 0.25 元。100.25 − 4 × 25 = 0.25 元。")
            self.assertIs(ans["liveDispatch"],False)
            self.assertIs(ans["actionAllowed"],False)
            self.assertEqual(ans["calls"],0)
            self.assertIn("超支 16 元",self.call(dict(body,text="预算100元，买4本，每本29元，余额多少元？"))["calculation"])
            self.assertIn("正好用完预算",self.call(dict(body,text="预算100元，买4本，每本25元，余额多少元？"))["calculation"])
            for extra in ("买4本或6本","实际买了3本，原来买4本","买4套","买4本后退1本"):
                self.assertIsNone(self.call(dict(body,text=body["text"].replace("买4本",extra)))["calculation"])
            for extra in (dict(revision="other"),dict(choice="group"),dict(maxCalls=0),dict(text="@gemini")):
                with self.assertRaises(Conflict):
                    self.call(dict(body,**extra))
            self.assertFalse(invoke.called)
        self.assertEqual(self.call(),before)

    def test_unstarted_cap_declines_before_worker(self):
        self.dialogue.close()
        self.open(limit=1)
        view = self.call()
        with patch.object(service, "_run") as invoke:
            with self.assertRaisesRegex(Conflict, "剩余次数不足"):
                self.call(request(view))
            invoke.assert_not_called()
        self.assertEqual(self.call(), view)

    def test_two_tabs_stop_and_restart_never_resend_or_refund_unknown(self):
        self.dialogue.close()
        self.open(limit=3)
        start = Event()
        release = Event()
        def interrupted(config, body, current):
            start.set()
            release.wait(4)
            raise OSError("no receipt")
        with patch.object(service,"_run",side_effect=interrupted) as worker:
            body = request(self.call())
            first = self.call(body)
            self.assertTrue(start.wait(2))
            self.assertEqual(first["items"][0]["state"],"running")
            self.assertEqual((first["used"], first["remaining"], first["reserved"]), (0,1,2))
            self.assertEqual(self.call(body),first)
            for bad in (dict(body,text="另一次"), dict(body,requestId=str(uuid4())),
                        request(first,choice="codex",maxCalls=1),
                        dict(op="stop",requestId=body["requestId"],revision=body["revision"])):
                with self.assertRaises(Conflict):
                    self.call(bad)
            self.call(dict(op="stop",requestId=body["requestId"],revision=first["revision"]))
            self.assertTrue(self.dialogue.crew.cancel.is_set())
            release.set()
            self.dialogue.crew.thread.join(3)
            self.assertFalse(self.dialogue.crew.busy())
            self.dialogue.close()
            self.open(limit=3)
            view = self.call()
            self.assertEqual(view["items"][0]["state"], "uncertain")
            self.assertEqual(view["remaining"], 1)
            self.assertEqual(self.call(body),view)
            with self.assertRaisesRegex(Conflict,"不能重复发送"):
                self.call(request(view))
            for member in ("opencode","codex"):
                with self.assertRaisesRegex(Conflict,"不能重复发送"):
                    self.call(request(view, choice=member, maxCalls=1))
            with self.assertRaisesRegex(Conflict,"剩余次数不足"):
                self.call(request(view,text="新问题"))
            worker.assert_called_once()
        self.dialogue.close()
        self.open()
        self.assertFalse(self.call()["enabled"])
        self.assertEqual(self.call()["items"], view["items"])

    def test_citation_rejects_unverifiable_excerpts_before_reserving(self):
        self.dialogue.close()
        self.open(limit=3)
        original = self.call()
        citation = dict(requestId=str(uuid4()), client="Codex", replyDigest="1"*64, question="推荐图书", quote="小说")
        body = request(original, choice="opencode", maxCalls=1, citation=citation,
                       text="问「推荐图书」答「小说」。请举例。")
        with patch.object(service, "_run") as worker:
            for bad in (body, dict(body, choice="group", maxCalls=2), dict(body,text="问「推荐图书」答「小说」。"),
                        dict(body, citation=None), dict(body,citation=dict(citation, extra="")),
                        *(dict(body, citation=dict(citation, **change)) for change in [
                            dict(client="其他"), dict(requestId=body["requestId"]), dict(quote=""),
                            dict(quote="历史"), dict(question="推荐"), dict(replyDigest="ff")])):
                with self.assertRaises(Conflict):
                    self.call(bad)
            worker.assert_not_called()
        self.assertEqual(self.call(), original)

    def test_discrepant_records_cannot_grant_budget(self):
        self.dialogue.close()
        self.open(limit=4)
        with patch.object(service, "_run", side_effect=OSError()):
            self.call(request(self.call()))
            self.dialogue.crew.thread.join(3)
        with self.dialogue.check()._db(write=True) as db:
            db.execute("UPDATE crewvela_questions SET reserved=1")
        with self.assertRaises(Conflict):
            self.call()


class Boundaries(TestCase):
    def test_only_one_text_question_without_tools(self):
        question = "图书角需要哪些书？"
        messages = [dict(type="message", role=role, id=marker*40, content=[dict(type="input_text", text=value)])
                    for marker, role, value in (("a","developer",codex.SYSTEM),
                     ("b","developer","<permissions instructions>"),("c","user",question))]
        envelope = dict(input=messages, model=codex.MODEL, stream=True, tools=[], tool_choice="auto",
                        parallel_tool_calls=False, reasoning={}, store=False, include=[], prompt_cache_key="",
                        client_metadata={})
        def validate(data):
            codex.request(json.dumps(data).encode(), question)
        validate(envelope)
        for change in (dict(tools=[{}]),dict(store=True),dict(stream=1),dict(model=pair.MODEL),
                       dict(input=messages*2),dict(url="another"),dict(extra_params={})):
            with self.assertRaises(ValueError):
                validate(dict(envelope, **change))
        altered = deepcopy(envelope)
        altered["input"][-1]["content"][0]["text"] += "！"
        with self.assertRaises(ValueError):
            validate(altered)
        with self.assertRaises(ValueError):
            codex.response(b'event: response.incomplete\ndata: {"type":"response.incomplete"}\n\n')

    def test_real_pair_disagreement_keeps_both_original_replies(self):
        # Exact answers from the synthetic owner's first non-public CLI pair.
        question = "读书会购书预算120元，每本25元买4本，一句话说明结余和是否超支。"
        replies = [{"client":"OpenCode","text":"购书总费用为25元×4本=100元，结余为120元-100元=20元，未超支。"},
                   {"client":"Codex","text":"结余40元，未超支。"}]
        before = deepcopy(replies)
        notes = service._checks(question, replies)
        self.assertEqual(before, replies)
        self.assertIn("120 − 4 × 25 = 20 元", notes[0])
        self.assertIn("Codex", notes[1])
        self.assertIn("40 元", notes[1])
        browser = [dict(replies[0], text="预算结余5元，未超支。"), replies[1]]
        checked = service._checks(question, browser)
        self.assertEqual(checked, [notes[0],"OpenCode 写的 5 元与复算结果不同。",notes[1]])
        for reply in ("如果预算结余5元，未超支。", "有人说预算结余5元，未超支。", "预算结余5元或20元"):
            self.assertEqual(service._checks(question, [dict(replies[0],text=reply)]), [notes[0]])
        changed = "班级预算250元，每件35元买6件，说明结余和是否超支。"
        self.assertEqual(service._checks(changed, replies), ["按提问复算，250 − 6 × 35 = 40 元。"])
        for ambiguous in (question.replace("每本","每件"), question.replace("25元","25元或35元"),
                          question.replace("买4本","买4本再打折"),question.replace("读书会","如果读书会")):
            self.assertEqual(service._checks(ambiguous, replies), [])
