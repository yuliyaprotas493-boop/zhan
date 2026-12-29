"""Loopback-only office governance checks against the actual project server."""
from contextlib import closing
from http.client import HTTPConnection
import json
import os
from pathlib import Path
import select
import subprocess
import sys
from tempfile import TemporaryDirectory
from unittest import TestCase
from urllib.parse import urlsplit

import stage_e


DENIED = (400, 403, 409)


class OfficeBlackBox(TestCase):
    def setUp(self):
        self.base = Path(self.enterContext(TemporaryDirectory()))
        self.reviewer = self.base / "reviewer.json"
        # No work or reviews are submitted. There is no corresponding private key.
        self.reviewer.write_text(json.dumps(dict(member="unused", instance="offline",
                                                 family="unused", public_key="00" * 32)))

    @staticmethod
    def stop(proc):
        if proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait()
        proc.stdout.close()

    def start(self, name="owner", *, manage=True, may_refuse=False):
        root = self.base / name
        src = self.base / (name + "-source")
        if not src.exists():
            src.mkdir()
            (src / "input.txt").write_text("private input")
        env = dict(os.environ, STAGE_E_MODEL_ALLOW_PAID="0", STAGE_E_MODEL_ROUTE_FILE="",
                   CONSOLE_DATA_DIR=str(self.base / "data"), GENAI_SPANS_DB=str(self.base / "spans.db"))
        if env.get("TEST_STAGE_E_STATIC"):
            env["TEST_STAGE_E_STATIC"] = str(Path(env["TEST_STAGE_E_STATIC"]).resolve())
        launch = """from stage_e import project_server as s
import os
from pathlib import Path
if os.environ.get("TEST_STAGE_E_STATIC"):
    s.STATIC = Path(os.environ["TEST_STAGE_E_STATIC"])
s.main()"""
        args = [sys.executable, "-B", "-u", "-c", launch, "--workspace", str(root),
                "--project", str(src), "--organization", str(self.base / "org"),
                "--reviewer", str(self.reviewer), "--port", "0", "--rehearsal"]
        if manage:
            args.append("--manage-seats")
        proc = subprocess.Popen(args, cwd=Path(stage_e.__file__).resolve().parents[2], env=env,
                                stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        self.addCleanup(self.stop, proc)
        self.assertTrue(select.select([proc.stdout], [], [], 20)[0], "server did not announce a port")
        first = proc.stdout.readline()
        if not first.startswith("http://127.0.0.1:"):
            proc.wait(timeout=5)
            output = proc.stdout.read()
            if may_refuse and proc.returncode and "unrecognized arguments" not in first + output:
                self.assertRegex(first + output, r"(?i)authority|seat|governance|conflict|refusal")
                return None
            self.fail(first + output)
        port = urlsplit(first.split()[0]).port
        key = json.loads((root / ".owner").read_text())

        def request(path, body=None, expected=(200,), *, authenticated=True):
            headers = {"Content-Type": "application/json", "Origin": f"http://127.0.0.1:{port}"}
            if authenticated:
                headers["Authorization"] = "Bearer " + key
            with closing(HTTPConnection("127.0.0.1", port, timeout=10)) as conn:
                conn.request("GET" if body is None else "POST", "/api/stage-e" + path,
                             None if body is None else json.dumps(body), headers)
                response = conn.getresponse()
                result = json.load(response)
                self.assertIn(response.status, expected, (path, response.status, result.get("error")))
                return result
        return proc, request

    def member(self, request):
        seats = request("/constitution")["seats"]
        self.assertEqual(len(seats), 7)
        return "/members/" + seats[1]["founder"], seats[1], seats[2]

    def test_default_cannot_gain_authority_on_restart(self):
        proc, get = self.start("readonly", manage=False)
        path, seat, _ = self.member(get)
        self.assertIsNone(get(path)["office"])
        command = dict(action="appoint", version="invalid", requestId="first", seatId=seat["id"])
        get(path + "/office", command, DENIED)
        self.stop(proc)
        restarted = self.start("readonly", manage=True, may_refuse=True)
        if restarted:
            self.assertIsNone(restarted[1](path)["office"])
        self.assertIsNone(self.start("readonly", manage=False)[1](path)["office"])

    def test_missing_grant_cannot_be_recreated_on_restart(self):
        proc, _ = self.start("missing", manage=False)
        self.stop(proc)
        root = self.base / "missing"
        (root / "authority.json").rename(root / "original-authority.json")
        self.assertIsNone(self.start("missing", manage=True, may_refuse=True))
        self.assertFalse((root / "authority.json").exists())

    def test_governance_withdrawal_keeps_only_public_profile(self):
        _, api = self.start()
        path, seat, _ = self.member(api)
        initial = api(path)["office"]
        (self.base / "owner" / "GOVERNANCE_REVOKED").touch()
        self.assertIsNone(api(path)["office"])
        api(path + "/office", dict(action="appoint", version=initial["version"],
                                   requestId="withdrawn", seatId=seat["id"]), (403,))
        self.assertIsNone(self.member(api)[1]["incumbent"])

    def test_shared_organization_other_project_and_revocation(self):
        _, owner = self.start()
        path, seat, _ = self.member(owner)
        _, other = self.start("other", manage=False)
        self.assertEqual(self.member(other)[0], path)
        self.assertIsNone(other(path)["office"])
        initial = owner(path)["office"]
        command = dict(action="appoint", version=initial["version"], requestId="one", seatId=seat["id"])
        other(path + "/office", command, DENIED)
        self.assertEqual(owner(path)["office"], initial)
        (self.base / "owner" / "REVOKED").touch()
        owner(path, expected=(403,))
        owner(path + "/office", command, (403,))
        self.assertIsNone(other(path)["office"])
        self.assertIsNone(self.member(other)[1]["incumbent"])

    def test_only_authorized_founder_commands(self):
        _, api = self.start()
        path, seat, _ = self.member(api)
        initial = api(path)["office"]
        post = path + "/office"
        cmd = dict(action="appoint", version=initial["version"], requestId="valid", seatId=seat["id"])
        api(path, expected=(403,), authenticated=False)
        api(post, cmd, (403,), authenticated=False)
        for body in (dict(cmd, scope=["execute"]), dict(cmd, actor="owner"), dict(cmd, seatId="outside"),
                     dict(cmd, action="approve"), dict(cmd, requestId=""), dict(cmd, version="stale")):
            with self.subTest(fields=body):
                api(post, body, DENIED)
        members = api("/members")
        for row in (members["bots"][0], members["operators"][0]):
            api("/members/" + row["id"] + "/office", cmd, DENIED)
        self.assertEqual(api(path)["office"], initial)
        self.assertFalse(api("/workspaces")["workspaces"])

    def test_terms_persist_without_duplicate_or_stale_writes(self):
        proc, api = self.start()
        path, first, target = self.member(api)
        post = path + "/office"
        office = api(path)["office"]
        self.assertIsNone(office["current"])
        self.assertIsInstance(office["version"], str)
        self.assertTrue(office["version"])
        self.assertIsInstance(office["history"], list)
        for i, (action, seat) in enumerate((("appoint", first), ("pause", first), ("resume", first),
                                             ("move", target), ("release", None))):
            self.assertIn(action, office["actions"])
            cmd = dict(action=action, version=office["version"], requestId=f"command-{i}")
            if action in ("appoint", "move"):
                cmd["seatId"] = seat["id"]
                self.assertIn({"id": seat["id"], "name": seat["name"]}, office["choices"])
            api(post, cmd)
            updated = api(path)["office"]
            self.assertNotEqual(updated["version"], office["version"])
            self.assertEqual(updated["current"], None if seat is None else
                             {"id": seat["id"], "name": seat["name"]})
            self.assertGreater(len(updated["history"]), len(office["history"]))
            if action == "pause":
                self.stop(proc)
                proc, api = self.start()
                self.assertEqual(api(path)["office"], updated)
            api(post, cmd)
            api(post, dict(cmd, requestId=f"stale-{i}"), DENIED)
            self.assertEqual(api(path)["office"], updated)
            office = updated
        self.assertIsNone(self.member(api)[1]["incumbent"])
        self.assertIsNone(self.member(api)[2]["incumbent"])
