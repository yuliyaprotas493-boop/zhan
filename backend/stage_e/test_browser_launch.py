from concurrent.futures import ThreadPoolExecutor
from unittest import TestCase
from unittest.mock import Mock, patch
from batch2_protocol import Refusal
from .browser_launch import Launch, launch_browser


class LocalLaunch(TestCase):
    def setUp(self):
        self.host = Mock(rehearsal=True)
        self.ticket = Launch(8989, self.host)
        self.headers = {"Host": "127.0.0.1:8989", "Origin": "http://127.0.0.1:8989"}
        self.body = dict(code=self.ticket._code)

    def test_exact_origin_and_one_use(self):
        for override in ({"Origin":"null"}, {"Host":"127.0.0.1"}, {"Origin":"http://127.0.0.1:8988"},
                         {"Sec-Fetch-Site":"cross-site"}):
            self.assertIsNone(self.ticket.redeem({**self.headers, **override}, self.body))
        for bad in (None, {}, {"code":""}, {"code":1}, dict(self.body, allow=True)):
            self.assertIsNone(self.ticket.redeem(self.headers, bad))
        with ThreadPoolExecutor(max_workers=6) as pool:
            values = list(pool.map(lambda _: self.ticket.redeem(self.headers, self.body), range(12)))
        cookie, = filter(bool, values)
        self.assertIn("HttpOnly", cookie)
        self.assertIn("SameSite=Strict", cookie)
        self.host.plan.assert_called_once()

    def test_revoked_wrong_mode_or_expired(self):
        self.host.rehearsal = False
        self.assertIsNone(self.ticket.redeem(self.headers, self.body))
        self.host.rehearsal = True
        t = Launch(8989, self.host)
        with patch("stage_e.browser_launch.monotonic", return_value=t._until):
            self.assertIsNone(t.redeem(self.headers, dict(code=t._code)))
        self.host.plan.side_effect = Refusal("UNAUTHORIZED_PLAN")
        self.assertIsNone(t.redeem(self.headers, dict(code=t._code)))

    def test_link_private_terminal_only(self):
        server = type("Server", (), {"server_port": 8989})()
        with patch("stage_e.browser_launch.sys.stdout") as out:
            out.isatty.return_value = False
            with self.assertRaises(ValueError), launch_browser(server, self.host, False, link=True):
                self.fail("refused terminal")
            out.write.assert_not_called()
            out.isatty.return_value = True
            with launch_browser(server, self.host, False, link=True):
                ticket = server.local_launch
                self.assertIn(ticket.link(), [c.args[0] for c in out.write.call_args_list])
            self.assertFalse(hasattr(server, "local_launch"))
            self.assertIsNone(ticket.redeem(self.headers, {"code": ticket._code}))

    def test_offer_keeps_one_ticket_and_never_writes_to_redirected_output(self):
        with patch("stage_e.browser_launch.sys.stdout") as out:
            out.isatty.return_value = False
            self.ticket.offer_link()
            out.write.assert_not_called()
            out.isatty.return_value = True
            self.ticket.offer_link()
            self.assertIn(self.ticket.link(), [x.args[0] for x in out.write.call_args_list])
            issued = self.ticket.redeem(self.headers, self.body)
            self.assertIn("HttpOnly", issued)
            out.reset_mock()
            self.ticket.offer_link()
            out.write.assert_not_called()
            self.assertIsNone(self.ticket.redeem(self.headers, self.body))

    def test_late_terminal_fallback_cannot_extend_an_expired_ticket(self):
        with patch("stage_e.browser_launch.sys.stdout") as out:
            out.isatty.return_value = True
            with patch("stage_e.browser_launch.monotonic",return_value=self.ticket._until+1):
                self.ticket.offer_link()
                out.write.assert_not_called()
                self.assertIsNone(self.ticket.redeem(self.headers, self.body))
