"""Independent authorized orders, sequential shards. Measure to review only."""
from contextlib import closing
from http.client import HTTPConnection
from http.server import ThreadingHTTPServer
from threading import Thread
import subprocess
import json
import math
import resource
import sys
from time import monotonic_ns

from orca.goal_web import Handler
from stage_e.test_project_host import Project, checksum


def cpu():
    return sum(r.ru_utime + r.ru_stime for r in
               (resource.getrusage(k) for k in (resource.RUSAGE_SELF, resource.RUSAGE_CHILDREN)))


def run(size):
    spans, orders = [], []
    start, before = monotonic_ns(), cpu()
    for offset in range(0, size, 32):
        case = Project()
        try:
            case.setUp()
            n = min(32, size - offset)
            inventory = []
            case.per_unit = {"index": [case.index]}
            for j in range(n):
                path, text = f"input-{offset+j}", f"material {offset+j}"
                ref = case.material(path, text)
                inventory.append(dict(path=path, ref=ref, sha256=checksum(text)))
                case.per_unit[f"file-{j+1}"] = [ref]
            objective = f"核验项目文件 {offset+1} 至 {offset+n}"
            case.ref = case.store("plan", dict(objective=objective, org_id="org", project_id="p",
                policy_version=1, inventory=inventory, lanes=8, index_ref=case.index))
            case.options["plan_for_text"] = lambda scope, text: case.ref
            case.open(8)
            server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
            case.addCleanup(server.server_close)
            server.config = case.root / "config.json"
            server.config.write_text(json.dumps(dict(version=1, dataDir=str(case.root),
                                                     db=str(case.root / "db"), goals=[])))
            server.auth = b"Bearer offline"
            server.stage_e_project_host = case.core
            thread = Thread(target=server.serve_forever, args=(0.01,), daemon=True)
            thread.start()
            case.addCleanup(thread.join)
            case.addCleanup(server.shutdown)
            t = monotonic_ns()
            with closing(HTTPConnection(*server.server_address, timeout=120)) as conn:
                headers = {"Authorization": "Bearer offline", "Content-Type": "application/json",
                           "Origin": f"http://127.0.0.1:{server.server_port}"}
                conn.request("POST", "/api/stage-e/goals",
                             json.dumps(dict(text=objective, requestId=f"order-{offset}")), headers)
                response = conn.getresponse()
                code, view = response.status, json.load(response)
            end = monotonic_ns()
            case.assertEqual(code, 200, view)
            m = case.wb.meta(view["id"])
            case.assertEqual(m["status"], "awaiting_review", m["log"])
            case.assertEqual(len(case.raw()), n)
            case.assertFalse(m["modelCalls"])
            files = case.wb.gdir(view["id"]) / "files" / "work" / view["id"] / "results"
            for j, item in enumerate(inventory, 1):
                case.assertEqual(json.loads((files / f"{j}.json").read_bytes()), item["sha256"])
            records = m["delegation"]["history"]
            case.assertEqual(len(records), n)
            case.assertTrue(all(r["settled"] for r in records))
            case.assertEqual(len(m["delegation"]["stations"]), 9)
            spans.extend([(a-start, b-start) for a,b in (r["runtimeIntervalNs"] for r in records)])
            orders.append((end-t)/1e6)
        finally:
            case.doCleanups()
    elapsed = (monotonic_ns()-start)/1e9
    level = peak = 0
    for _, delta in sorted(event for a,b in spans for event in ((a,1),(b,-1))):
        level += delta
        peak = max(peak, level)
    ms = sorted((b-a)/1e6 for a,b in spans)
    return dict(sha=subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip(), tasks=size, lanes=8, index_stations=1, invoke_peak=peak, order_ms=orders,
                invoke_ms={str(p):ms[math.ceil(size*p/100)-1] for p in (50,95,99)},
                first_invoke_end_ms=min(b for a,b in spans)/1e6, cpu_s=cpu()-before,
                driver_maxrss_kib=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,
                wall_s=elapsed, receipts_s=size/elapsed, settled=size, accepted=0,
                status="awaiting_review", spans_ns=spans)


if __name__ == "__main__":
    print(json.dumps(run(int(sys.argv[1]))))
