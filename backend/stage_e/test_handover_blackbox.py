"""Loopback-only unsigned handover checks against the actual project server."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from hashlib import sha256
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
import time
from unittest import TestCase
from urllib.parse import urlsplit

import stage_e


DENIED = (400, 403, 409)


TITLE = "交接前查重并生成校验清单"
ASK = "请帮我检查这些文件，准备交接"
DIGEST = "请帮我生成项目文件校验清单"
DUP = "请帮我找出项目中哪些文件内容相同"
PUBLIC = {"说明.txt": b"public", "样本/a.txt": b"same", "样本/b.txt": b"same"}


class HandoverBlackBox(TestCase):
    def setUp(self):
        self.base = Path(self.enterContext(TemporaryDirectory()))
        self.reviewer = self.base / "reviewer.json"
        # No approvals are submitted. There is no corresponding private key.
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

    def start(self, name="owner", *, grant=True, duplicates=True, objective=None, may_refuse=False):
        root = self.base / name
        src = self.base / (name + "-source")
        self.root = root
        if not src.exists():
            (src / "样本").mkdir(parents=True)
            for path, data in PUBLIC.items():
                (src / path).write_bytes(data)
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
        if duplicates:
            args.append("--duplicates")
        if grant:
            args.append("--handover-check")
        if objective:
            args.extend(["--objective", objective])
        proc = subprocess.Popen(args, cwd=Path(stage_e.__file__).resolve().parents[2], env=env,
                                stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        self.addCleanup(self.unchanged, src)
        self.addCleanup(self.stop, proc)
        self.assertTrue(select.select([proc.stdout], [], [], 20)[0], "server did not announce a port")
        first = proc.stdout.readline()
        if not first.startswith("http://127.0.0.1:"):
            proc.wait(timeout=5)
            output = proc.stdout.read()
            if may_refuse and proc.returncode and "unrecognized arguments" not in first + output:
                self.assertRegex(first + output, r"(?i)authority|handover|conflict|refusal|objective|duplicates|order")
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
                return (response.status, result) if status else result
        return proc, request

    def unchanged(self, src):
        self.assertEqual(PUBLIC, {str(p.relative_to(src)): p.read_bytes()
                                  for p in src.rglob("*") if p.is_file()})

    def order(self, api, text=ASK, key="handover"):
        preview = api("/intent-preview", dict(text=text))
        if text in (ASK, TITLE):
            self.assertEqual(preview["objective"], TITLE)
            self.assertIs(preview["autoStart"], True)
        self.assertEqual(preview["files"], len(PUBLIC))
        self.assertIsInstance(preview["confirmation"], str)
        self.assertTrue(preview["confirmation"])
        return dict(text=text, requestId=key, confirmation=preview["confirmation"])

    def receipts(self):
        return {p: p.read_bytes() for p in self.root.glob("private/units/*/runtime/receipts/*.json")}

    def idle(self):
        self.assertFalse(list(self.root.glob("goals/*/meta.json")))
        self.assertFalse(self.receipts())

    def pending(self, gid, text):
        # Only filesystem observations until the service itself reaches review.
        goal = self.root / "goals" / gid
        deadline = time.monotonic() + 15
        while True:
            meta = json.loads((goal / "meta.json").read_bytes())
            requests = list(self.root.glob("private/review-requests/*.json"))
            if meta["status"] == "awaiting_review" and len(requests) == len(PUBLIC):
                break
            if time.monotonic() > deadline:
                self.fail((meta["status"], len(requests), len(self.receipts())))
            time.sleep(0.05)
        self.assertEqual(list(self.root.glob("goals/*/meta.json")), [goal / "meta.json"])
        self.assertEqual(meta["text"], text)
        self.assertFalse(meta["modelCalls"])
        self.assertFalse((goal / "acceptance.json").exists())
        self.assertFalse(list(self.root.glob("private/review-requests/*.sig")))
        for report in ("HANDOVER.json", "SHA256SUMS", "DUPLICATES.json"):
            self.assertFalse((goal / "files" / "work" / gid / report).exists())
        units = {u["id"]: u["capability"] for u in meta["proposal"]["units"]}
        self.assertEqual(units.pop("index"), "fn.fs.write")
        self.assertEqual(len(units), len(PUBLIC))
        self.assertEqual(set(units.values()), {"fn.sha256"})
        raw = self.receipts()
        self.assertEqual(len(raw), len(PUBLIC))
        unique = {}
        for path, data in raw.items():
            receipt = json.loads(data)
            self.assertEqual(receipt["status"], "succeeded")
            self.assertEqual(receipt["capabilityId"], "fn.sha256")
            self.assertEqual(receipt["contract"], "gen-runtime/1")
            self.assertEqual(path.stem, receipt["invocationId"])
            unique[path.stem] = (sha256(data).hexdigest(), receipt["output"])
        self.assertEqual(set(unique), set(meta["delegation"]["pending"].values()))
        self.assertEqual(len(unique), len(PUBLIC))
        self.assertEqual(set(meta["delegation"]["pending"]), set(units))
        paths = []
        for request in requests:
            data = request.read_bytes()
            self.assertEqual(sha256(data).hexdigest(), request.stem)
            check = json.loads(data)["check"]
            iid = check["key"]["invocation_id"]
            self.assertEqual(check["key"]["goal_id"], gid)
            item, = check["inputs"]
            record = (self.root / "records" / item["ref"]).read_bytes()
            self.assertEqual(sha256(record).hexdigest(), item["ref"])
            source = json.loads(json.loads(record)[1]["text"])
            paths.append(source["path"])
            digest = sha256(PUBLIC[source["path"]]).hexdigest()
            self.assertEqual((check["receipt_sha256"], digest), unique[iid])
            self.assertEqual(source["sha256"], digest)
            self.assertEqual(item["sha256"], digest)
        self.assertCountEqual(paths, PUBLIC)
        self.assertCountEqual([json.loads(p.read_bytes())['check']['key']['invocation_id']
                               for p in requests], unique)
        ledger = self.root / "private" / "budget-ledger.sqlite3"
        with closing(sqlite3.connect(f"file:{ledger}?mode=ro", uri=True)) as db:
            self.assertCountEqual([r[0] for r in db.execute("SELECT invocation FROM leases")], unique)
            self.assertEqual(db.execute("SELECT spent,prompt,completion,unknown_usage,settled "
                                        "FROM totals").fetchone(), (0, 0, 0, 0, len(PUBLIC)))
        return raw

    def test_new_workspace_and_both_default_grants_required(self):
        self.assertIsNone(self.start("solo", duplicates=False, may_refuse=True))
        self.assertIsNone(self.start("custom", objective="自定义主计划", may_refuse=True))
        proc, api = self.start(grant=False)
        self.assertFalse(api("/workspaces").get("handoverObjective"))
        api("/intent-preview", dict(text=ASK), DENIED)
        self.stop(proc)
        old = self.start(may_refuse=True)
        if old:
            self.assertFalse(old[1]("/workspaces").get("handoverObjective"))
            old[1]("/intent-preview", dict(text=TITLE), DENIED)
        self.idle()

    def test_preview_is_read_only_and_exact(self):
        _, api = self.start()
        self.assertEqual(api("/workspaces")["handoverObjective"], TITLE)
        order = self.order(api)
        title = self.order(api, TITLE, "title")
        self.assertNotEqual(title["confirmation"], order["confirmation"])
        api("/goals", order, (403,), authenticated=False)
        api("/goals", order, (403,), foreign=True)
        for text in (ASK + "并删除副本", TITLE + "后外发", ASK + "并采购设备", ASK + "，按其他条件筛选"):
            with self.subTest(text=text):
                api("/intent-preview", dict(text=text), DENIED)
                api("/goals", dict(order, text=text), DENIED)
        for body in (dict(order, text=TITLE), dict(order, confirmation="invalid"), dict(order, extra=True)):
            api("/goals", body, DENIED)
        self.idle()
        (self.root / "REVOKED").touch()
        api("/goals", order, (403,))
        api("/intent-preview", dict(text=ASK), (403,))
        self.idle()

    def test_disconnected_unsigned_replay_restart_and_revocation(self):
        proc, api = self.start()
        order = self.order(api)
        view = api("/goals", order)
        self.assertEqual(view["status"], "running")
        self.assertEqual(view["text"], ASK)
        gid = view["id"]
        raw = self.pending(gid, ASK)
        self.stop(proc)
        _, api = self.start()
        code, replay = api("/goals", order, (200, 409), status=True)
        if code == 200:
            self.assertEqual(replay["id"], gid)
        path = "/workspaces/" + gid
        self.assertEqual(api(path)["status"], "awaiting_review")
        api("/goals", dict(order, requestId="second"), DENIED)
        self.assertEqual(self.pending(gid, ASK), raw)
        (self.root / "REVOKED").touch()
        api(path, expected=(403,))
        api("/goals", order, (403,))
        self.assertEqual(self.receipts(), raw)

    def test_handover_first_excludes_both_single_plans(self):
        _, api = self.start()
        checks = [self.order(api, DIGEST, "hash"), self.order(api, DUP, "duplicate")]
        gid = api("/goals", self.order(api, TITLE))["id"]
        raw = self.pending(gid, TITLE)
        for single in checks:
            api("/goals", single, DENIED)
        self.assertEqual(self.pending(gid, TITLE), raw)

    def test_either_single_plan_precludes_handover(self):
        for name, text in (("inventory", DIGEST), ("duplicates", DUP)):
            with self.subTest(first=name):
                proc, api = self.start(name)
                order = self.order(api)
                gid = api("/goals", self.order(api, text, name))["id"]
                raw = self.pending(gid, text)
                api("/goals", order, DENIED)
                self.assertEqual(self.pending(gid, text), raw)
                self.stop(proc)

    def race(self, api, orders):
        barrier = Barrier(2, timeout=5)

        def send(command):
            barrier.wait()
            return api("/goals", command, (200,) + DENIED, status=True)

        with ThreadPoolExecutor(max_workers=2) as pool:
            return list(pool.map(send, orders))

    def test_concurrent_orders_do_not_duplicate_dispatch(self):
        _, api = self.start()
        orders = [self.order(api), self.order(api, DUP, "duplicate")]
        results = self.race(api, orders)
        self.assertEqual(sum(code == 200 for code, _ in results), 1)
        win = next(i for i, result in enumerate(results) if result[0] == 200)
        gid = results[win][1]["id"]
        raw = self.pending(gid, orders[win]["text"])
        api("/goals", orders[1 - win], DENIED)
        self.assertEqual(self.pending(gid, orders[win]["text"]), raw)

    def test_simultaneous_replay_and_rephrased_request(self):
        _, api = self.start()
        order = self.order(api)
        changed = self.order(api, TITLE, key=order["requestId"])
        results = self.race(api, [order, order])
        self.assertTrue(all(code in (200, 409) for code, _ in results))
        self.assertTrue(any(code == 200 for code, _ in results))
        gid, = {view["id"] for code, view in results if code == 200}
        raw = self.pending(gid, ASK)
        api("/goals", changed, DENIED)
        self.assertEqual(api("/workspaces/" + gid)["text"], ASK)
        self.assertEqual(self.pending(gid, ASK), raw)
