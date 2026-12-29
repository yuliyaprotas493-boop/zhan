"""Loopback-only deliberation checks against the actual project server."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from http.client import HTTPConnection
import json
import os
from pathlib import Path
import select
import sqlite3
import subprocess
import sys
from tempfile import TemporaryDirectory
from threading import Barrier
from unittest import TestCase
from urllib.parse import urlsplit

import stage_e


DENIED = (400, 403, 409)


LIST = "/deliberations"
TEXT = "  先讨论家庭机器人方向，暂不执行。\n比较频率和风险。  "
CREATE = dict(requestId="opening", text=TEXT)
A, B = "整理物品", "安全巡检"


class DeliberationBlackBox(TestCase):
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

    def start(self, name="owner", *, grant=True, may_refuse=False):
        root = self.base / name
        src = self.base / (name + "-source")
        if not src.exists():
            src.mkdir()
            (src / "input.txt").write_text("public example")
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
        if grant:
            args.append("--deliberations")
        proc = subprocess.Popen(args, cwd=Path(stage_e.__file__).resolve().parents[2], env=env,
                                stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        self.addCleanup(self.no_dispatch, root)
        self.addCleanup(self.stop, proc)
        self.assertTrue(select.select([proc.stdout], [], [], 20)[0], "server did not announce a port")
        first = proc.stdout.readline()
        if not first.startswith("http://127.0.0.1:"):
            proc.wait(timeout=5)
            output = proc.stdout.read()
            if may_refuse and proc.returncode and "unrecognized arguments" not in first + output:
                self.assertRegex(first + output, r"(?i)authority|deliberation|conflict|refusal")
                return None
            self.fail(first + output)
        port = urlsplit(first.split()[0]).port
        key = json.loads((root / ".owner").read_text())

        def request(path, body=None, expected=(200,), *, authenticated=True, foreign=False, status=False):
            headers = {"Content-Type": "application/json", "Origin": f"http://127.0.0.1:{port}"}
            if foreign:
                headers["Origin"] = "http://127.0.0.1:1"
            if authenticated:
                headers["Authorization"] = "Bearer " + key
            with closing(HTTPConnection("127.0.0.1", port, timeout=10)) as conn:
                conn.request("GET" if body is None else "POST", "/api/stage-e" + path,
                             None if body is None else json.dumps(body), headers)
                response = conn.getresponse()
                result = json.load(response)
                self.assertIn(response.status, expected, (path, response.status, result.get("error")))
                if response.status == 200 and path.startswith(LIST):
                    self.assertIs(result["actionAllowed"], False)
                return response.status if status else result
        return proc, request

    def no_dispatch(self, root):
        source = self.base / (root.name + "-source")
        self.assertEqual(list(source.iterdir()), [source / "input.txt"])
        self.assertEqual((source / "input.txt").read_bytes(), b"public example")
        spans = self.base / "spans.db"
        if spans.exists():
            with closing(sqlite3.connect(f"file:{spans}?mode=ro", uri=True)) as db:
                tables = {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
                for table in {"stage_e_goals", "spans"} & tables:
                    self.assertEqual(db.execute(f"SELECT count(*) FROM {table}").fetchone(), (0,))
        for registry in (self.base / "org").glob("members/*/registry.sqlite3"):
            with closing(sqlite3.connect(f"file:{registry}?mode=ro", uri=True)) as db:
                self.assertEqual(db.execute("SELECT count(*) FROM assignments").fetchone(), (0,))
                self.assertEqual(db.execute("SELECT count(*) FROM leases").fetchone(), (0,))
        self.assertFalse(list((root / "goals").glob("*/meta.json")))
        self.assertFalse(list((root / "private").glob("units/*/runtime/receipts/*.json")))
        ledger = root / "private" / "budget-ledger.sqlite3"
        if ledger.exists():
            with closing(sqlite3.connect(f"file:{ledger}?mode=ro", uri=True)) as db:
                self.assertEqual(db.execute("SELECT count(*) FROM leases").fetchone(), (0,))
                self.assertEqual(db.execute("SELECT spent,prompt,completion,unknown_usage,settled "
                                            "FROM totals").fetchone(), (0, 0, 0, 0, 0))

    def fresh(self):
        proc, api = self.start()
        self.assertIs(api("/workspaces")["deliberations"], True)
        self.assertEqual(api(LIST)["items"], [])
        row = api(LIST, CREATE)
        self.assertEqual(row["original"], TEXT)
        self.assertEqual(row["text"], TEXT)
        self.assertEqual(row["status"], "open")
        self.assertEqual(row["revision"], 1)
        self.assertIs(row["needsReview"], False)
        self.assertIsNone(row["selected"])
        for key in ("options", "evidence", "outcomes"):
            self.assertEqual(row[key], [])
        self.assertIsInstance(row["history"], list)
        self.assertIsInstance(row["advice"], (dict, type(None)))
        path = LIST + "/" + row["id"]
        self.assertEqual(api(path), row)
        return proc, api, path

    def change(self, api, path, kind, **attrs):
        old = api(path)
        rev = old["revision"]
        cmd = dict(expectedRevision=rev, kind=kind, requestId=f"edit-{rev}", **attrs)
        row = api(path + "/events", cmd)
        self.assertEqual(row["revision"], rev + 1)
        self.assertEqual(row["original"], old["original"])
        self.assertGreater(len(row["history"]), len(old["history"]))
        self.assertEqual(api(path), row)
        return row

    def options(self, api, path):
        for option in (A, B):
            self.change(api, path, "option", option=option)
        self.assertCountEqual(api(path)["options"], [A, B])

    def test_owner_grant_is_explicit_project_local_and_not_retroactive(self):
        _, api, path = self.fresh()
        proc, old = self.start("old", grant=False)
        self.assertFalse(old("/workspaces").get("deliberations"))
        old(LIST, expected=(403,))
        old(LIST, CREATE, (403,))
        old(path, expected=(403, 404))
        self.stop(proc)
        again = self.start("old", may_refuse=True)
        if again:
            again[1](LIST, expected=(403,))
            self.assertFalse(again[1]("/workspaces").get("deliberations"))
        _, other = self.start("other")
        self.assertEqual(other(LIST)["items"], [])
        other(path, expected=(400, 403, 404))
        other(path + "/events", dict(requestId="alien", expectedRevision=1,
                                     kind="pause"), (400, 403, 404))
        other(LIST, dict(CREATE, text="另一项目"))
        self.assertEqual(api(path)["revision"], 1)
        self.assertEqual(api(path)["original"], TEXT)

    def test_authentication_and_revocation(self):
        proc, api, path = self.fresh()
        cmd = dict(requestId="waiting", expectedRevision=1, kind="pause")
        for url, data in ((LIST, None), (path, None), (LIST, CREATE), (path + "/events", cmd)):
            api(url, data, (403,), authenticated=False)
            if data:
                api(url, data, (403,), foreign=True)
        self.assertEqual(api(path)["revision"], 1)
        (self.base / "owner" / "DELIBERATIONS_REVOKED").touch()
        for url, data in ((LIST, None), (path, None), (LIST, CREATE), (path + "/events", cmd)):
            api(url, data, (403,))
        self.assertFalse(api("/workspaces").get("deliberations"))
        self.assertEqual(api("/workspaces")["workspaces"], [])
        api("/intent-preview", {"text": "请帮我生成项目文件校验清单"})
        self.stop(proc)
        _, reopened = self.start()
        reopened(path, expected=(403,))
        self.assertFalse(reopened("/workspaces").get("deliberations"))

    def test_global_revocation(self):
        _, api, path = self.fresh()
        (self.base / "owner" / "REVOKED").touch()
        api(path, expected=(403,))
        api(LIST, expected=(403,))
        api(path + "/events", dict(requestId="paused", expectedRevision=1, kind="pause"), (403,))

    def test_rejects_unrecognized_fields_and_invalid_changes(self):
        _, api, path = self.fresh()
        for body in (dict(CREATE, requestId="extra", actionAllowed=True), dict(text=TEXT),
                     dict(requestId="blank", text="  "), dict(CREATE, requestId="")):
            api(LIST, body, DENIED)
        for i, attrs in enumerate((dict(kind="pause", text="附加"), dict(kind="withdraw", reason="附加"),
                                   dict(kind="revise", text=" "), dict(kind="option", option=""),
                                   dict(kind="choose", option=A), dict(kind="choose", option=A, execute=True),
                                   dict(kind="evidence", option=A, position="unknown", source="记录", text="甲"),
                                   dict(kind="dispatch"), dict(kind="pause", expectedRevision=True))):
            with self.subTest(attrs=attrs):
                body = dict(requestId=f"bad-{i}", expectedRevision=1)
                body.update(attrs)
                api(path + "/events", body, DENIED)
        self.assertEqual(api(path)["revision"], 1)
        self.assertEqual(len(api(LIST)["items"]), 1)

    def test_reconsideration_evidence_outcomes_and_revised_intent(self):
        _, api, path = self.fresh()
        self.options(api, path)
        evidence = dict(option=A, position="support", text="整理每天发生", source="演练访谈表一")
        row = self.change(api, path, "evidence", **evidence)
        first, = row["evidence"]
        for k, v in evidence.items():
            self.assertEqual(first[k], v)
        chosen = self.change(api, path, "choose", option=A, reason="家庭使用频率高")
        self.assertEqual(chosen["selected"], A)
        self.assertFalse(chosen["needsReview"])
        changed = self.change(api, path, "evidence", option=A, position="challenge",
                              text="物品误判风险", source="演练访谈表二")
        self.assertTrue(changed["selected"] is None or changed["needsReview"])
        self.change(api, path, "choose", option=A)
        retracted = self.change(api, path, "retract", evidenceId=first["id"])
        self.assertNotIn(first["id"], [e["id"] for e in retracted["evidence"]])
        self.assertTrue(retracted["selected"] is None or retracted["needsReview"])
        for i, impact in enumerate(("confirmed", "unclear", "refuted"), start=1):
            before = api(path)
            if before["selected"] != A or before["needsReview"]:
                self.change(api, path, "choose", option=A)
            feedback = self.change(api, path, "outcome", text=f"第{i}次访谈", impact=impact)
            self.assertEqual(len(feedback["outcomes"]), i)
            self.assertIn(impact, json.dumps(feedback["outcomes"]))
        self.assertTrue(feedback["selected"] is None or feedback["needsReview"])
        self.change(api, path, "choose", option=B, reason="重新衡量风险")
        revision = "改为先比较安全风险。"
        row = self.change(api, path, "revise", text=revision)
        self.assertEqual(row["text"], revision)
        self.assertTrue(row["selected"] is None or row["needsReview"])
        item, = api(LIST)["items"]
        for field in ("id", "text", "revision", "status"):
            self.assertEqual(item[field], row[field])
        self.assertFalse(api("/workspaces")["workspaces"])

    def test_clear_and_remove_option(self):
        _, api, path = self.fresh()
        self.options(api, path)
        self.change(api, path, "choose", option=B)
        self.assertIsNone(self.change(api, path, "clear")["selected"])
        self.change(api, path, "choose", option=A)
        row = self.change(api, path, "removeOption", option=A)
        self.assertEqual(row["options"], [B])
        self.assertTrue(row["selected"] is None or row["needsReview"])

    def test_pause_restart_resume_and_terminal_withdraw(self):
        proc, api, path = self.fresh()
        paused = self.change(api, path, "pause")
        self.assertEqual(paused["status"], "paused")
        self.stop(proc)
        _, api = self.start()
        self.assertEqual(api(path), paused)
        post = path + "/events"
        api(post, dict(kind="option", option=A, expectedRevision=2, requestId="blocked"), DENIED)
        self.assertEqual(self.change(api, path, "resume")["status"], "open")
        self.change(api, path, "pause")
        final = self.change(api, path, "withdraw")
        self.assertEqual(final["status"], "withdrawn")
        for kind in ("resume", "pause"):
            api(post, dict(kind=kind, expectedRevision=final["revision"], requestId=kind), DENIED)
        self.assertEqual(api(path), final)

    def test_replay_and_version_conflict_across_restart(self):
        proc, api, path = self.fresh()
        post = path + "/events"
        cmd = dict(requestId="change", expectedRevision=1, kind="option", option=A)
        row = api(post, cmd)
        api(post, cmd)
        self.assertEqual(api(path), row)
        self.stop(proc)
        _, api = self.start()
        self.assertEqual(api(LIST, CREATE)["id"], row["id"])
        api(LIST, dict(CREATE, text="改口"), DENIED)
        self.assertEqual(len(api(LIST)["items"]), 1)
        api(post, cmd)
        api(post, dict(cmd, option=B, expectedRevision=2), DENIED)
        api(post, dict(cmd, requestId="late", option=B), (409,))
        self.assertEqual(api(path), row)

    def test_racing_writers_and_simultaneous_replays(self):
        _, api, path = self.fresh()
        post = path + "/events"

        def race(first, second):
            ready = Barrier(2, timeout=5)

            def write(command):
                ready.wait()
                return api(post, command, (200, 409), status=True)

            with ThreadPoolExecutor(max_workers=2) as pool:
                return sorted(pool.map(write, (first, second)))

        cmd = dict(kind="option", expectedRevision=1, requestId="new", option=A)
        self.assertEqual(race(cmd, cmd), [200, 200])
        self.assertEqual(api(path)["revision"], 2)
        one = dict(cmd, expectedRevision=2, requestId="one", option=B)
        two = dict(one, requestId="two", option="家务提醒")
        self.assertEqual(race(one, two), [200, 409])
        row = api(path)
        self.assertEqual(row["revision"], 3)
        self.assertEqual(len(row["options"]), 2)
        self.assertIn(A, row["options"])

    def test_action_like_text_stays_in_discussion(self):
        _, api = self.start()
        words = "请帮我生成项目文件校验清单"
        row = api(LIST, dict(text=words, requestId="discussion-only"))
        path = LIST + "/" + row["id"]
        self.assertEqual(row["original"], words)
        self.change(api, path, "option", option=words)
        self.change(api, path, "option", option="以后再议")
        choice = self.change(api, path, "choose", option=words)
        self.assertEqual(choice["selected"], words)
        self.assertEqual(api("/workspaces")["workspaces"], [])
