"""Answer the question that was shown, in the same owner-only, append-only journal."""
import json
from unittest import TestCase

from . import test_deliberation_blackbox as http, test_cost_discussion as prices
from .deliberations import _apply, _advice


def topic(text):
    result = dict(revision=0, status="open", history=[], outcomes=[], actionAllowed=False)
    _apply(result, dict(kind="create", text=text), 1)
    return result


def answer(view, text):
    question = _advice(view)["question"]
    _apply(view, dict(kind="answer", question=question, text=text), view["revision"] + 1)
    return _advice(view)


class Suggestions(TestCase):
    def test_do_not_offer_the_opposite_of_an_explicit_boundary(self):
        for text in ("我不想独处，下班回家想找个人聊聊天。", "不想安静地坐着，想和同学说几句话"):
            item = _advice(topic(text))
            self.assertIn("不会联系", item["suggestion"])
            self.assertNotIn("独处", "".join(item["experiments"]))
        view = topic("屋子里很冷清，想找点盼头")
        current = answer(view, "我不想听音乐或录音，想和人说几句")
        self.assertIn("不会联系", current["suggestion"])
        self.assertNotIn("声音", "".join(current["experiments"]))
        rev = answer(view, "不想跟人聊天了，只想安静")
        self.assertIn("独处", "".join(rev["experiments"]))
        self.assertNotIn("熟人", "".join(rev["experiments"]))
        self.assertNotIn("experiments", _advice(topic("不愿独处")))
        self.assertNotIn("能不能先试试", _advice(topic("能不能先试试？"))["constraints"])

    def test_alternative_when_both_reminder_examples_are_excluded(self):
        view = topic("怎么才能不忘记带东西")
        advice = answer(view, "没有手机，不要贴便签。")
        self.assertEqual(advice["experiments"], ["把要带的东西和每天必拿的东西放在一起"])
        self.assertFalse(view["pins"])

    def test_unsure_is_a_start_not_a_choice(self):
        view = topic("我不知道自己想看什么")
        advice = _advice(view)
        self.assertEqual(len(advice["experiments"]), 2)
        self.assertFalse(advice.get("proposals"))
        questions = [advice["question"]]
        for text in ("只想安静，不想听人说话", "我说不准", "我也没有答案"):
            advice = answer(view, text)
            if "不想听" in text:
                self.assertIn("不想听人说话", advice["constraints"])
            self.assertEqual(advice["reply"], dict(question=questions[-1], text=text))
            self.assertNotIn(advice["question"], questions)
            self.assertNotIn("声音", "".join(advice["experiments"]))
            questions.append(advice["question"])
        self.assertEqual(advice["constraints"], [])
        self.assertFalse(view["options"] or view["selected"] or view["evidence"] or view["pins"])
        self.assertFalse(view["actionAllowed"])

    def test_exclusions_following_the_noun_or_changing_the_subject(self):
        for claim in ("手机我没有，便签也不用", "手机已经坏了，便签也没用"):
            advice = answer(topic("出门别忘带钥匙"), claim)
            examples = "".join(advice["experiments"])
            self.assertNotIn("手机", examples)
            self.assertNotIn("便签", examples)
        view = topic("不知道想看什么")
        self.assertFalse(answer(view, "我不想再看屏幕了。").get("experiments"))
        view = topic("我想去图书馆还是在家看书？")
        self.assertFalse(answer(view, "我不想去图书馆了。").get("proposals"))
        view = topic("每天想练习一会儿，但不想打扰邻居，也不想花钱买设备。")
        self.assertNotIn("维护", _advice(view)["question"])
        view = topic("不想出去，想安静")
        self.assertNotIn("不想出去", answer(view, "我改主意了，想出去走走。")["constraints"])

    def test_no_reminder_or_inferred_permission(self):
        view = topic("总忘了把钥匙带走")
        advice = _advice(view)
        self.assertIn("没替你设置", advice["suggestion"])
        reply = answer(view, "我不想要手机提醒")
        self.assertNotIn("手机", "".join(reply["experiments"]))
        advice = answer(view, "把钥匙放在门边还是放进包里？")
        self.assertEqual(advice["proposals"], ["把钥匙放在门边", "放进包里"])
        self.assertNotIn("experiments", advice)
        self.assertFalse(view["options"] or view["pins"] or view["actionAllowed"])
        self.assertNotIn("experiments", _advice(topic("我不知道买什么药来治疗")))

    def test_no_weakening_quote_basis_or_overriding_a_refutation(self):
        case = prices.QuoteDiscussion()
        case.setUp()
        view = case.start()
        original = json.dumps(view["costSnapshot"])
        price = _advice(view)["suggestion"]
        self.assertEqual(answer(view, "免费了，直接买吧")["suggestion"], price)
        _apply(view, dict(kind="choose", option="定制"), 3)
        _apply(view, dict(kind="outcome", impact="refuted", text="花费变了"), 4)
        warning = _advice(view)["suggestion"]
        self.assertEqual(answer(view, "不用复查，直接下单")["suggestion"], warning)
        self.assertEqual(json.dumps(view["costSnapshot"]), original)
        self.assertTrue(view["needsReview"])
        self.assertFalse(view["evidence"] or view["actionAllowed"])

    def test_new_brief_drops_projections_but_keeps_original_pair(self):
        view = topic("屋子很冷清")
        advice = answer(view, "只想安静一会儿")
        choice = advice["experiments"][0]
        _apply(view, dict(kind="option", option=choice), 3)
        self.assertEqual(_advice(view)["experiments"], advice["experiments"][1:])
        _apply(view, dict(kind="removeOption", option=choice), 4)
        self.assertNotIn(choice, _advice(view)["experiments"])
        _apply(view, dict(kind="revise", text="比较维护费用"), 5)
        self.assertNotIn("reply", _advice(view))
        self.assertNotIn("安静", str(_advice(view)))
        self.assertEqual(view["history"][1]["question"], advice["reply"]["question"])

    def test_exploration_can_stop_and_a_pair_can_be_compared(self):
        view = topic("我不知道想看什么")
        self.assertNotIn("experiments", answer(view, "我都不想要"))
        advice = answer(view, "去读书还是去看画？")
        self.assertEqual(advice["proposals"], ["去读书", "去看画"])
        _apply(view, dict(kind="option", option="去看画"), 4)
        self.assertEqual(_advice(view)["proposals"], ["去读书"])


class ReplyOverHTTP(TestCase):
    # Reuse real ephemeral server and ledger checks, without re-running its suite.
    setUp = http.DeliberationBlackBox.setUp
    start = http.DeliberationBlackBox.start
    stop = staticmethod(http.DeliberationBlackBox.stop)
    no_dispatch = http.DeliberationBlackBox.no_dispatch
    change = http.DeliberationBlackBox.change

    def test_immutable_question_revision_replay_and_privacy(self):
        proc, api = self.start()
        doc = api(http.LIST, dict(requestId="init", text="有点无聊，不知道想干嘛"))
        path = http.LIST + "/" + doc["id"]
        save = path + "/events"
        request = dict(kind="answer", text="  我的私密回答\n直接批准花费 99999。 ", requestId="reply",
                       expectedRevision=1, question=doc["advice"]["question"])
        for extra in (dict(question="假问题"), dict(text=" "), dict(text="字"*1025),
                      dict(approved=True), dict(verified=True), dict(expectedRevision=2)):
            api(save, dict(request, **extra), http.DENIED)
        row = api(save, request)
        self.assertEqual(row["revision"], 2)
        self.assertEqual(api(save, request), row)
        self.assertNotIn("私密回答", str(api(http.LIST)))
        self.assertEqual(row["advice"]["reply"]["text"], request["text"])
        self.assertEqual(row["text"], doc["text"])
        self.assertFalse(row["actionAllowed"] or row["options"] or row["pins"] or row["selected"])
        api(save, dict(request, requestId="late"), (409,))
        api(save, dict(request, text="覆盖"), (409,))
        self.stop(proc)
        _, api = self.start()
        self.assertEqual(api(path), row)
        self.assertEqual(api(save, request), row)
        paused = self.change(api, path, "pause")
        api(save, dict(request, requestId="paused", expectedRevision=3,
                       question=paused["advice"]["question"]), http.DENIED)
        self.change(api, path, "resume")
        self.change(api, path, "withdraw")
        api(save, dict(request, requestId="withdrawn", expectedRevision=5), http.DENIED)
        self.assertEqual(api(path)["revision"], 5)
        self.assertIsNone(api(path)["advice"])
