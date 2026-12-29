"""Independent owner-only reminder checks via real project_server HTTP."""
from concurrent.futures import ThreadPoolExecutor
from itertools import count
import json
from threading import Barrier
from unittest import TestCase

from stage_e import test_deliberation_blackbox as prior


LIST = "/deliberations"
KEY = "家庭机器人"
OUTCOME = "两周试用中出现三次误判"
OPTION = "室内整理"
PRIVATE = ("未公开的旧愿望", "未公开的选择理由", "未公开的证据", "未保存的另一次反馈")


class ReminderBlackBox(TestCase):
    def setUp(self):
        # Compose the established process fixture without inheriting its test methods.
        self.host = prior.DeliberationBlackBox()
        self.addCleanup(self.host.doCleanups)
        self.host.setUp()
        self.serial = count()
        self.proc, self.api = self.host.start()
        self.assertIs(self.api("/workspaces")["deliberations"], True)

    def tearDown(self):
        self.assertFalse(list(self.host.base.glob("*/private/review-requests/*")))
        self.assertFalse(list(self.host.base.rglob("*.sig")))

    def key(self):
        return f"trial-{next(self.serial)}"

    def create(self, text, api=None):
        view = (api or self.api)(LIST, dict(text=text, requestId=self.key()))
        self.assertEqual(view["original"], text)
        return LIST + "/" + view["id"]

    def command(self, path, kind, **attrs):
        return dict(kind=kind, requestId=self.key(), expectedRevision=self.api(path)["revision"], **attrs)

    def change(self, path, kind, **attrs):
        command = self.command(path, kind, **attrs)
        view = self.api(path + "/events", command)
        self.assertEqual(view["revision"], command["expectedRevision"] + 1)
        self.assertEqual(self.api(path), view)
        return view

    def reject(self, path, kind, **attrs):
        before = self.api(path)
        self.api(path + "/events", self.command(path, kind, **attrs), prior.DENIED)
        self.assertEqual(self.api(path), before)

    def source(self, impact="confirmed"):
        path = self.create(KEY + PRIVATE[0])
        for option in (OPTION, "只作访谈"):
            self.change(path, "option", option=option)
        self.change(path, "evidence", option=OPTION, position="support", text=PRIVATE[2], source="公开演练")
        self.change(path, "choose", option=OPTION, reason=PRIVATE[1])
        self.change(path, "outcome", text=PRIVATE[3], impact="unclear")
        view = self.change(path, "outcome", text=OUTCOME, impact=impact)
        return path, view["outcomes"][-1]

    def enable(self, source, result, trigger=KEY):
        return self.change(source, "remember", outcomeRevision=result["revision"], trigger=trigger)

    def match(self, target, source, result, trigger=KEY):
        view = self.api(target)
        for secret in PRIVATE:
            self.assertNotIn(secret, json.dumps(view, ensure_ascii=False))
        actual, = view["reminderMatches"]
        self.assertEqual(actual, dict(topicId=source.split("/")[-1], outcomeRevision=result["revision"],
                                      trigger=trigger, option=result["option"], impact=result["impact"],
                                      text=result["text"], at=result["at"], verified=False))
        self.assertIs(actual["verified"], False)
        return view

    def empty(self, *paths):
        for path in paths:
            self.assertEqual(self.api(path)["reminderMatches"], [])

    def test_opt_in_projection_does_not_change_choices_or_advice(self):
        source, result = self.source("refuted")
        target = self.create(KEY + "试用")
        self.change(target, "option", option=OPTION)
        self.change(target, "option", option="延后")
        self.change(target, "evidence", option=OPTION, position="challenge", text="费用未知", source="公开记录")
        before = self.change(target, "choose", option="延后", reason="暂缓")
        source_before = self.api(source)
        self.assertEqual(source_before["pins"], [])
        self.empty(source, target)
        enabled = self.enable(source, result)
        self.assertEqual(enabled["pins"], [dict(outcomeRevision=result["revision"], trigger=KEY)])
        for field in ("selected", "needsReview", "advice", "options", "evidence", "outcomes"):
            self.assertEqual(source_before[field], enabled[field])
        self.empty(source)
        self.assertEqual(self.match(target, source, result), dict(before, reminderMatches=[
            dict(topicId=enabled["id"], outcomeRevision=result["revision"], trigger=KEY, option=OPTION,
                 impact="refuted", text=OUTCOME, at=result["at"], verified=False)]))
        self.assertNotIn(OUTCOME, json.dumps(self.api(LIST), ensure_ascii=False))
        self.assertFalse(self.api("/workspaces")["workspaces"])

    def test_current_text_substring_and_exact_option_normalization(self):
        source, result = self.source()
        target = self.create("先评估ＭｉＮｉ　　ＲＯＢＯＴ试用")
        options = self.create("先列出方向")
        unrelated = self.create("一般问题")
        self.change(unrelated, "option", option="mini robot 试用")
        self.change(unrelated, "evidence", option="mini robot 试用", position="challenge",
                    text="mini robot", source="演练")
        self.change(unrelated, "choose", option="mini robot 试用", reason="mini robot")
        self.enable(source, result, "  Mini Robot  ")
        self.match(target, source, result, "Mini Robot")
        self.empty(options, unrelated)
        self.change(options, "option", option="ｍｉｎｉ   ROBOT")
        self.match(options, source, result, "Mini Robot")
        self.change(options, "removeOption", option="ｍｉｎｉ   ROBOT")
        self.change(target, "revise", text="只比较服务质量")
        self.empty(options, target)

    def test_revision_and_trigger_contract(self):
        source, result = self.source()
        rev = result["revision"]
        for bad in (True, str(rev), None, float(rev), 0, -1, 1, rev - 2, rev + 1):
            with self.subTest(revision=bad):
                self.reject(source, "remember", outcomeRevision=bad, trigger=KEY)
        for bad in ("", "  ", "a", "--", "1-", "甲" * 49, "甲\n乙", "甲\t乙", "甲\r乙",
                    "甲\x7f乙", "甲\u0085乙", "甲\u2028乙", "甲\u2029乙", 123):
            with self.subTest(trigger=bad):
                self.reject(source, "remember", outcomeRevision=rev, trigger=bad)
        self.reject(source, "remember", outcomeRevision=rev, trigger=KEY, verified=True)
        self.reject(source, "remember", outcomeRevision=rev, trigger=KEY, text="自行修改")
        self.reject(source, "remember", outcomeRevision=rev)
        self.enable(source, result, "Ａ9")
        self.reject(source, "remember", outcomeRevision=rev, trigger=KEY)
        self.reject(source, "forget", outcomeRevision=rev, trigger=KEY)
        self.reject(source, "forget", outcomeRevision=str(rev))
        self.reject(source, "forget", outcomeRevision=rev - 1)
        first = self.api(source)["outcomes"][0]
        self.enable(source, first, "甲" * 48)
        self.assertEqual(len(self.api(source)["pins"]), 2)

    def test_source_lifecycle_and_old_feedback_cannot_be_saved_after_revision(self):
        source, result = self.source()
        target = self.create(KEY)
        self.enable(source, result)
        self.match(target, source, result)
        self.change(source, "pause")
        self.empty(target)
        self.change(source, "resume")
        self.match(target, source, result)
        self.change(source, "revise", text="改为讨论室内照明")
        self.empty(target)
        self.reject(source, "remember", outcomeRevision=result["revision"] - 1, trigger=KEY)
        self.assertEqual(self.api(source)["pins"], [])
        second, newer = self.source()
        self.enable(second, newer)
        self.match(target, second, newer)
        self.change(second, "withdraw")
        self.empty(target)

    def test_target_lifecycle(self):
        source, result = self.source()
        self.enable(source, result)
        target = self.create("再谈" + KEY)
        self.match(target, source, result)
        self.change(target, "pause")
        self.empty(target)
        self.change(target, "resume")
        self.match(target, source, result)
        self.change(target, "withdraw")
        self.empty(target)

    def restart(self):
        self.host.stop(self.proc)
        self.proc, self.api = self.host.start()

    def test_forget_and_old_retry_after_restart(self):
        source, result = self.source()
        target = self.create(KEY)
        url = source + "/events"
        cmd = self.command(source, "remember", outcomeRevision=result["revision"], trigger=KEY)
        saved = self.api(url, cmd)
        self.restart()
        self.assertEqual(self.api(source), saved)
        self.match(target, source, result)
        self.api(url, cmd)
        self.assertEqual(self.api(source), saved)
        forgotten = self.change(source, "forget", outcomeRevision=result["revision"])
        self.assertEqual(forgotten["pins"], [])
        self.assertEqual(forgotten["outcomes"], saved["outcomes"])
        self.empty(target)
        self.restart()
        self.api(url, cmd)
        self.assertEqual(self.api(source), forgotten)
        self.empty(target)
        self.assertFalse(self.api("/workspaces")["workspaces"])

    def test_owner_authority_and_separate_projects(self):
        source, result = self.source()
        target = self.create(KEY)
        cmd = self.command(source, "remember", outcomeRevision=result["revision"], trigger=KEY)
        self.api(source + "/events", cmd, (403,), foreign=True)
        self.api(source + "/events", cmd, (403,), authenticated=False)
        self.empty(target)
        self.api(source + "/events", cmd)
        self.match(target, source, result)
        _, other = self.host.start("other")
        unrelated = self.create(KEY, other)
        self.assertEqual(other(unrelated)["reminderMatches"], [])
        other(source, expected=(400, 403, 404))
        _, readonly = self.host.start("readonly", grant=False)
        readonly(LIST, expected=(403,))
        readonly(source + "/events", cmd, (403,))
        (self.host.base / "owner" / "DELIBERATIONS_REVOKED").touch()
        self.api(target, expected=(403,))
        self.api(source + "/events", cmd, (403,))
        self.restart()
        self.api(target, expected=(403,))
        self.assertFalse(self.api("/workspaces").get("deliberations"))
        self.assertEqual(other(unrelated)["reminderMatches"], [])

    def test_global_revocation(self):
        source, result = self.source()
        self.enable(source, result)
        target = self.create(KEY)
        self.match(target, source, result)
        cmd = self.command(source, "forget", outcomeRevision=result["revision"])
        (self.host.base / "owner" / "REVOKED").touch()
        self.api(source, expected=(403,))
        self.api(target, expected=(403,))
        self.api(source + "/events", cmd, (403,))

    def race(self, source, one, two):
        ready = Barrier(2, timeout=5)

        def submit(body):
            ready.wait()
            return self.api(source + "/events", body, (200, 409), status=True)

        with ThreadPoolExecutor(max_workers=2) as pool:
            return sorted(pool.map(submit, (one, two)))

    def test_concurrent_replay_and_competing_forget(self):
        source, result = self.source()
        target = self.create(KEY)
        cmd = self.command(source, "remember", outcomeRevision=result["revision"], trigger=KEY)
        self.assertEqual(self.race(source, cmd, cmd), [200, 200])
        self.assertEqual(self.api(source)["revision"], cmd["expectedRevision"] + 1)
        self.match(target, source, result)
        forget = self.command(source, "forget", outcomeRevision=result["revision"])
        self.assertEqual(self.race(source, forget, dict(forget, requestId=self.key())), [200, 409])
        self.assertEqual(self.api(source)["revision"], forget["expectedRevision"] + 1)
        self.empty(target)
