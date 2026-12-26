#!/usr/bin/env python3
"""128 distinct loopback requests in four independent budget scopes. No retries."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing,ExitStack
import hashlib
import argparse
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
from performance.lifecycle import BoundedProxy, require_clear
from performance.measure import clock, hardware, mem, cgroup_value
from stage_g.budget import _Control
from stage_g.tests.mock_upstream import MockUpstream, chat_reply
io = runpy.run_path(str(HERE.with_name("benchmark-batch3-performance.py")))["io"]


def guard(width):
    for name,need in (("memory",(1024+width*24)<<20),("pids",128+width*4)):
        limit = cgroup_value(name+".max")
        if limit != "max":
            current = cgroup_value(name+".current")
            if not limit or not current or not limit.isdecimal() or not current.isdecimal():
                raise RuntimeError("unknown cgroup capacity: "+name)
            if int(limit)-int(current) < need:
                raise RuntimeError("insufficient "+name)
    if width>128 or width<1 or resource.getrlimit(resource.RLIMIT_NOFILE)[0]<512+width*10:
        raise RuntimeError("width or descriptor limit")


def run(width):
    guard(width)
    before = set(threading.enumerate())
    fd = lambda: len(os.listdir("/proc/self/fd"))
    start_fd = fd()
    lock = threading.Lock()
    hits = []
    active,peak = [0,0],[0,0,0,0]

    def step(i,amount):
        with lock:
            active[i]+=amount
            peak[i]=max(peak[i],active[i])
            if amount>0:
                peak[2]=max(peak[2],fd())
                peak[3]=max(peak[3],threading.active_count())

    def doc(k):
        return dict(chat_reply(k,7,4)[1],receipt_id="receipt-"+k)

    def serve(body,number):
        key=body["model"]
        hits.append(key)
        step(1,1)
        try:
            time.sleep(.1)
            return 200,doc(key)
        finally:
            step(1,-1)

    with tempfile.TemporaryDirectory() as root,ExitStack() as cleanup:
        up=MockUpstream(serve)
        cleanup.callback(up.close)
        up.server.socket.listen(128)
        initial,cpu,t=io(),time.process_time_ns(),clock()
        proxies=[]
        for j in range(4):
            p=BoundedProxy(_Control(Path(root)/str(j),100000),up.base,lambda:"",slots=32,step_cap=32).start()
            cleanup.callback(p.stop)
            p.server.socket.listen(32)
            proxies.append(p)

        def worker(i):
            key=f"task-{i}"
            proxy=proxies[i%4]
            q=clock()
            step(0,1)
            try:
                req=urllib.request.Request(proxy.base_url+"/chat/completions",
                    json.dumps(dict(model=key,messages=[],max_tokens=16)).encode(),{"X-Budget-Invocation":key})
                with urllib.request.urlopen(req,timeout=30) as response:
                    raw=response.read()
                if raw!=json.dumps(doc(key)).encode():
                    raise ValueError("wrong response")
                return dict(key=key,ms=(clock()-t)/1e6,queue_ms=(q-t)/1e6)
            except Exception:
                return dict(key=key,error=traceback.format_exc())
            finally:
                step(0,-1)

        with ThreadPoolExecutor(width) as ex:
            tasks=list(ex.map(worker,range(128)))
        verified=0
        for j,p in enumerate(proxies):
            p.stop()
            require_clear(p)
            with closing(sqlite3.connect(p.ledger.path.as_uri()+"?mode=ro",uri=True)) as db:
                db.row_factory=sqlite3.Row
                records={r["invocation"]:r for r in db.execute("select * from leases")}
                if db.execute("pragma integrity_check").fetchone()[0]!="ok" or len(records)!=32:
                    raise ValueError("ledger integrity")
            for task in tasks[j::4]:
                k=task["key"]
                r=records[k]
                if ("error" not in task and r["charged"]==11 and not r["pending"] and hits.count(k)==1
                        and r["receipt"]=="receipt-"+k and r["cost"] is None
                        and r["payload_hash"]==hashlib.sha256(json.dumps(doc(k)).encode()).hexdigest()):
                    verified+=1
        wall,used=(clock()-t)/1e6,(time.process_time_ns()-cpu)/1e6
        traffic={k:v-initial[k]for k,v in io().items()}
    return dict(active_peak=peak[0],upstream_peak=peak[1],fd_observed=peak[2],threads_peak=peak[3],
                ms=wall,cpu_ms=used,rss_kib=mem(),io=traffic,verified=verified,tasks=tasks,
                accepted=int(verified==len(hits)==128 and fd()==start_fd and not set(threading.enumerate())-before))


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("child", type=int, nargs="?")
    parser.add_argument("--widths", type=int, nargs="+", default=[1,4,8,16,32,64,128])
    args = parser.parse_args()
    if args.child is not None:
        print(json.dumps(run(args.child)))
        return
    widths=args.widths
    print(json.dumps(dict(hardware=hardware(),widths=widths,pairs=3)),flush=True)
    for k in range(3):
        for width in widths[::-1] if k==1 else widths:
            row=dict(pair=k,width=width)
            try:
                guard(width)
                p=subprocess.run([sys.executable,__file__,str(width)],capture_output=True,text=True,timeout=90)
                if p.returncode:
                    raise RuntimeError(p.stderr)
                row.update(json.loads(p.stdout))
            except Exception:
                row.update(accepted=0,error=traceback.format_exc())
            print(json.dumps(row,separators=(",",":")),flush=True)
            if not row["accepted"]:
                return 1
    return 0


if __name__=="__main__":
    sys.exit(main())
