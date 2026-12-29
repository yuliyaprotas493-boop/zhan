#!/usr/bin/env python3
"""Validate the full matrix first. Preserve rejected input files on disk."""
import csv
import json
import math
from pathlib import Path
from statistics import median
import sys

ROOT=Path(__file__).resolve().parents[1]/"backend/performance/evidence/batch3"
PROOF="3bd344ed29b586f6294d6446924285575309f4c53bf495e39d080fc96ca8c7f3"


def need(ok,where):
    if not ok:
        raise ValueError(f"missing, failing or inconsistent sample: {where}")


def read(root,name,n):
    with (root/(name+".jsonl")).open() as stream:
        h=json.loads(next(stream))
        rows=[json.loads(line) for line in stream]
    need(len(rows)==n and all(r["accepted"]==1 and "error" not in r for r in rows),name)
    return h,rows


def check_chain(r):
    need(r["proof"]==PROOF and r["revision"]=="cr-79a74dc6d8364f151a2a"
         and r["settled"]==8 and r["spent"]==960 and r["status"]=="accepted"
         and len(r["calls"])==13 and len(r["stops"])==len(r["starts"])==7
         and abs(sum(r["stops"])-r["stop_ms"])<1e-6
         and abs(sum(r["starts"])+r["stop_ms"]-r["life_ms"])<1e-6
         and not any(r[k] for k in ("pending","extra_threads","extra_fds")),r.get("mode"))
    r["shared_stop_ms"]=r["stops"][-1]
    r["seat_stop_ms"]=sum(r["stops"][:-1])
    for k in ("_acceptance","_review","_finish","_run_plan"):
        r[k+"_ms"]=r["stages_ms"][k]


def summary(values):
    v=sorted(values)
    return [len(v),median(v),v[math.ceil(.95*len(v))-1],v[math.ceil(.99*len(v))-1],v[-1]]


def group(out,name,rows,modes,reps,refs=(),jobs=1,duration=None):
    need(len(rows)==len(modes)*reps,name)
    by={}
    for mode in modes:
        group=sorted([r for r in rows if r["mode"]==mode],key=lambda r:r["pair"])
        need([r["pair"] for r in group]==list(range(reps)),(name,mode))
        for r in group:
            r.update(r.get("io",{}))
            if "cpu_ms" in r:
                r["cpu_per_job_ms"]=r["cpu_ms"]/jobs
            if "write_bytes" in r:
                r["write_per_job"]=r["write_bytes"]/jobs
        by[mode]=group
    for mode,items in by.items():
        rate=jobs*reps*1000/(duration or sum(r["ms"] for r in items))
        def emit(key,v,ref="",ratios=None):
            paired=[median(ratios),min(ratios),max(ratios),sum(x>1 for x in ratios)] if ratios else [""]*4
            out.append([name,mode,jobs*reps,0,rate,key,*summary(v),ref,*paired])
        for key in items[0]:
            if key in ("mode","n","pair","pos","task","accepted","width","delay") or not isinstance(items[0][key],(float,int)):
                continue
            v=[r[key] for r in items]
            emit(key,v)
            for ref in refs:
                if mode!=ref and key in ("ms","cpu_ms","process_ms","life_ms","stop_ms","with_audit_ms","cold_ms"):
                    emit(key,v,ref,[a[key]/b for a,b in zip(by[ref],v)])
        if "tasks" in items[0]:
            tasks=[task for r in items for task in (r["tasks"].values() if isinstance(r["tasks"],dict) else r["tasks"])]
            emit("response_ms",[t["ms"] for t in tasks])
            emit("queue_ms",[t["queue_ms"] for t in tasks])
            emit("service_ms",[t["ms"]-t["queue_ms"] for t in tasks])
        if "spans" in items[0]:
            emit("commit_ms",[s for r in items for s in r["spans"]])


def main(root):
    out=[]
    for name,reps,modes,refs in [
        ("chain",10,"first previous integration wired tuned pool","first previous integration wired"),
        ("final",6,"first previous best integration wired tuned","first previous best integration wired"),
        ("confirm",6,"integration wired tuned pool","integration wired"),
        ("layers",4,"integration shared_only seat_only wired","integration"),
        ("session",6,"poll wake session","poll wake")]:
        modes=modes.split()
        h,rs=read(root,name,reps*len(modes))
        need(h["modes"]==modes and h["pairs"]==reps,name)
        for i,r in enumerate(rs):
            pair,pos=divmod(i,len(modes))
            pivot=pair//2%len(modes)
            order=modes[pivot:]+modes[:pivot]
            need((r["pair"],r["mode"])==(pair,order[::-1 if pair%2 else 1][pos]),name)
            if name!="session":
                check_chain(r)
                need(h["integration"]=="25429370a455fc7f1d9177128e66470ca02c3ed6"
                     and h["previous"].startswith("681fda3") and h["first"].startswith("0f057e5"),name)
            else:
                need(r["verified"]==8 and len(r["calls"])==8,name)
        group(out,name,rs,modes,reps,refs.split(),8 if name=="session" else 1)
    for label in ("delivery","delivery-final"):
        h,rs=read(root,label,128)
        need(h["verified"]==128 and h["logical"]==128,label)
        for r in rs:
            check_chain(r)
            r.update(pair=r["task"],mode="tuned",service_ms=r["delivery_ms"]-r["queue_ms"])
        group(out,label,rs,["tuned"],128,duration=h["ms"])
    _,rs=read(root,"recovery",12)
    for r in rs:
        need(r["pending"]==0 and r["spent"]==13 and r["forwarded"]==1
             and r["exit"]==dict(before=71,after=72)[r["mode"]]
             and (r["held"]>0 if r["mode"]=="before" else r["held"]==0),"recovery")
    group(out,"proxy-recovery",rs,["before","after"],6)
    _,rs=read(root,"load",96)
    for delay in (0,25):
        for n in (1,4,8,16,32,64,128,256):
            rows=[r for r in rs if r["n"]==n and r["delay"]==delay]
            for r in rows:
                need(r["verified"]==len(r["tasks"])==n and all(t["verified"] for t in r["tasks"].values())
                     and r["active_peak"]<=r["slots"] and not (r["pending"] or r["extra_fds"] or r["extra_threads"]),"load")
            group(out,f"load-{delay}-{n}",rows,["wake","pool"],3,["wake"],n)
    _,rows=read(root,"width",18)
    for r in rows:
        need(r["verified"]==len(r["tasks"])==128 and r["active_peak"]<=r["width"]
             and all("error" not in t for t in r["tasks"]),"width")
        r["mode"]=str(r["width"])
    group(out,"width",rows,["4","8","16","32","64","128"],3,["4","8"],128)
    _,rs=read(root,"storage",138)
    for kind,sizes,modes in [("workspace",[16,256,1024],["copytree","pair","pack","rust"]),
                             ("state",[32,256,2000],["store","rust","journal"]),
                             ("recovery",[32],["before","after"])]:
        for size in sizes:
            rows=[r for r in rs if r["kind"]==kind and r["n"]==size]
            if kind!="recovery":
                need(len({r["proof"] for r in rows})==1,kind)
            for r in rows:
                if kind=="workspace":
                    need(r["files"]==size*2,kind)
                    r["cold_ms"]=r["ms"]+(r["setup"]["ms"] if r["mode"] in ("rust","pack") else 0)
                elif kind=="state":
                    need(len(r["spans"])==16,kind)
                else:
                    need(r["exit"]==dict(before=77,after=78)[r["mode"]],kind)
            group(out,f"{kind}-{size}",rows,modes,6,modes[:2] if kind!="recovery" else ())
    w=csv.writer(sys.stdout,lineterminator="\n")
    w.writerow("series mode jobs errors per_second metric samples p50 p95 p99 max reference paired_p50 min max_ratio wins".split())
    w.writerows(out)


if __name__=="__main__":
    main(Path(sys.argv[1]) if len(sys.argv)>1 else ROOT)
