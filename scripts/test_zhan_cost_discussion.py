"""Independent local protocol rehearsal, using an existing reviewed trial and an unsigned control."""
import argparse
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from pathlib import Path
from threading import Barrier
from tempfile import TemporaryDirectory
from time import monotonic, sleep
from zipfile import ZipFile
import os
import shutil

from test_zhan_boundary_kit import INTENT, REPORT, digest, read, server, snapshots, verified as verify_once


LIST = "/deliberations"
FROM = LIST + "/from-costs"
REJECT = (400, 403, 404, 409)
OBSERVATION = "演练观察，退出费用会影响短期选择。"


def verified(api, path):
    until = monotonic() + 10
    while True:
        try:
            return verify_once(api, path)
        except AssertionError as exc:
            if monotonic() >= until or not exc.args or exc.args[0] != (409, None):
                raise
            sleep(0.1)


def ok(api, path, body=None):
    code, result = api(path, body)
    assert code == 200, (path, code, result.get("error"))
    if path.startswith(LIST):
        assert result["actionAllowed"] is False
    return result


def denied(api, body, path=FROM):
    code, result = api(path, body)
    assert code in REJECT, (path, code)
    assert "costSnapshot" not in result
    return code


@contextmanager
def replace_sample(file, replacement):
    before = file.read_bytes()
    try:
        file.write_bytes(replacement)
        yield
    finally:
        file.write_bytes(before)


def unsigned(kit, case, command):
    with TemporaryDirectory() as tmp:
        data = Path(tmp) / "demo"
        shutil.copyfile(case / "reviewer.json", data.parent / "reviewer.json")
        with server(kit, data) as api:
            denied(api, command)
            preview = ok(api, "/intent-preview", {"text": INTENT})
            view = ok(api, "/goals", dict(text=INTENT, requestId="unsigned", confirmation=preview["confirmation"]))
            goal = data / "work/goals" / view["id"]
            deadline = monotonic() + 20
            while monotonic() < deadline:
                meta = read(goal / "meta.json")
                if meta["status"] == "awaiting_review":
                    break
                sleep(0.1)
            assert meta["status"] == "awaiting_review"
            pending = dict(command, goalId=view["id"], capsule=meta["capsule"]["integrity"])
            status = denied(api, pending)
            assert not ok(api, LIST)["items"]
            assert not list(data.glob("work/private/review-requests/*.sig"))
            assert not (goal / "acceptance.json").exists()
            print("Unsigned and foreign orders refused, pending status", status)


def projected(view, command):
    month = command["months"]
    totals = {"租用": (month * 50000 + 10000, "演练报价甲"), "购入": (250000 + month * 10000, "演练报价乙"),
              "定制": (530000 + month * 6000, "演练报价丙")}
    cost = view["costSnapshot"]
    assert set(cost) == {*command, "original", "artifactSha256", "budgetFen", "options", "best"}
    assert all(cost[k] == v for k, v in command.items())
    assert cost["original"] == INTENT and cost["artifactSha256"] == REPORT
    assert type(cost["budgetFen"]) is int and cost["budgetFen"] == 500000
    assert len(cost["options"]) == len(view["options"]) == 3 and set(view["options"]) == set(totals)
    assert all(set(row) == {"name", "source", "totalFen"} and type(row["totalFen"]) is int
               for row in cost["options"])
    assert {row["name"]: (row["totalFen"], row["source"]) for row in cost["options"]} == totals
    floor = min(value for value, _ in totals.values())
    assert sorted(cost["best"]) == sorted(k for k, (v, _) in totals.items() if v == floor and v <= 500000)
    assert view["actionAllowed"] is False


def negatives(api, data, command, path, goal):
    assert not ok(api, LIST)["items"]
    for fields in (dict(goalId="g-0000000000"), dict(capsule="0" * 64), dict(requestId="custom"),
                   dict(totalFen=0), dict(best=["购入"]), dict(costSnapshot={}), dict(options=[])):
        denied(api, dict(command, **fields))
    for months in (True, 2, 13, 6.0, "6", None):
        denied(api, dict(command, months=months))
    for field in command:
        denied(api, {k: v for k, v in command.items() if k != field})
    denied(api, dict(text="公开演练", requestId="extra", fromCosts=command), LIST)
    denied(api, dict(text="公开演练", requestId="snapshot", costSnapshot=command), LIST)
    for name in ("DELIBERATIONS_REVOKED", "REVOKED"):
        marker = data / "work" / name
        marker.touch(exist_ok=False)
        try:
            print(name, denied(api, command))
        finally:
            marker.unlink()
    assert not ok(api, LIST)["items"]
    quote = data / "samples/租用.json"
    replacement = quote.read_bytes().replace(b'"500"', b'"600"')
    assert replacement != quote.read_bytes()
    artifact = goal / "files/work" / goal.name / "COSTS.json"
    assert digest(artifact) == REPORT
    for target, change in ((quote, replacement), (artifact, artifact.read_bytes() + b" ")):
        verified(api, path)
        with replace_sample(target, change):
            print(target.name, "changed; import response", denied(api, command))
            assert not ok(api, LIST)["items"]
    verified(api, path)
    print("No discussion created after invalid requests")


def authority_and_orders(data):
    work = data / "work"
    return (digest(work / "authority.json"), digest(work / "order.json"),
            sorted(p.name for p in (work / "goals").glob("g-*")))


def no_purchase(api, data, cmd):
    prior = authority_and_orders(data)
    topics = ok(api, LIST)
    for field in ({"purchase": True}, {"actionAllowed": True}, {"authorize": True}):
        assert denied(api, dict(cmd, **field)) in (400, 403, 409)
    assert ok(api, LIST) == topics
    assert authority_and_orders(data) == prior
    print("Purchase and authorization fields refused. No change in topics, orders or grants.")


def exercise(kit, data, goal, cmd):
    path = "/workspaces/" + goal.name
    sealed = snapshots(data)
    grants = authority_and_orders(data)
    with server(kit, data) as api:
        verified(api, path)
        negatives(api, data, cmd, path, goal)
        no_purchase(api, data, cmd)
        ready = Barrier(2, timeout=5)

        def submit(_):
            ready.wait()
            return ok(api, FROM, cmd)

        with ThreadPoolExecutor(max_workers=2) as pool:
            first, second = pool.map(submit, range(2))
        assert first == second and first["selected"] is None
        projected(first, cmd)
        topic = LIST + "/" + first["id"]
        assert len(ok(api, LIST)["items"]) == 1
        event = dict(requestId="observation", expectedRevision=first["revision"], kind="evidence",
                     option="租用", position="challenge", text=OBSERVATION, source="演练观察")
        denied(api, dict(event, fromCosts=cmd), topic + "/events")
        denied(api, dict(event, kind="fromCosts"), topic + "/events")
        assert ok(api, topic) == first
        updated = ok(api, topic + "/events", event)
        assert updated["revision"] == first["revision"] + 1 and updated["selected"] is None
        assert sum(e["text"] == OBSERVATION for e in updated["evidence"]) == 1
        assert ok(api, FROM, cmd) == updated
        projected(updated, cmd)
        print("Concurrent same-month requests, event replay and source projection passed")
    with server(kit, data) as api:
        verified(api, path)
        assert ok(api, FROM, cmd) == ok(api, topic + "/events", event) == updated
        for month in range(3, 13):
            if month == cmd["months"]:
                continue
            body = dict(cmd, months=month)
            row = ok(api, FROM, body)
            projected(row, body)
            assert row["id"] != first["id"] and row["selected"] is None
            print("Month", month, "lowest", row["costSnapshot"]["best"])
        assert len(ok(api, LIST)["items"]) == 10
        assert len(ok(api, "/workspaces")["workspaces"]) == 1
        assert not ok(api, path)["projectDelivery"]["accepted"]
    assert grants == authority_and_orders(data)
    assert snapshots(data) == sealed and not (goal / "acceptance.json").exists()
    assert not read(goal / "meta.json")["modelCalls"]
    print("Restart passed. Inputs, receipts and signatures unchanged; no acceptance.")


def recovery(kit, data, goal, cmd):
    """Recheck the originally approved 6-month topic after a transient material mismatch."""
    path = "/workspaces/" + goal.name
    sealed = snapshots(data)
    grants = authority_and_orders(data)
    quote = data / "samples/购入.json"
    changed = quote.read_bytes().replace(b"2400", b"2401")
    assert changed != quote.read_bytes()
    codes = []
    for i in range(8):
        with server(kit, data) as api:
            verified(api, path)
            baseline = ok(api, FROM, cmd)
            projected(baseline, cmd)
            assert [e["text"] for e in baseline["evidence"]] == [OBSERVATION]
            with replace_sample(quote, changed):
                assert denied(api, cmd) == 409
            verified(api, path)
            start = monotonic()
            times = []
            for _ in range(5):
                code, row = api(FROM, cmd)
                times.append(round((monotonic() - start) * 1000, 1))
                codes.append(code)
                if code == 200:
                    assert row == baseline
            print("Restored quote", i + 1, codes[-5:], "ms after verify", times)
            if i == 7:
                no_purchase(api, data, cmd)
            assert len(ok(api, LIST)["items"]) == 10
            assert not ok(api, path)["projectDelivery"]["accepted"]
    assert grants == authority_and_orders(data)
    assert snapshots(data) == sealed and not (goal / "acceptance.json").exists()
    assert not read(goal / "meta.json")["modelCalls"]
    assert codes == [200] * 40, codes


def run(archive, expected, case, replay):
    assert digest(archive) == expected
    data = case / "demo"
    goal, = (data / "work/goals").glob("g-*")
    m = read(goal / "meta.json")
    assert m["status"] == "completed" and m["text"] == INTENT
    assert len(snapshots(data)) == 27 and not (goal / "acceptance.json").exists()
    command = dict(goalId=goal.name, capsule=m["capsule"]["integrity"], months=6)
    with TemporaryDirectory() as tmp:
        with ZipFile(archive) as z:
            z.extractall(tmp)
        kit = Path(tmp) / "zhan-local"
        print("ZIP", expected, read(kit / "manifest.json")["revision"], goal.name)
        if replay:
            return recovery(kit, data, goal, command)
        unsigned(kit, case, command)
        exercise(kit, data, goal, command)


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("Run without -O")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path)
    parser.add_argument("sha256")
    parser.add_argument("case", type=Path)
    parser.add_argument("--recovery", action="store_true", help="repeat after all ten topics were created")
    args = parser.parse_args()
    os.umask(0o077)
    run(args.archive, args.sha256, args.case.resolve(), args.recovery)
