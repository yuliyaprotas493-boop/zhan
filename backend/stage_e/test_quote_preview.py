"""Check owner-only preview against the actual HTTP service with no new task or persistence."""
import json
from unittest import TestCase

from batch2_protocol import Refusal
from . import test_deliberation_blackbox as http
from .deliberations import dispatch

PATH = http.LIST + "/quote-preview"
BODY = dict(sheet="方案,一次性元,每月元,退出元,依据\n公交,0,90,0,虚构\n单车,0,60,0,虚构\n购入,300,5,0,虚构",
            budget="900.00", start=3, end=12)


class Preview(TestCase):
    setUp = http.DeliberationBlackBox.setUp
    start = http.DeliberationBlackBox.start
    stop = staticmethod(http.DeliberationBlackBox.stop)
    no_dispatch = http.DeliberationBlackBox.no_dispatch

    def test_draft_has_no_provenance_no_reminder_and_no_new_records(self):
        _, api = self.start()
        before = api(http.LIST)
        result = api(PATH, BODY)
        self.assertEqual(set(result), {"draft", "verified", "actionAllowed"})
        self.assertFalse(result["verified"])
        self.assertFalse(result["actionAllowed"])
        self.assertEqual(result["draft"]["bands"], [
            {"from": 3, "through": 5, "best": ["单车"]}, {"from": 6, "through": 12, "best": ["购入"]}])
        self.assertEqual(api(PATH, BODY), result)
        self.assertEqual(api(http.LIST), before)
        api(http.LIST+"/from-costs", result, http.DENIED)
        api(http.LIST, dict(text="交付", requestId="r", **result), http.DENIED)
        self.assertEqual(api(http.LIST), before)
        for file in (self.base / "owner").rglob("*.db*"):
            self.assertNotIn("单车".encode(), file.read_bytes())
            self.assertNotIn(json.dumps("单车").strip('"').encode(), file.read_bytes())

    def test_bad_input_returns_location_and_no_private_data(self):
        _, api = self.start()
        invalid = dict(BODY, sheet=BODY["sheet"].replace("300", "私密输入"))
        result = api(PATH, invalid, (400,))
        self.assertIn("第 4 行", result["error"])
        self.assertIn("一次性元", result["error"])
        self.assertNotIn("私密输入", str(result))
        self.assertFalse(result["actionAllowed"])
        api(PATH, dict(BODY, approve=True), (400,))
        api(PATH, dict(BODY, sheet="A"*32769), (400,))
        api(PATH, None, (404,))

    def test_requires_local_discussion_grant(self):
        _, plain = self.start("plain", grant=False)
        plain(PATH, BODY, (403,))
        _, api = self.start()
        api(PATH, BODY, (403,), authenticated=False)
        api(PATH, BODY, (403,), foreign=True)
        (self.base / "owner" / "DELIBERATIONS_REVOKED").touch()
        api(PATH, BODY, (403,))
        api(PATH, {}, (403,))

    def test_recheck_on_both_success_and_input_error(self):
        from types import SimpleNamespace
        from unittest.mock import Mock
        for body in (BODY, {}):
            check = Mock(side_effect=[True, False])
            host = SimpleNamespace(deliberations=SimpleNamespace(authorize=check))
            with self.assertRaises(Refusal):
                dispatch(host, "quote-preview", body)
            self.assertEqual(check.call_count, 2)
