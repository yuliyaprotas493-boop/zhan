#!/usr/bin/env python3
"""Crash the handler before/after settlement of a real loopback response."""
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import traceback

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"backend"))
from performance.lifecycle import LifecycleProxy, require_clear
from performance.measure import clock,hardware
from performance.test_batch2_e_close import send,reply
from stage_g.budget import _Control
from stage_g.tests.mock_upstream import MockUpstream


def child(root,base,point):
    if not base.startswith("http://127.0.0.1:"):
        raise ValueError("loopback fixture only")
    class Crash(LifecycleProxy):
        def release(self,*a,**kw):
            if point=="before":
                os._exit(71)
            super().release(*a,**kw)
            os._exit(72)
    p=Crash(_Control(root,10000),base,lambda:"").start()
    try:
        send(p,"one")
    finally:
        p.stop()


def sample(root,point):
    delivered=[]
    def answer(body,n):
        result=reply("real-loopback")
        delivered.append(result[1])
        return result
    up=MockUpstream(answer)
    try:
        r=subprocess.run([sys.executable,__file__,str(root),up.base,point],timeout=20)
        if r.returncode!=(71 if point=="before" else 72) or len(delivered)!=1:
            raise RuntimeError("missing crash point")
        doc,=delivered
        digest=hashlib.sha256(json.dumps(doc).encode()).hexdigest()
        times=[]
        for i in range(2):
            start=clock()
            p=LifecycleProxy(_Control(root,10000),up.base,lambda:"").start()
            try:
                snap=p.ledger.snapshot()
                row=p.ledger.lookup("one")
                times.append((clock()-start)/1e6)
                if i==0:
                    held=snap["pendingTokens"]
                must_hold=(point=="before" and i==0)
                if (p.recovered["chargedLeases"]!=int(must_hold)
                        or snap["pendingTokens"]!=(row["reserved"] if must_hold else 0)
                        or send(p,"one")!=403 or p.forwarded):
                    raise ValueError("missing hold or repeated dispatch")
                result=p.ledger.reconcile("one",usage=doc["usage"],cost=doc["cost_usd"],
                                          receipt_id=doc["receipt_id"],payload_hash=digest,resolved_by="fixture")
                if result["reconciled"]!=must_hold:
                    raise ValueError("not idempotent")
            finally:
                p.stop()
            require_clear(p)
            if (p.final_snapshot["spent"]!=13 or p.final_snapshot["knownCostUsd"]!=.01
                    or p.ledger.lookup("one")["payload_hash"]!=digest or len(up.requests)!=1):
                raise ValueError("wrong final ledger")
        return dict(ms=times[0],second_ms=times[1],held=held,spent=13,forwarded=len(up.requests),
                    pending=p.final_snapshot["pendingTokens"],exit=r.returncode,accepted=1)
    finally:
        up.close()


def main():
    if len(sys.argv)>1:
        child(Path(sys.argv[1]),*sys.argv[2:])
        return
    print(json.dumps(dict(hardware=hardware(),pairs=6)),flush=True)
    failures=0
    for k in range(6):
        for point in (["before","after"] if k%2==0 else ["after","before"]):
            row=dict(mode=point,pair=k)
            try:
                with tempfile.TemporaryDirectory() as tmp:
                    row.update(sample(Path(tmp),point))
            except Exception:
                row.update(accepted=0,error=traceback.format_exc())
                failures+=1
            print(json.dumps(row),flush=True)
    return bool(failures)


if __name__=="__main__":
    sys.exit(main())
