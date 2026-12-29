"""Measure explicit partial handoff until 1) durable reply 2) all file receipts await review."""
from pathlib import Path
from tempfile import TemporaryDirectory
import json
import os
import sqlite3
import subprocess
import sys
import time

from stage_e.local_project import open_project
from stage_e.project_intent import OBJECTIVE, DUPLICATES
from stage_e.office import bind_discussions
from stage_e.auto_flow import AutoFlow
from stage_e.deliberations import dispatch


def run(n):
    with TemporaryDirectory() as folder:
        base = Path(folder)
        src, root = base/"src", base/"work"
        src.mkdir()
        originals = {f"t{i}":bytes([i%2]) for i in range(n)}
        for name, data in originals.items():
            (src/name).write_bytes(data)
        os.environ.update(GENAI_SPANS_DB=str(base/"spans.db"), CONSOLE_DATA_DIR=str(base/"data"),
                          STAGE_E_MODEL_ALLOW_PAID="0", STAGE_E_MODEL_ROUTE_FILE="")
        h = open_project(root,src,OBJECTIVE,duplicates=True,handover_check=True)
        try:
            auth = {"deliberations":h.scope}
            (root/"authority.json").write_text(json.dumps(auth))
            bind_discussions(h,auth,create=True)
            h.approved_objective = OBJECTIVE
            h.confirm_plan = False
            h.auto_flow = AutoFlow(h,lambda *_:None)
            h.rehearsal = True
            text = f"这{n}份文件里有没有内容一模一样的？给我指出来就行，删掉重复的。"
            row = dispatch(h,"",dict(text=text,requestId="create",requestedWork=True))[1]
            offered = row["localOrder"]
            assert offered["files"] == n and offered["objective"] == DUPLICATES
            body = dict(revision=1,objective=offered["objective"],confirmation=offered["confirmation"])
            start = time.monotonic_ns()
            value = dispatch(h,row["id"]+"/orders",body)[1]
            reply = time.monotonic_ns()
            if value["status"]=="running":
                h.auto_flow.tick()
            end = time.monotonic_ns()
            gid = value["id"]
            meta = h.workbench.meta(gid)
            assert len(meta["receipts"]) == n and not meta["modelCalls"]
            assert meta["status"] == "awaiting_review" and meta["text"] == DUPLICATES
            assert len(meta["delegation"]["pending"]) == n and not h.auto_flow.attention
            assert meta["attempts"]=={f"file-{i}":1 for i in range(1,n+1)}
            assert not (h.workbench.gdir(gid)/"acceptance.json").exists()
            assert dispatch(h,row["id"],None)[1]["localOrder"]["goalId"] == gid
            assert dispatch(h,row["id"]+"/orders",body)[1]["id"] == gid
            assert len(list(h.workbench.root.glob("g-*")))==1
            assert {p.name:p.read_bytes() for p in src.iterdir()} == originals
            with sqlite3.connect((root/"private/budget-ledger.sqlite3").as_uri()+"?mode=ro",uri=True) as db:
                assert db.execute("SELECT spent, unknown_usage, settled FROM totals").fetchall()==[(0,0,n)]
                assert db.execute("SELECT count(*) FROM leases WHERE pending=0 AND conflict IS NULL AND status='settled'").fetchone()==(n,)
            ack = value["projectDelivery"]["work"]
            print(json.dumps(dict(revision=subprocess.check_output(["git","rev-parse","HEAD"],text=True).strip(),
                goal=gid,files=n,stations=h.delegation.parallelism,replyMs=round((reply-start)/1e6,2),
                replyStatus=value["status"],checkedAtReply=ack["checked"],toPendingMs=round((end-start)/1e6,2),
                receipts=len(meta["receipts"]),settled=n,accepted=False,modelCalls=0,replayedOnce=True,
                status=meta["status"])),flush=True)
        finally:
            h.close()


if __name__ == "__main__":
    assert __debug__ and Path(open_project.__code__.co_filename).resolve()==Path("backend/stage_e/local_project.py").resolve()
    for arg in sys.argv[1:]:
        run(int(arg))
