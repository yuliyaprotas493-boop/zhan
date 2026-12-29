#!/usr/bin/env python3
"""Private workspaces and organization fixtures only. Validate every published byte."""
import argparse
import fcntl
import hashlib
import json
import os
from pathlib import Path
import resource
import runpy
import shutil
import subprocess
import sys
import tempfile
import time
import traceback
from unittest.mock import patch

HERE = Path(__file__).resolve()
sys.path.insert(0,str(HERE.parents[1]/"backend"))
from genorg import org_base
from performance.atomic_state import StateJournal
from performance.indent_store import StateJson
from performance.measure import hardware,clock,mem
from performance.pack import capture, materialize
from performance.workspace_pair import copy_pair
from stage_g.org_runner import IGNORE
from stage_g.artifacts import tree_hashes

io = runpy.run_path(str(HERE.with_name("benchmark-batch3-performance.py")))["io"]


def probe():
    with tempfile.TemporaryFile() as src, tempfile.TemporaryFile() as dst:
        src.write(b"test")
        src.flush()
        try:
            fcntl.ioctl(dst,0x40049409,src.fileno())
        except OSError as e:
            return dict(reflink=False,errno=e.errno)
        dst.seek(0)
        dst.write(b"edit")
        dst.flush()
        src.seek(0)
        return dict(reflink=src.read()==b"test")


def cpu():
    child = resource.getrusage(resource.RUSAGE_CHILDREN)
    return 1000*(time.process_time()+child.ru_utime+child.ru_stime)


def measure(fn):
    old,ticks,t = io(),cpu(),clock()
    fn()
    elapsed,used = (clock()-t)/1e6,cpu()-ticks
    return dict(ms=elapsed,cpu_ms=used,io={k:v-old[k] for k,v in io().items()},
                rss_kib=mem(),child_peak_kib=resource.getrusage(resource.RUSAGE_CHILDREN).ru_maxrss)


def workspace(src,dest,mode,native,pack):
    targets = [dest/"base",dest/"candidate"]
    def build():
        if mode=="copytree":
            for root in targets:
                shutil.copytree(src,root,ignore=IGNORE)
        elif mode=="pair":
            copy_pair(src,*targets,ignore=IGNORE)
        else:
            materialize(pack,pack.key,*targets,native=native if mode=="rust" else None)
    result = measure(build)
    t = clock()
    want = tree_hashes(src)
    if any(tree_hashes(root)!=want for root in targets):
        raise ValueError("manifest mismatch")
    for name in want:
        files = [d/name for d in (src,*targets)]
        stats = [p.stat() for p in files]
        if (len({(s.st_ino,s.st_dev)for s in stats})!=3
                or len({(s.st_mode,s.st_size,s.st_mtime_ns) for s in stats})!=1
                or any(p.read_bytes()!=files[0].read_bytes() for p in files[1:])):
            raise ValueError("isolation or metadata failure")
    return dict(result,audit_ms=(clock()-t)/1e6,files=len(want)*2,
                proof=hashlib.sha256(json.dumps(want,sort_keys=True).encode()).hexdigest())


def vector(n):
    return dict(schema=org_base.SCHEMA,revision=0,seq=0,
                stations={str(i):{"state":"active"}for i in range(6)},
                board=[dict(n=i,text="组织记录 []\n"+"x"*80) for i in range(n)])


def record(i):
    return dict(seq=i,at=i*1.5,kind="update")


def expected(n,i):
    doc = dict(vector(n),seq=i,revision=i+1)
    raw = json.dumps(doc,ensure_ascii=False,indent=1,sort_keys=True).encode()
    log = "".join(json.dumps(record(k),ensure_ascii=False,sort_keys=True)+"\n" for k in range(1,i+1))
    return raw,log.encode()


def state(dest,mode,n,fmt):
    journal = mode=="journal"
    seed = vector(n)
    spans = []
    def persist():
        store = StateJournal(dest,fmt) if journal else org_base._Store(dest)
        try:
            for i in range(16):
                t = clock()
                if journal:
                    doc = store.load() if i else seed
                    doc["seq"] = i
                    store.save(doc,[record(i)] if i else [])
                else:
                    with store.locked():
                        doc = store.load() if i else seed
                        doc["seq"] = i
                        store.save(doc,[record(i)] if i else [])
                spans.append((clock()-t)/1e6)
        finally:
            if journal:
                store.close()
    with patch.object(org_base,"json",fmt if mode=="rust" else json):
        result = measure(persist)
    t = clock()
    if journal:
        store = StateJournal(dest,fmt)
        try:
            raw,log = store.evidence()
        finally:
            store.close()
    else:
        store = org_base._Store(dest)
        raw,log = store.state.read_bytes(),store.events.read_bytes()
    recovery = (clock()-t)/1e6
    if (raw,log)!=expected(n,15):
        raise ValueError("state or events mismatch")
    return dict(result,recovery_ms=recovery,spans=spans,proof=hashlib.sha256(raw+log).hexdigest())


def crash(path,point):
    store = StateJournal(path,json)
    doc = vector(32)
    store.save(doc,[])
    doc["seq"] = 1
    if point=="before":
        def stop(sql):
            if sql=="COMMIT":
                os._exit(77)
        store.db.set_trace_callback(stop)
    store.save(doc,[record(1)])
    os._exit(78)


def recovery(root,mode):
    p = subprocess.run([sys.executable,__file__,"--crash",mode,"--root",str(root)],timeout=30)
    if p.returncode!=(77 if mode=="before" else 78):
        raise RuntimeError(p.returncode)
    times=[]
    for _ in range(2):
        t=clock()
        s=StateJournal(root,json)
        try:
            pair=s.evidence()
        finally:
            s.close()
        times.append((clock()-t)/1e6)
        if pair!=expected(32,int(mode=="after")):
            raise ValueError("torn state")
    return dict(ms=times[0],second_ms=times[1],exit=p.returncode)


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--root",type=Path,required=True)
    p.add_argument("--crash",choices=["before","after"])
    args = p.parse_args()
    if args.crash:
        crash(args.root,args.crash)
    fmt = StateJson(args.root/"indent.so")
    print(json.dumps(dict(hardware=hardware(),**probe())),flush=True)
    failures = 0
    for kind,sizes,modes in [("workspace",(16,256,1024),["copytree","pair","pack","rust"]),
                             ("state",(32,256,2000),["store","rust","journal"]),
                             ("recovery",(32,),["before","after"])]:
        for n in sizes:
            with tempfile.TemporaryDirectory() as path:
                src = Path(path)
                setup = {}
                if kind=="workspace":
                    for i in range(n):
                        (src/str(i)).write_bytes(bytes([i%8])*min(16384,4194304//n))
                    packs=[]
                    setup = measure(lambda:packs.append(capture(src,IGNORE)))
                    setup["unique_blobs"] = len(packs[0].contents)
                proof = None
                for k in range(6):
                    j = k//2
                    order = modes[j:]+modes[:j]
                    for pos,mode in enumerate(order[::-1] if k%2 else order):
                        row = dict(kind=kind,n=n,mode=mode,pair=k,pos=pos,setup=setup)
                        try:
                            with tempfile.TemporaryDirectory() as dest:
                                if kind=="workspace":
                                    result = workspace(src,Path(dest),mode,args.root/"pack-writer",packs[0])
                                elif kind=="state":
                                    result = state(Path(dest),mode,n,fmt)
                                else:
                                    result = recovery(Path(dest),mode)
                                row.update(result)
                                if proof is not None and proof!=result["proof"]:
                                    raise ValueError("different evidence")
                                proof=result.get("proof")
                                row.update(accepted=1)
                        except Exception:
                            failures+=1
                            row.update(accepted=0,error=traceback.format_exc())
                        print(json.dumps(row,separators=(",",":")),flush=True)
    return bool(failures)


if __name__=="__main__":
    sys.exit(main())
