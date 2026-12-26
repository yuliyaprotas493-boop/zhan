"""Host-only checks. Fixtures below do not count as production branch acceptance."""
from copy import deepcopy
import json
import tempfile
import threading
import unittest
from unittest.mock import Mock
import urllib.error
import urllib.request

from stage_e import server
from stage_e.batch2_host import Assembly, CheckedPort, PORTS, SPEC, accepts


def sample(role, op):
    return deepcopy(next(row["request"] for row in SPEC["examples"]
                         if row["role"] == role and row["request"]["op"] == op))


def reply(m, **data):
    return dict(m, status="ok", code="OK", data=data)


class HostTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = tmp.name
        self.target = Mock()
        self.allow = lambda *_: True

    def assemble(self, factories):
        return Assembly(self.root, authorize=self.allow, resolve=Mock(), store=Mock(), factories=factories)

    def test_frozen_samples_and_missing_fields(self):
        self.assertEqual(len(SPEC["examples"]), 18)
        for row in SPEC["examples"]:
            m, role = row["request"], row["role"]
            port = CheckedPort(role, self.target, self.allow)
            self.assertTrue(accepts(role, m))
            for key in m["data"]:
                bad = deepcopy(m)
                del bad["data"][key]
                self.assertEqual(port.handle(bad)["code"], "INVALID_CONTRACT")
            self.assertEqual(port.handle(dict(m, v="wrong"))["status"], "denied")
        self.target.handle.assert_not_called()

    def test_missing_module_prevents_dispatch(self):
        factory = Mock()
        a = self.assemble({"A": factory})
        self.assertEqual(a.ports["A"].handle(sample("A", "dispatch"))["code"], "NOT_CONFIGURED")
        factory.assert_not_called()

    def test_dependency_injection(self):
        captured = {}

        def factory(root, deps):
            captured.update(deps["ports"])
            return self.target

        a = self.assemble({r: factory if r == "A" else lambda **kw: Mock() for r in PORTS})
        self.assertEqual(set(captured), set("BCDEF"))
        self.assertIs(captured["B"], a.ports["B"])
        self.assertFalse(a.snapshot()["liveDispatch"])
        self.target.handle.assert_not_called()

    def test_authority_and_wrong_key(self):
        m = sample("A", "dispatch")
        self.assertEqual(CheckedPort("A", self.target, lambda *_: False).handle(m)["code"], "NOT_AUTHORIZED")
        m["key"]["revision"] = True
        self.assertFalse(accepts("A", m))
        m["key"]["revision"] = 1
        m["key"]["attempt_id"] = None
        self.assertFalse(accepts("A", m))
        self.target.handle.assert_not_called()

    def test_unknown_no_retry(self):
        self.target.handle.side_effect = TimeoutError
        p = CheckedPort("A", self.target, self.allow)
        self.assertEqual(p.handle(sample("A", "dispatch"))["status"], "unknown")
        self.target.handle.assert_called_once()

    def test_wrong_receipt_identity(self):
        m = sample("A", "dispatch")
        out = reply(deepcopy(m), state="succeeded", receipt_ref="r1")
        out["key"]["invocation_id"] = "other"
        self.target.handle.return_value = out
        self.assertEqual(CheckedPort("A", self.target, self.allow).handle(m)["status"], "unknown")

    def test_budget_hold_and_duplicate_pool(self):
        m = sample("B", "reserve")
        m["data"]["resources"] *= 2
        self.assertFalse(accepts("B", m))
        m = sample("B", "lookup")
        self.target.handle.return_value = reply(m, state="held", reservation_id="r1", usage=None)
        out = CheckedPort("B", self.target, self.allow).handle(m)
        self.assertIsNone(out["data"]["usage"])
        self.assertEqual(out["data"]["state"], "held")

    def test_negative_facts_stay_negative(self):
        for role, op, field in [("C", "check", "current"), ("F", "validate", "valid")]:
            m = sample(role, op)
            self.target.handle.return_value = reply(m, **{field: False})
            self.assertIs(CheckedPort(role, self.target, self.allow).handle(m)["data"][field], False)

    def test_inconsistent_success(self):
        for role, op, data in [
            ("D", "evaluate", dict(machine="fail", review="pending", deliverable=True,
                                   acceptance="pending", reasons=[])),
            ("E", "verify", dict(manifest_ref="m", artifact_digest="0"*64, matched=True)),
            ("F", "compile", dict(context_ref="c", source_refs=[], chars=501)),
        ]:
            m = sample(role, op)
            self.target.handle.return_value = reply(m, **data)
            self.assertEqual(CheckedPort(role, self.target, self.allow).handle(m)["status"], "unknown")

    def test_authenticated_read_only(self):
        wb = server.Workbench(self.root)
        wb.batch2 = self.assemble({r: lambda **kw: self.target for r in PORTS})
        with server.QuietServer(("127.0.0.1", 0), server.make_handler(wb, "fixture", server.Hub())) as srv:
            thread = threading.Thread(target=srv.serve_forever, daemon=True)
            thread.start()
            try:
                url = f"http://127.0.0.1:{srv.server_port}/api/stage-e/integration"
                with self.assertRaises(urllib.error.HTTPError) as err:
                    urllib.request.urlopen(url, timeout=2)
                self.assertEqual(err.exception.code, 403)
                err.exception.close()
                for _ in range(3):
                    req = urllib.request.Request(url, headers={"Authorization": "Bearer fixture"})
                    with urllib.request.urlopen(req, timeout=2) as res:
                        self.assertEqual(json.load(res), wb.batch2.snapshot())
            finally:
                srv.shutdown()
                thread.join()
        self.assertFalse(wb.list_goals())
        self.target.handle.assert_not_called()
