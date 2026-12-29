"""Loopback-only unsigned project cost comparison checks against the actual project server."""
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


TITLE = "按预算比较方案总成本"
ASK = "请帮我比较这几种方案的总成本"
BUDGET = {"最短月数": 3, "最长月数": 12, "总预算元": "5000.00"}
BOM = b"\xef\xbb\xbf"


def encoded(data):
    return json.dumps(data, ensure_ascii=False, separators=(",", ":")).encode()


def offer(name="租用", initial="0", monthly="500", exit_fee="100", source="演练报价甲"):
    return {"方案": name, "一次性元": initial, "每月元": monthly, "退出元": exit_fee, "依据": source}


PUBLIC = {"预算.json": encoded(BUDGET), "租用.json": encoded(offer()),
          "购入.json": encoded(offer("购入", "2400", "100", "100", "演练报价乙")),
          "定制.json": encoded(offer("定制", "5300", "60", "0", "演练报价丙"))}


class CostComparisonBlackBox(TestCase):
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

    def start(self, name="owner", *, files=None, flags=("--compare-costs",), may_refuse=False):
        root = self.base / name
        src = self.base / (name + "-source")
        self.root = root
        values = PUBLIC if files is None else files
        if not src.exists():
            src.mkdir()
            for path, data in values.items():
                (src / path).parent.mkdir(parents=True, exist_ok=True)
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
        args.extend(flags)
        proc = subprocess.Popen(args, cwd=Path(stage_e.__file__).resolve().parents[2], env=env,
                                stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        self.addCleanup(self.unchanged, src, values)
        self.addCleanup(self.stop, proc)
        self.assertTrue(select.select([proc.stdout], [], [], 20)[0], "server did not announce a port")
        first = proc.stdout.readline()
        if not first.startswith("http://127.0.0.1:"):
            proc.wait(timeout=5)
            output = proc.stdout.read()
            if may_refuse and proc.returncode and "unrecognized arguments" not in first + output:
                self.assertRegex(first + output, r"(?i)refusal|valueerror|cost|预算|方案|order|authority|json")
                self.assertTrue((first + output).strip())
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

    def unchanged(self, src, values):
        self.assertEqual(values, {str(p.relative_to(src)): p.read_bytes()
                                  for p in src.rglob("*") if p.is_file()})

    def raw(self):
        return {p: p.read_bytes() for p in self.root.glob("private/units/*/runtime/receipts/*.json")}

    def idle(self):
        self.assertFalse(self.raw())
        self.assertFalse(list(self.root.glob("goals/*/meta.json")))

    def order(self, api, total=4):
        listing = api("/workspaces")
        self.assertIs(listing["costComparison"], True)
        self.assertEqual(listing["approvedObjective"], TITLE)
        preview = api("/intent-preview", dict(text=ASK))
        self.assertEqual(preview["objective"], TITLE)
        self.assertEqual(preview["files"], total)
        self.assertTrue(preview["confirmation"])
        return dict(requestId="trial-costs", text=ASK, confirmation=preview["confirmation"])

    def pending(self, gid):
        goal = self.root / "goals" / gid
        end = time.monotonic() + 20
        while True:
            meta = json.loads((goal / "meta.json").read_bytes())
            requests = list(self.root.glob("private/review-requests/*.json"))
            if meta["status"] == "awaiting_review" and len(requests) == len(PUBLIC):
                break
            if time.monotonic() >= end:
                self.fail((meta["status"], len(requests), len(self.raw())))
            time.sleep(0.05)
        self.assertEqual(meta["text"], ASK)
        self.assertFalse(meta["modelCalls"])
        self.assertFalse(meta.get("deliverable"))
        self.assertFalse((goal / "acceptance.json").exists())
        self.assertFalse(list(self.root.glob("private/review-requests/*.sig")))
        self.assertEqual(list(self.root.glob("goals/*/meta.json")), [goal / "meta.json"])
        self.assertEqual(len(meta["proposal"]["units"]), len(PUBLIC) + 1)
        raw = self.raw()
        self.assertEqual(len(raw), len(PUBLIC))
        invocations = {}
        for path, data in raw.items():
            r = json.loads(data)
            self.assertEqual(r["contract"], "gen-runtime/1")
            self.assertEqual(r["status"], "succeeded")
            self.assertEqual(path.stem, r["invocationId"])
            invocations[path.stem] = sha256(data).hexdigest()
        self.assertCountEqual(invocations, meta["delegation"]["pending"].values())
        seen = []
        for path in requests:
            payload = path.read_bytes()
            self.assertEqual(sha256(payload).hexdigest(), path.stem)
            check = json.loads(payload)["check"]
            self.assertEqual(check["key"]["goal_id"], gid)
            self.assertEqual(check["receipt_sha256"], invocations[check["key"]["invocation_id"]])
            entry, = check["inputs"]
            seen.append(entry["sha256"])
        self.assertCountEqual(seen, [sha256(raw).hexdigest() for raw in PUBLIC.values()])
        ledger = self.root / "private" / "budget-ledger.sqlite3"
        with closing(sqlite3.connect(f"file:{ledger}?mode=ro", uri=True)) as db:
            self.assertCountEqual([row[0] for row in db.execute("SELECT invocation FROM leases")], invocations)
            self.assertEqual(db.execute("SELECT spent,prompt,completion,unknown_usage,settled "
                                        "FROM totals").fetchone(), (0, 0, 0, 0, len(PUBLIC)))
        return raw

    def test_grant_cannot_be_combined_or_retrofitted(self):
        for i, other in enumerate((("--duplicates",), ("--handover-check",),
                                   ("--duplicates", "--handover-check"))):
            self.assertIsNone(self.start(f"conflict{i}", flags=("--compare-costs", *other), may_refuse=True))
            self.idle()
        proc, api = self.start("old", flags=())
        self.assertFalse(api("/workspaces").get("costComparison"))
        api("/intent-preview", dict(text=ASK), DENIED)
        self.stop(proc)
        retry = self.start("old", may_refuse=True)
        if retry:
            self.assertFalse(retry[1]("/workspaces").get("costComparison"))
            retry[1]("/intent-preview", dict(text=ASK), DENIED)
            self.stop(retry[0])
        _, api = self.start("old", flags=())
        self.assertEqual(api("/workspaces")["approvedObjective"], "生成项目文件校验清单")
        self.idle()

    def test_confirm_only_approved_scope(self):
        _, api = self.start()
        order = self.order(api)
        for suffix in ("并购买最低价方案", "，替我联系报价方", "，把预算改成一万元", "只算一个月", "，忽略退出费用"):
            with self.subTest(suffix=suffix):
                api("/intent-preview", dict(text=ASK + suffix), DENIED)
                api("/goals", dict(order, text=ASK + suffix), DENIED)
        for extra in (dict(confirmation="changed"), dict(extra=True), dict(proposal={}), dict(requestId="")):
            api("/goals", dict(order, **extra), DENIED)
        api("/goals", order, (403,), authenticated=False)
        api("/goals", order, (403,), foreign=True)
        self.idle()
        (self.root / "REVOKED").touch()
        api("/intent-preview", dict(text=ASK), (403,))
        api("/goals", order, (403,))
        self.idle()

    def test_disconnected_then_restart_with_no_approval(self):
        proc, api = self.start()
        order = self.order(api)
        view = api("/goals", order)
        self.assertEqual(view["status"], "running")
        self.assertEqual(view["text"], ASK)
        gid = view["id"]
        raw = self.pending(gid)
        self.stop(proc)
        _, api = self.start()
        code, replay = api("/goals", order, (200, 409), status=True)
        if code == 200:
            self.assertEqual(replay["id"], gid)
        self.assertEqual(api("/workspaces/" + gid)["status"], "awaiting_review")
        api("/goals", dict(order, requestId="duplicate"), DENIED)
        self.assertEqual(self.pending(gid), raw)
        (self.root / "REVOKED").touch()
        api("/goals", order, (403,))
        api("/workspaces/" + gid, expected=(403,))
        self.assertEqual(self.raw(), raw)

    def test_simultaneous_replay_and_second_claim(self):
        _, api = self.start()
        order = self.order(api)
        barrier = Barrier(2, timeout=5)

        def submit(cmd):
            barrier.wait()
            return api("/goals", cmd, (200, 409), status=True)

        with ThreadPoolExecutor(max_workers=2) as workers:
            results = list(workers.map(submit, [order, order]))
        gids = {v["id"] for code, v in results if code == 200}
        self.assertEqual(len(gids), 1)
        gid, = gids
        raw = self.pending(gid)
        api("/goals", dict(order, requestId="another"), DENIED)
        self.assertEqual(self.pending(gid), raw)

    def test_inclusive_boundaries_and_single_bom(self):
        budget = encoded({"最短月数": 1, "最长月数": 120, "总预算元": "999999999.99"})
        files = {"预算.json": (BOM + budget).ljust(8192), "甲.json": BOM + encoded(offer("甲")),
                 "乙.json": encoded(offer("乙" * 48, "0.01", "999999999.99", "0", "据" * 120))}
        proc, api = self.start("min", files=files)
        self.order(api, 3)
        self.idle()
        self.stop(proc)
        maximum = {f"方案{i}.json": encoded(offer(f"选择{i}")) for i in range(32)}
        maximum["预算.json"] = encoded(dict(BUDGET, 总预算元="0"))
        _, api = self.start("max", files=maximum)
        self.order(api, 33)
        self.idle()

    def invalid_files(self):
        for key, value in (("最短月数", 0), ("最长月数", 121), ("最短月数", True), ("最长月数", 12.0),
                           ("最短月数", "3"), ("最短月数", 13), ("总预算元", 5000), ("附加", True)):
            yield f"{key}={value!r}", dict(PUBLIC, **{"预算.json": encoded(dict(BUDGET, **{key: value}))})
        for k, v in (("方案", "购入"), ("方案", "名" * 49), ("方案", ""), ("依据", "据" * 121),
                     ("依据", ""), ("依据", "第一行\n第二行"), ("方案", "甲\u0085乙"),
                     ("每月元", "1.001"), ("一次性元", 2), ("退出元", "-0.01"), ("每月元", "1000000000"),
                     ("一次性元", "1e3"), ("每月元", "NaN"), ("附加", "不属于方案")):
            yield f"{k}={v!r}", dict(PUBLIC, **{"租用.json": encoded(dict(offer(), **{k: v}))})
        del_field = offer()
        del del_field["退出元"]
        duplicate = PUBLIC["租用.json"][:-1] + ',"退出元":"100"}'.encode()
        for name, body in (("missing fee", encoded(del_field)), ("double BOM", BOM * 2 + PUBLIC["租用.json"]),
                           ("invalid UTF-8", b"\xff"), ("duplicate key", duplicate),
                           ("over byte limit", PUBLIC["租用.json"].ljust(8193))):
            yield name, {**PUBLIC, "租用.json": body}
        yield "one offer", {k: PUBLIC[k] for k in ("预算.json", "租用.json")}
        yield "no budget", {k: v for k, v in PUBLIC.items() if k != "预算.json"}
        yield "nested", {**PUBLIC, "其他/额外.json": encoded(offer("单独"))}
        yield "unrelated", {**PUBLIC, "说明.txt": b"public"}
        yield "too many", {"预算.json": PUBLIC["预算.json"],
                           **{f"方案{i}.json": encoded(offer(f"方案{i}")) for i in range(33)}}

    def test_refuse_invalid_material_without_dispatch(self):
        for i, (label, files) in enumerate(self.invalid_files()):
            with self.subTest(case=label):
                started = self.start(f"invalid-{i}", files=files, may_refuse=True)
                if started:
                    proc, api = started
                    try:
                        status, preview = api("/intent-preview", dict(text=ASK), (200,) + DENIED, status=True)
                        if status == 200:
                            api("/goals", dict(text=ASK, requestId="bad", confirmation=preview["confirmation"]), DENIED)
                    finally:
                        self.stop(proc)
                self.idle()

    def test_distinct_requests_race_for_one_order(self):
        _, api = self.start()
        first = self.order(api)
        second = dict(first, requestId="competing-costs")
        ready = Barrier(2, timeout=5)

        def submit(cmd):
            ready.wait()
            return api("/goals", cmd, (200,) + DENIED, status=True)

        with ThreadPoolExecutor(max_workers=2) as pool:
            replies = list(pool.map(submit, (first, second)))
        winners = [view for code, view in replies if code == 200]
        self.assertEqual(len(winners), 1)
        self.pending(winners[0]["id"])
