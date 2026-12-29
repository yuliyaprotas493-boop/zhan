#!/usr/bin/env python3
"""Independent HTTP requests against an isolated persistent proxy, or complete runs."""
import argparse
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
import hashlib
import json
import os
from pathlib import Path
import resource
import runpy
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
import traceback
import urllib.request

HERE = Path(__file__).resolve()
sys.path.insert(0,str(HERE.parents[1]/"backend"))
from performance.lifecycle import BoundedProxy, LifecycleProxy, require_clear
from performance.measure import clock, hardware, mem
from stage_g.budget import _Control
from stage_g.tests.mock_upstream import MockUpstream, chat_reply

common = runpy.run_path(str(HERE.with_name("benchmark-batch3-performance.py")))
io = common["io"]


def capacity():
    cgroup = Path("/sys/fs/cgroup")
    def free(name, default):
        cap = (cgroup/(name+".max")).read_text().strip()
        return default if cap == "max" else int(cap)-int((cgroup/(name+".current")).read_text())
    quota, period = (cgroup/"cpu.max").read_text().split()
    cores = len(os.sched_getaffinity(0))
    if quota != "max":
        cores = min(cores,max(1,int(quota)//int(period)))
    return min(8, cores*2, (free("memory",8<<30)-(512<<20))//(128<<20),
               (resource.getrlimit(resource.RLIMIT_NOFILE)[0]-128)//24,
               (free("pids",1024)-64)//8)


def request(folder, n, mode, delay, limit):
    slots = min(n,limit,capacity())
    if slots < 1 or not 1 <= n <= 512 or resource.getrlimit(resource.RLIMIT_NOFILE)[0] < 256+4*n:
        raise RuntimeError("insufficient headroom or batch too large")
    fd = lambda: len(os.listdir("/proc/self/fd"))
    threads, old = set(threading.enumerate()), fd()
    lock = threading.Lock()
    hits, peak, active = [], [old,0,0], 0

    def expected(key):
        return dict(chat_reply(key,7,4)[1],receipt_id="receipt-"+key)

    def serve(body, _):
        key = body["model"]
        with lock:
            hits.append(key)
        if delay:
            time.sleep(delay/1000)
        return 200, expected(key)

    upstream = MockUpstream(serve)
    tasks = {}
    try:
        before, cpu, start = io(),time.process_time_ns(),clock()
        cls = LifecycleProxy if mode=="wake" else BoundedProxy
        extra = {} if mode=="wake" else dict(slots=slots*2)
        proxy = cls(_Control(folder,1000000),upstream.base,lambda:"",step_cap=n,**extra).start()
        def run(i):
            nonlocal active
            key = f"work-{i}"
            t = clock()
            with lock:
                active += 1
                peak[1] = max(peak[1],active)
            try:
                body = json.dumps(dict(model=key,messages=[],max_tokens=16)).encode()
                req = urllib.request.Request(proxy.base_url+"/chat/completions",body,{"X-Budget-Invocation":key})
                with urllib.request.urlopen(req, timeout=30) as response:
                    with lock:
                        peak[0] = max(peak[0],fd())
                        peak[2] = max(peak[2],len(proxy.ledger._conns))
                    raw = response.read()
                if raw != json.dumps(expected(key)).encode():
                    raise ValueError("wrong output")
                tasks[key] = dict(ms=(clock()-start)/1e6,queue_ms=(t-start)/1e6)
            except Exception:
                tasks[key] = dict(error=traceback.format_exc())
            finally:
                with lock:
                    active -= 1
        try:
            with ThreadPoolExecutor(slots) as ex:
                list(ex.map(run,range(n)))
        finally:
            proxy.stop()
        t = clock()
        require_clear(proxy)
        with closing(sqlite3.connect(proxy.ledger.path.as_uri()+"?mode=ro",uri=True)) as db:
            db.row_factory = sqlite3.Row
            integrity = db.execute("pragma integrity_check").fetchone()[0]
            records = {r["invocation"]:r for r in db.execute("select * from leases")}
        for key,item in tasks.items():
            r = records.get(key)
            item["verified"] = int("error" not in item and hits.count(key)==1 and r is not None
                and integrity=="ok" and r["payload_hash"]==hashlib.sha256(json.dumps(expected(key)).encode()).hexdigest()
                and r["receipt"]=="receipt-"+key and r["charged"]==11 and r["pending"]==0
                and r["status"]==r["dispatch_state"]=="settled" and r["cost"] is None)
        count = sum(v["verified"] for v in tasks.values())
        end = clock()
        used = time.process_time_ns()-cpu
        traffic = {k:v-before[k] for k,v in io().items()}
    finally:
        upstream.close()
    snap = proxy.final_snapshot
    ok = (count==n==len(hits)==len(records)==snap["calls"] and snap["verifiedTokens"]==n*11
          and not proxy.ledger._conns and fd()==old and not set(threading.enumerate())-threads)
    return dict(slots=slots,active_peak=peak[1],fd_observed=peak[0],connections_observed=peak[2],
                extra_fds=fd()-old,extra_threads=len(set(threading.enumerate())-threads),
                cpu_ms=used/1e6,ms=(end-start)/1e6,audit_ms=(end-t)/1e6,rss_kib=mem(),
                io=traffic,tasks=tasks,verified=count,accepted=int(ok),pending=snap["pendingCalls"])


def chain(n,trees):
    slots = min(4,capacity()//2)
    if slots < 1 or not 1 <= n <= 256:
        raise RuntimeError("insufficient headroom or batch too large")
    start = clock()
    def run(i):
        row = dict(task=i,queue_ms=(clock()-start)/1e6)
        try:
            p = subprocess.run([sys.executable,str(HERE.with_name("benchmark-batch3-performance.py")),
                                "--trees",str(trees),"--child","tuned"],capture_output=True,text=True,timeout=90)
            if p.returncode:
                raise RuntimeError(p.stderr)
            row.update(json.loads(p.stdout))
        except Exception:
            row.update(error=traceback.format_exc(),accepted=0)
        row["delivery_ms"] = (clock()-start)/1e6
        return row
    with ThreadPoolExecutor(slots) as ex:
        results = list(ex.map(run,range(n)))
    total = (clock()-start)/1e6
    print(json.dumps(dict(ms=total,logical=n,slots=slots,hardware=hardware(),
                          verified=sum(r["accepted"] for r in results))))
    for row in results:
        print(json.dumps(row,separators=(",",":")))
    return not all(r["accepted"] for r in results)


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--child",choices=["pool","wake"])
    p.add_argument("--count",type=int,default=128)
    p.add_argument("--delay",type=int,default=0)
    p.add_argument("--slots",type=int,default=8)
    p.add_argument("--pairs",type=int,default=3)
    p.add_argument("--chain",type=Path)
    a = p.parse_args()
    if a.chain:
        return chain(a.count,a.chain)
    if a.child:
        with tempfile.TemporaryDirectory() as tmp:
            print(json.dumps(request(Path(tmp),a.count,a.child,a.delay,a.slots)))
        return
    print(json.dumps(dict(hardware=hardware(),pairs=a.pairs)),flush=True)
    failures = 0
    for delay in (0,25):
        for n in (1,4,8,16,32,64,128,256):
            for k in range(a.pairs):
                for mode in (["wake","pool"] if k%2==0 else ["pool","wake"]):
                    row = dict(mode=mode,delay=delay,n=n,pair=k)
                    try:
                        proc = subprocess.run([sys.executable,__file__,"--child",mode,"--count",str(n),
                                               "--delay",str(delay),"--slots",str(a.slots)],
                                              text=True,capture_output=True,timeout=100)
                        if proc.returncode:
                            raise RuntimeError(proc.stderr)
                        row.update(json.loads(proc.stdout))
                    except Exception:
                        row.update(accepted=0,error=traceback.format_exc())
                    failures += 1-row["accepted"]
                    print(json.dumps(row,separators=(",",":")),flush=True)
    return bool(failures)


if __name__ == "__main__":
    sys.exit(main())
