"""Offline release acceptance with a separate, human-supervised review process.

Supply a trusted ZIP, its SHA-256 and a fresh directory with reviewer.json.
Never supplies signatures, a signing key or a user acceptance request.
"""
import argparse
from contextlib import closing, contextmanager
from hashlib import sha256
from http.client import HTTPConnection
import json
import os
from pathlib import Path
import select
import subprocess
import sys
from time import monotonic, sleep
from urllib.parse import urlsplit
from zipfile import ZipFile

REPORT = "3882281eb0912455dfa9bf44ea717d7f8fd0c859069c31bb20e12368526b8e5f"
INTENT = "请帮我比较这几种方案的总成本"


def read(path):
    return json.loads(path.read_bytes())


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


@contextmanager
def server(kit, data):
    args = [sys.executable, "-I", "-B", "start.py", "--port", "0", "--compare-costs",
            "--reviewer", str(data.parent / "reviewer.json"), "--data", str(data)]
    proc = subprocess.Popen(args, cwd=kit, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                            env=dict(HOME=str(data.parent), PATH="/usr/bin:/bin", LANG="C.UTF-8"))
    try:
        assert select.select([proc.stdout], [], [], 20)[0]
        line = proc.stdout.readline().decode()
        assert line.startswith("http://127.0.0.1:"), "kit failed to start"
        port = urlsplit(line.split()[0]).port
        key = read(data / "work/.owner")

        def api(path, body=None):
            headers = {"Origin": f"http://127.0.0.1:{port}", "Authorization": "Bearer " + key,
                       "Content-Type": "application/json"}
            with closing(HTTPConnection("127.0.0.1", port, timeout=30)) as conn:
                conn.request("GET" if body is None else "POST", "/api/stage-e" + path,
                             None if body is None else json.dumps(body), headers)
                resp = conn.getresponse()
                return resp.status, json.load(resp)
        yield api
    finally:
        if proc.poll() is None:
            proc.send_signal(2)
        proc.wait(timeout=15)
        proc.stdout.close()
        proc.stderr.close()


def snapshots(data):
    return {str(path.relative_to(data)): digest(path)
            for pattern in ("samples/*", "work/private/units/*/runtime/receipts/*.json",
                            "work/private/review-requests/*.json", "work/private/review-requests/*.sig")
            for path in data.glob(pattern)}


def verified(api, path):
    code, result = api(path + "/verify", {})
    assert code == 200 and result["verdict"] == "PASS", (code, result.get("verdict"))
    assert result["task_passed"] and result["integrity_passed"]
    code, view = api(path)
    assert code == 200 and view["projectDelivery"]["verified"] and not view["projectDelivery"]["accepted"]
    assert view["deliverable"]["present"] and sha256(view["deliverable"]["text"].encode()).hexdigest() == REPORT


def blocked(api, path, label):
    passed = True
    evidence = []
    for route, body in ((path, None), (path + "/verify", None), (path + "/verify", {}), (path, None)):
        status, response = api(route, body)
        delivery = response.get("deliverable", {})
        state = response.get("projectDelivery", {})
        exposed = bool(state.get("verified") or state.get("accepted") or delivery.get("present")
                       or delivery.get("text") or delivery.get("costs") or response.get("verdict") == "PASS"
                       or response.get("integrity_passed"))
        evidence.append([status, response.get("verdict"), exposed])
        passed &= not exposed and status in (200, 403, 409, 503)
    print(label, evidence, flush=True)
    return passed


def wait_for_review(api, goal):
    pending_seen = False
    deadline = monotonic() + 1800
    while monotonic() < deadline:
        meta = read(goal / "meta.json")
        if not pending_seen and meta["status"] == "awaiting_review":
            status, view = api("/workspaces/" + goal.name)
            assert status == 200 and not view["deliverable"]["present"]
            assert not view["projectDelivery"]["verified"]
            print("Waiting for independent review", goal.name, flush=True)
            pending_seen = True
        report = goal / "verification-report.json"
        if meta["status"] == "completed" and report.is_file():
            verdict = read(report)
            if verdict.get("verdict") == "PENDING" or "automaticDeliveryCheck" not in verdict:
                sleep(0.2)
                continue
            print("Automatic check", verdict["verdict"], verdict.get("failing"), flush=True)
            assert pending_seen and verdict["automaticDeliveryCheck"] and verdict["verdict"] == "PASS"
            assert verdict["task_passed"] and verdict["integrity_passed"]
            return
        sleep(0.25)
    raise TimeoutError("Review not completed")


def tree(kit):
    return {str(p.relative_to(kit)): digest(p) for p in kit.rglob("*") if p.is_file()}


def run(archive, expected, case):
    assert digest(archive) == expected
    assert list(case.iterdir()) == [case / "reviewer.json"] and case.stat().st_mode & 0o077 == 0
    with ZipFile(archive) as z:
        z.extractall(case)
    kit, data = case / "zhan-local", case / "demo"
    assert not any((root / ".git").exists() for root in (kit, *kit.parents))
    manifest = read(kit / "manifest.json")
    print("ZIP", expected, "revision", manifest["revision"], flush=True)

    initial = tree(kit)
    assert {k: v for k, v in initial.items() if k != "manifest.json"} == manifest["sha256"]
    with server(kit, data) as api:
        code, preview = api("/intent-preview", dict(text=INTENT))
        assert code == 200 and preview["files"] == 4
        cmd = dict(text=INTENT, requestId="cost-boundary", confirmation=preview["confirmation"])
        code, view = api("/goals", cmd)
        assert code == 200 and view["status"] == "running"
        goal = data / "work/goals" / view["id"]
        wait_for_review(api, goal)
    exercise(kit, data, goal, initial)


def exercise(kit, data, goal, initial, *, fresh=True):
    failures = []
    manifest = read(kit / "manifest.json")
    path = "/workspaces/" + goal.name
    if fresh:
        auto = read(goal / "verification-report.json")
        assert auto["verdict"] == "PASS" and auto["automaticDeliveryCheck"]
        print("Sealed automatic verification", auto["verdict"], flush=True)
    sealed = snapshots(data)
    assert len(sealed) == 4 + 5 + 9 + 9
    page = kit / "dist-stage-e-genui/stage-e-genui.html"
    binary = kit / manifest["binaries"][0]
    extra = page.with_name("extra.txt")
    for label, target in (("changed HTML", page), ("missing HTML", page), ("new static", extra),
                          ("changed binary", binary), ("changed manifest", kit / "manifest.json")):
        with server(kit, data) as api:
            verified(api, path)
            before = target.read_bytes() if target.exists() else None
            try:
                if label == "missing HTML":
                    target.unlink()
                else:
                    target.write_bytes((before or b"") + b" ")
                if not blocked(api, path, label):
                    failures.append(label)
                assert not (goal / "acceptance.json").exists()
            finally:
                if before is None:
                    target.unlink()
                else:
                    target.write_bytes(before)
            assert tree(kit) == initial
            if not blocked(api, path, "repaired in original process"):
                failures.append("premature recovery: " + label)
        with server(kit, data) as api:
            verified(api, path)
            print("restored and restarted", label, "PASS", flush=True)
            assert snapshots(data) == sealed
    with server(kit, data) as api:
        verified(api, path)
        assert tree(kit) == initial and snapshots(data) == sealed and not (goal / "acceptance.json").exists()
    print("Restored; no redispatch or acceptance. Unexpected exposure:", failures)
    assert not failures


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("Run without -O")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path)
    parser.add_argument("sha256")
    parser.add_argument("case", type=Path)
    opts = parser.parse_args()
    os.umask(0o077)
    run(opts.archive.resolve(), opts.sha256, opts.case.resolve())
