"""A failed match may become a private discussion. It is never a scheduled order."""
import json
from unittest import TestCase

from . import test_deliberation_blackbox as http


class UnmatchedWish(TestCase):
    setUp = http.DeliberationBlackBox.setUp
    start = http.DeliberationBlackBox.start
    stop = staticmethod(http.DeliberationBlackBox.stop)
    no_dispatch = http.DeliberationBlackBox.no_dispatch
    change = http.DeliberationBlackBox.change

    def test_keeps_request_separate_through_restart_and_revision(self):
        proc, api = self.start()
        text = "  帮我整理小区活动计划，找人分工，明天给我一份安排  "
        self.assertIs(api("/intent-preview", {"text": text.strip()}, (403,))["canDiscuss"], True)
        body = dict(requestId="wanted-work", text=text, requestedWork=True)
        row = api(http.LIST, body)
        self.assertEqual(row, api(http.LIST, body))
        self.assertEqual(row["original"], text)
        self.assertIs(row["history"][0]["requestedWork"], True)
        api(http.LIST, dict(requestId="wanted-work", text=text), http.DENIED)
        other = api(http.LIST, dict(requestId="just-notes", text=text))
        self.assertNotEqual(row["id"], other["id"])
        self.assertNotIn("requestedWork", other["history"][0])
        path = http.LIST + "/" + row["id"]
        self.change(api, path, "visibility", hidePreview=True)
        changed = self.change(api, path, "revise", text="生成项目文件校验清单")
        self.assertIs(changed["history"][0]["requestedWork"], True)
        self.assertNotIn("requestedWork", changed["history"][-1])
        self.stop(proc)
        _, api = self.start()
        self.assertEqual(api(path), changed)
        self.assertEqual(api(http.LIST, body), changed)
        listing = api(http.LIST)
        self.assertEqual(len(listing["items"]), 2)
        self.assertNotIn("requestedWork", json.dumps(listing))
        self.assertNotIn(changed["text"], json.dumps(listing, ensure_ascii=False))

    def test_rejects_wrong_routes_without_changing_a_normal_note(self):
        _, api = self.start()
        body = dict(http.CREATE, requestedWork=True)
        for wrong in (False, 1, 0, None, "true", {}, []):
            api(http.LIST, dict(body, requestedWork=wrong), http.DENIED)
        for extras in ({"hidePreview": True}, {"grant": True}, {"status": "queued"},
                       {"text": "生成项目文件校验清单"}, {"text": " 请帮我生成一份项目文件校验清单。 "}):
            api(http.LIST, dict(body, **extras), http.DENIED)
        api(http.LIST, body, (403,), authenticated=False)
        api(http.LIST, body, (403,), foreign=True)
        self.assertEqual(api(http.LIST)["items"], [])
        row = api(http.LIST, http.CREATE)
        path = http.LIST + "/" + row["id"]
        api(path + "/events", dict(body, requestId="forbidden", kind="revise", expectedRevision=1),
            http.DENIED)
        self.assertEqual(api(path), row)
