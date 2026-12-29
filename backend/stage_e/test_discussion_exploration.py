"""Reversible, local suggestions from a single private journal. No model or worker."""
from copy import deepcopy
from unittest import TestCase

from .deliberations import _advice, _apply
from .test_discussion_reply import answer, topic


class Exploration(TestCase):
    def test_first_visit_through_the_main_action_is_still_a_discussion(self):
        view = dict(revision=0, status="open", history=[], outcomes=[], actionAllowed=False)
        _apply(view, dict(kind="create", requestedWork=True,
                         text="第一次一个人住。吃过晚饭总觉得缺点什么，又说不清想干嘛。你能带我试试看吗？我连自己想不想改变都不知道。"), 1)
        first = _advice(view)
        self.assertIn("samples", first)
        second = answer(view, "昨天洗完碗时楼下传来几声笑，我在窗边多站了会儿。可我不想出门也不想和别人说话。先给我试一下，我才知道喜不喜欢。")
        third = answer(view, "没有说不合适。我想先试，不想先选，也想保留什么都不做的自由。")
        for result in (second, third):
            self.assertEqual(result["samples"][0], "company")
        self.assertEqual(third["priorConstraints"], ["可我不想出门", "也不想和别人说话"])
        self.assertFalse(view["actionAllowed"] or view["options"] or view["selected"])
        for t in ("不确定，帮我打开电视", "不知道看什么，请查重文件", "说不清，先转账"):
            self.assertNotIn("samples", _advice(topic(t)))

    def test_start_without_a_goal_or_device_knowledge(self):
        for text in ("我不懂遥控器，连自己想不想看都不知道", "我都不知道想不想看电视",
                     "不知道想做什么", "有点无聊", "我也说不准"):
            with self.subTest(text=text):
                view = topic(text)
                original = deepcopy(view)
                item = _advice(view)
                samples = item["samples"]
                self.assertTrue(1 <= len(samples) <= 3)
                self.assertEqual(len(set(samples)), len(samples))
                self.assertLessEqual(set(samples), {"quiet", "story", "reset", "company", "curious"})
                self.assertFalse(item.get("proposals") or item["candidates"])
                self.assertEqual(_advice(view), item)
                self.assertEqual(view, original)

    def test_presence_does_not_require_conversation_or_going_out(self):
        view = topic("晚饭后一个人在家觉得空落落，不知道想做什么")
        first = _advice(view)
        self.assertNotIn("什么时候", first["question"])
        text = "我愿意在窗边听别人笑，不想出门，也不想说话，先给我试一下"
        second = answer(view, text)
        self.assertEqual(second["constraints"], ["不想出门", "也不想说话"])
        third = answer(view, "我没有说不合适")
        self.assertEqual(third["constraints"], [])
        self.assertEqual(third["priorConstraints"], second["constraints"])
        self.assertEqual(len({a["question"] for a in (first, second, third)}), 3)
        for item in (second, third):
            self.assertEqual(item["samples"][0], "company")
            self.assertNotIn("独处", str(item.get("experiments")))
            self.assertNotIn("不合适", item["question"])
        changed = answer(view, "现在可以出门了")
        self.assertEqual(changed["priorConstraints"], ["也不想说话"])
        self.assertNotIn("priorConstraints", answer(view, "愿意聊天了"))
        self.assertEqual(answer(view, "现在特别想听一段故事")["samples"][0], "story")
        self.assertEqual(view["history"][1]["text"], text)
        self.assertFalse(view["options"] or view["pins"] or view["evidence"] or view["actionAllowed"])

    def test_negative_preference_is_local_and_can_be_corrected(self):
        view = topic("不知道看什么，不想出门")
        no = answer(view, "不喜欢故事但想看点风景")
        self.assertEqual(no["samples"][0], "quiet")
        self.assertNotIn("story", no["samples"])
        self.assertNotIn("故事", str(no.get("experiments")))
        yes = answer(view, "我不是不喜欢故事，想试一个故事")
        self.assertEqual(yes["samples"][0], "story")
        self.assertEqual(yes["priorConstraints"], ["不想出门"])
        self.assertEqual(yes["constraints"], [])
        away = answer(view, "我不想再看屏幕了")
        self.assertEqual(away.get("samples"), ["reset"])
        self.assertNotIn("experiments", away)
        again = answer(view, "我改主意了，可以看屏幕了，想看风景")
        self.assertEqual(again["samples"][0], "quiet")
        self.assertEqual(again["priorConstraints"], ["不想出门"])

    def test_replacing_earlier_interest_preserves_independent_limits(self):
        view = topic("不想出门，想和人说几句话")
        self.assertIn("熟人", str(_advice(view)["experiments"]))
        quiet = answer(view, "我改主意了，只想独处")
        self.assertEqual(quiet["samples"][0], "quiet")
        self.assertNotIn("熟人", str(quiet["experiments"]))
        people = answer(view, "现在想要有人陪，还是不想聊天")
        self.assertEqual(people["samples"][0], "company")
        self.assertEqual(people["priorConstraints"], ["不想出门"])
        self.assertNotIn("独处", str(people["experiments"]))

    def test_decline_persists_until_new_brief_but_does_not_erase_original_words(self):
        for refusal in ("我都不想要", "先停一下", "这些都不合适", "这两个都不太合适", "别再推荐了", "不想试了", "算了", "先停在这里", "这个不适合我", "不看了"):
            with self.subTest(refusal=refusal):
                view = topic("想看点什么，不想出门")
                for text in (refusal, "我也不知道"):
                    item = answer(view, text)
                    self.assertNotIn("samples", item)
                    self.assertNotIn("experiments", item)
                    self.assertNotIn("为什么", item["question"])
                _apply(view, dict(kind="revise", text="有点无聊"), 4)
                fresh = _advice(view)
                self.assertTrue(fresh.get("samples"))
                self.assertNotIn("priorConstraints", fresh)
                self.assertNotIn("reply", fresh)
                self.assertEqual(view["history"][1]["text"], refusal)

    def test_no_samples_for_orders_risk_prices_decisions_or_drift(self):
        for text in ("不清楚选什么基金", "空落落的，不想活了", "我想安静地看一下合同",
                     "帮我打开电视", "我不知道手术风险", "我想知道今天的天气", "电视要付费吗",
                     "不知道想做什么，先执行", "别人说不想出门", "总忘带钥匙"):
            with self.subTest(text=text):
                self.assertNotIn("samples", _advice(topic(text)))
        view = dict(revision=0, status="open", history=[], outcomes=[], actionAllowed=False)
        _apply(view, dict(kind="create", text="我想看点什么", requestedWork=True), 1)
        self.assertNotIn("samples", _advice(view))
        for text in ("费用多少", "风险是什么", "帮我播放电影", "批准下单", "我要给电脑换硬盘", "我想把电视接上家庭网络"):
            with self.subTest(text=text):
                item = answer(topic("我不知道想不想看"), text)
                self.assertNotIn("samples", item)
                self.assertNotIn("experiments", item)
        view = topic("我想看点什么")
        answer(view, "有费用吗")
        self.assertNotIn("samples", answer(view, "想看故事"))

    def test_exploration_expires_when_comparing_and_does_not_override_evidence(self):
        view = topic("不知道想看什么")
        item = answer(view, "去郊游还是看电影？")
        self.assertEqual(item["proposals"], ["去郊游", "看电影"])
        self.assertNotIn("samples", item)
        self.assertNotIn("samples", answer(view, "我还不知道"))
        view = topic("我不知道想看什么")
        option = _advice(view)["experiments"][0]
        _apply(view, dict(kind="option", option=option), 2)
        self.assertNotIn("samples", _advice(view))
        _apply(view, dict(kind="evidence", option=option, position="challenge", source="日记", text="眼睛累"), 3)
        original = _advice(view)["suggestion"]
        item = answer(view, "我想看点故事")
        self.assertEqual(item["suggestion"], original)
        self.assertNotIn("samples", item)
        _apply(view, dict(kind="removeOption", option=option), 5)
        self.assertNotIn(option, _advice(view).get("experiments", []))
        self.assertNotIn("samples", _advice(view))
