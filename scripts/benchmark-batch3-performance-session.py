#!/usr/bin/env python3
"""Single authority, same ledger, eight serial requests. No shared cross-run pool."""
from contextlib import closing
import hashlib
import json
import os
from pathlib import Path
import runpy
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
import traceback

HERE=Path(__file__).resolve()
sys.path.insert(0,str(HERE.parents[1]/"backend"))
from miniswe_adapter.budget_proxy import BudgetProxy
from performance.lifecycle import BoundedProxy,LifecycleProxy
from performance.measure import clock,hardware,mem
from performance.test_batch2_e_close import send
from stage_g.budget import _Control
from stage_g.tests.mock_upstream import MockUpstream,chat_reply
io=runpy.run_path(str(HERE.with_name("benchmark-batch3-performance.py")))["io"]


def run(mode,root):
    def answer(_,n):
        return 200,dict(chat_reply(str(n),11,2)[1],receipt_id=f"receipt-{n}")
    before=len(os.listdir("/proc/self/fd"))
    start_threads=set(threading.enumerate())
    up=MockUpstream(answer)
    try:
        old,cpu,t=io(),time.process_time_ns(),clock()
        starts,stops,calls=[],[],[]
        cls=dict(poll=BudgetProxy,wake=LifecycleProxy,session=BoundedProxy)[mode]
        batch=8 if mode=="session" else 1
        for i in range(0,8,batch):
            ctl=_Control(root,100000)
            begin=clock()
            p=cls(ctl,up.base,lambda:"",step_cap=8).start()
            starts.append((clock()-begin)/1e6)
            try:
                for j in range(i,i+batch):
                    begin=clock()
                    if send(p,f"call-{j}")!=200:
                        raise ValueError("blocked")
                    calls.append((clock()-begin)/1e6)
            finally:
                begin=clock()
                p.stop()
                stops.append((clock()-begin)/1e6)
            if p.thread.is_alive() or p.ledger._conns:
                raise ValueError("retained")
        wall,used=(clock()-t)/1e6,(time.process_time_ns()-cpu)/1e6
        traffic={k:v-old[k] for k,v in io().items()}
        t=clock()
        with closing(sqlite3.connect(p.ledger.path.as_uri()+"?mode=ro",uri=True)) as db:
            rows=db.execute("select invocation,receipt,charged,payload_hash,dispatch_state,pending from leases "
                            "order by invocation").fetchall()
            expected=[(f"call-{i}",f"receipt-{i+1}",13,hashlib.sha256(
                json.dumps(answer(None,i+1)[1]).encode()).hexdigest(),"settled",0) for i in range(8)]
            if (rows!=expected or db.execute("pragma integrity_check").fetchone()!=("ok",)
                    or p.ledger.snapshot()["spent"]!=104 or len(up.requests)!=8):
                raise ValueError("receipt mismatch")
        audit=(clock()-t)/1e6
    finally:
        up.close()
    if set(threading.enumerate())-start_threads or len(os.listdir("/proc/self/fd"))!=before:
        raise ValueError("leak")
    return dict(accepted=1,verified=8,ms=wall,cpu_ms=used,io=traffic,rss_kib=mem(),audit_ms=audit,
                starts=starts,stops=stops,calls=calls,life_ms=sum(starts)+sum(stops),stop_ms=sum(stops))


def main():
    if len(sys.argv)==2:
        with tempfile.TemporaryDirectory() as tmp:
            print(json.dumps(run(sys.argv[1],Path(tmp))))
        return
    modes=["poll","wake","session"]
    print(json.dumps(dict(hardware=hardware(),pairs=6,modes=modes)),flush=True)
    failures=0
    for k in range(6):
        order=modes[k//2:]+modes[:k//2]
        for mode in order[::-1] if k%2 else order:
            row=dict(mode=mode,pair=k)
            try:
                p=subprocess.run([sys.executable,__file__,mode],text=True,capture_output=True,timeout=60)
                if p.returncode:
                    raise RuntimeError(p.stderr)
                row.update(json.loads(p.stdout))
            except Exception:
                row.update(accepted=0,error=traceback.format_exc())
                failures+=1
            print(json.dumps(row,separators=(",",":")),flush=True)
    return bool(failures)


if __name__=="__main__":
    sys.exit(main())
