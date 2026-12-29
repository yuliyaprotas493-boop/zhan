"""Owner HTTP tests using only disposable local discussion fixtures."""
import json
from unittest import TestCase

from . import test_deliberation_blackbox as http


class Visibility(TestCase):
    setUp = http.DeliberationBlackBox.setUp
    start = http.DeliberationBlackBox.start
    stop = staticmethod(http.DeliberationBlackBox.stop)
    no_dispatch = http.DeliberationBlackBox.no_dispatch
    change = http.DeliberationBlackBox.change
    fresh = http.DeliberationBlackBox.fresh

    def test_explicit_visibility_replay_restart_and_revocation(self):
        proc, api = self.start()
        create = dict(http.CREATE, hidePreview=True)
        topic = api(http.LIST, create)
        path = http.LIST + "/" + topic["id"]
        self.assertTrue(topic["hidePreview"])
        self.assertEqual(topic, api(http.LIST, create))
        api(http.LIST, http.CREATE, http.DENIED)
        self.change(api, path, "option", option=http.A)
        before = self.change(api, path, "choose", option=http.A, reason="个人缘由")
        self.assertTrue(before["hidePreview"])
        listing = api(http.LIST)
        item, = listing["items"]
        self.assertEqual(item["text"], "已隐藏的想法")
        self.assertIsNone(item["selected"])
        self.assertIs(item["hidePreview"], True)
        for secret in ("家庭机器人", http.A, "个人缘由"):
            self.assertNotIn(secret, json.dumps(listing, ensure_ascii=False))
        self.stop(proc)
        _, api = self.start()
        self.assertEqual(api(path), before)
        self.assertEqual(api(http.LIST), listing)
        post = path + "/events"
        restore = dict(kind="visibility", hidePreview=False, requestId="restore", expectedRevision=3)
        api(post, restore, (403,), authenticated=False)
        api(post, restore, (403,), foreign=True)
        after = api(post, restore)
        self.assertEqual(api(post, restore), after)
        self.assertEqual(before["history"], after["history"][:-1])
        self.assertIs(after["hidePreview"], False)
        for key in ("original", "text", "advice", "options", "selected", "reason", "needsReview"):
            self.assertEqual(after[key], before[key])
        self.assertEqual(api(http.LIST)["items"][0]["selected"], http.A)
        api(post, dict(restore, requestId="stale", hidePreview=True), (409,))
        (self.base / "owner" / "DELIBERATIONS_REVOKED").touch()
        api(post, dict(restore, requestId="revoked", expectedRevision=4, hidePreview=True), (403,))
        api(path, expected=(403,))
        api(http.LIST, expected=(403,))

    def test_old_format_strict_boolean_and_terminal_states(self):
        _, api, path = self.fresh()
        first = api(path)
        self.assertEqual(api(http.LIST, dict(http.CREATE, hidePreview=False)), first)
        self.assertNotIn("hidePreview", first["history"][0])
        self.assertIs(first["hidePreview"], False)
        post = path + "/events"
        cmd = dict(kind="visibility", expectedRevision=1, requestId="change", hidePreview=True)
        for invalid in (0, 1, None, "true", [], {}):
            api(http.LIST, dict(http.CREATE, requestId="invalid", hidePreview=invalid), http.DENIED)
            api(post, dict(cmd, hidePreview=invalid), http.DENIED)
        api(post, dict(cmd, hidePreview=False), http.DENIED)
        api(post, dict(cmd, extra=True), http.DENIED)
        self.assertEqual(first, api(path))
        self.change(api, path, "pause")
        api(post, dict(cmd, expectedRevision=2), http.DENIED)
        self.change(api, path, "withdraw")
        api(post, dict(cmd, expectedRevision=3), http.DENIED)

    def test_hidden_feedback_cannot_match_another_discussion(self):
        _, api, path = self.fresh()
        self.change(api, path, "option", option=http.A)
        self.change(api, path, "choose", option=http.A)
        self.change(api, path, "outcome", impact="confirmed", text="所在材料私密")
        self.change(api, path, "remember", outcomeRevision=4, trigger="下次讨论")
        other = api(http.LIST, dict(requestId="other", text="下次讨论"))
        other_path = http.LIST + "/" + other["id"]
        self.assertEqual(len(other["reminderMatches"]), 1)
        self.change(api, path, "visibility", hidePreview=True)
        redacted = api(other_path)
        self.assertEqual(redacted["reminderMatches"], [])
        for secret in (http.A, "所在材料私密"):
            self.assertNotIn(secret, json.dumps(redacted, ensure_ascii=False))
        self.change(api, path, "visibility", hidePreview=False)
        self.assertEqual(api(other_path), other)

    def test_requested_privacy_is_sticky_until_explicit_restore(self):
        _, api = self.start()
        row = api(http.LIST, dict(http.CREATE, text="请保密", hidePreview=False))
        self.assertTrue(row["hidePreview"])
        path = http.LIST + "/" + row["id"]
        edit = lambda kind, **data: self.change(api, path, kind, **data)
        self.assertTrue(edit("revise", text="可以公开了")["hidePreview"])
        edit("visibility", hidePreview=False)
        self.assertTrue(edit("revise", text="不要在首页显示")["hidePreview"])
        view = edit("visibility", hidePreview=False)
        answer = edit("answer", question=view["advice"]["question"], text="请 帮我保密")
        self.assertTrue(answer["hidePreview"])
        self.assertEqual(answer["advice"], edit("visibility", hidePreview=False)["advice"])
        self.assertTrue(edit("option", option="暂时不要公开")["hidePreview"])
        edit("visibility", hidePreview=False)
        self.assertTrue(edit("choose", option="暂时不要公开", reason="不要在列表展示")["hidePreview"])
        edit("visibility", hidePreview=False)
        self.assertTrue(edit("outcome", impact="confirmed", text="请保密")["hidePreview"])
        edit("visibility", hidePreview=False)
        row = edit("evidence", option="暂时不要公开", position="support", text="材料", source="请保密")
        self.assertTrue(row["hidePreview"])

    def test_cost_assumptions_and_choice_unchanged(self):
        from . import test_cost_discussion as costs
        from .deliberations import _apply, _advice
        from copy import deepcopy
        trial = costs.QuoteDiscussion()
        trial.setUp()
        view = trial.start()
        _apply(view, dict(kind="choose", option="租用", reason="灵活"), 2, advice_at_choice=_advice(view))
        before, advice = deepcopy(view), _advice(view)
        for n, hidden in enumerate((True, False), 3):
            _apply(view, dict(kind="visibility", hidePreview=hidden), n)
            self.assertEqual(_advice(view), advice)
            self.assertEqual(view["history"][:2], before["history"])
            for key in ("costSnapshot", "options", "selected", "reason", "actionAllowed", "needsReview"):
                self.assertEqual(view[key], before[key])
