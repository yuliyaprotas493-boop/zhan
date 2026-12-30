"""Reconcile closed local Orca invocations with their original resource receipts.

Only the selected private ledgers are read. No prompts, output, account data,
invocation IDs, prices or paths belong in the public historical projection.
"""
from hashlib import sha256
import json
import os
from pathlib import Path
import re
from tempfile import TemporaryDirectory
from uuid import UUID

from channels.goal_contract import digest
from orca import cost_ledger
from .legacy_source import _document
from .offline_assets import MODEL_NAMES
from .offline_inference import CONTEXT
from .orca_evidence import _ACTIONS
from .orca_local_goal import _private, _read, _stamp, require


NAME="cost-live.json"
_HEX="[0-9a-f]{64}"


def _meter(path):
    before=_stamp(path)
    require(0<before[2]<=65536)
    with os.fdopen(os.open(path,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK),"rb") as stream:
        raw=stream.read(65537)
    require(len(raw)==before[2] and before==_stamp(path) and raw.endswith(b"\n"))
    lines=raw[:-1].split(b"\n")
    require(2<=len(lines)<=16 and len(lines)%2==0)
    events={}
    for head,tail in zip(lines[::2],lines[1::2],strict=True):
        start,end=_document(head),_document(tail)
        key,role=start["invocation"],start["role"]
        prefix={"author":"task","review":"review"}[role]
        require(key not in events and re.fullmatch(prefix+"-v3-[0-9a-f]{24}-"+_HEX,key)
                and re.fullmatch(_HEX,start["request"]) and start["engine"] in MODEL_NAMES
                and start["state"]=="reserved" and end["state"]=="generated"
                and set(start) in ({"invocation","role","engine","request","state"},
                                   {"invocation","role","engine","request","state","arithmetic"})
                and set(end)==set(start)|{"counts","elapsedMs","outputDigest"}
                and all(end[k]==start[k] for k in start if k!="state")
                and re.fullmatch(_HEX,end["outputDigest"]) and type(end["elapsedMs"]) is int
                and 0<end["elapsedMs"]<=174000)
        counts=end["counts"]
        require(set(counts)=={"prompt","completion","total"} and all(type(v) is int and v>0 for v in counts.values())
                and counts["prompt"]<=CONTEXT-128 and counts["completion"]<=128
                and counts["prompt"]+counts["completion"]==counts["total"])
        events[key]=end
    return events


def _claims(doc):
    """Keep earlier returned attempts. An accepted replacement never erases their consumption."""
    tasks=doc["tasks"]
    task,=(r for r in tasks.values() if "textExecution" in r)
    goal=tasks[task["root"]]["goalContract"]
    step,=goal["contract"]["steps"]
    author=step["seat"]
    require(len(tasks)==2 and goal["stepIds"]=={step["key"]:task["id"]}
            and author==task["owner"] and step["action"] in _ACTIONS[author]
            and goal["contract"].get("allowSubscription",False) is False and goal["digest"]==digest(goal["contract"]))
    runs=[prior["execution"] for prior in task.get("textAttemptHistory",[])]+[task["textExecution"]]
    require(1<=len(runs)<=4 and type(goal["dispatchCount"]) is int and goal["dispatchCount"]==len(runs))
    for run in runs:
        require(run["seat"]==author and run["action"]==step["action"] and run["allowSubscription"] is False)
        yield "author",run,run["receiptDigest"],run["outputDigest"],run.get("autoReview",{}).get("authorModel")
        if "autoReview" not in run:
            continue
        mark=run["autoReview"]
        review=run["review"]
        proof=review["modelEvidence"]
        require(review["method"]=="model" and mark["status"]=="recorded" and mark["action"]=="review"
                and mark["reviewer"]==review["reviewer"]=="menxia.1" and author!="menxia.1"
                and mark["authorInvocation"]==run["invocation"] and proof["invocation"]==mark["invocation"]
                and mark["outputDigest"]==review["outputDigest"]==run["outputDigest"]
                and proof["authorModel"]==mark["authorModel"]
                and proof["actualModel"]["model"]!=proof["authorModel"]["model"])
        yield "review",mark,proof["receiptDigest"],proof["reportDigest"],proof["actualModel"]


def _row(event,claim,receipt):
    role,marker,bound,output,identity=claim
    seat=marker["seat" if role=="author" else "reviewer"]
    engine=event["engine"]
    attempt,=receipt["attempts"]
    require(event["role"]==role and marker["invocation"]==event["invocation"]==receipt["invocation"]
            and digest(receipt)==bound and seat==receipt["seat"] and marker["action"]==receipt["action"]
            and marker["dispatchGeneration"]==receipt["dispatchGeneration"] and receipt["state"]=="completed"
            and sha256(receipt["output"].encode()).hexdigest()==output==event["outputDigest"]
            and attempt["modelVerified"] is True and attempt["model"]==MODEL_NAMES[engine]
            and attempt["sourceId"]=="local-"+engine[:24] and attempt["platform"]=="AG-UI"
            and attempt["protocol"]=="ag-ui" and attempt["quotaPool"]=="local-cpu"
            and attempt["state"]=="response_received" and attempt["stopReason"]=="end_turn"
            and type(attempt["elapsedMs"]) is int and attempt["elapsedMs"]>=event["elapsedMs"])
    if identity is not None:
        require(identity=={k:attempt[k] for k in ("sourceId","platform","model","sessionId","effort")})
    if role=="author":
        require(marker["receiptFingerprint"]==receipt["fingerprint"] and "arithmetic" not in event)
    elif "arithmetic" in event:
        require(event["arithmetic"]["outputDigest"]==marker["outputDigest"])
    measured=event["counts"]
    tokens=dict(input=measured["prompt"],output=measured["completion"],total=measured["total"])
    return dict(kind="local-generation",countInTotals=True,who=seat,model=attempt["model"],tokens=tokens)


def _selected(root,stamps,seen):
    folder=root/"resource-receipts"
    paths=(root/"local-usage.jsonl",root/"channel-tasks.json")
    for directory in (root,folder):
        stamps[directory]=(_private,_private(directory))
    for path in paths:
        stamps[path]=(_stamp,_stamp(path))
    events=_meter(paths[0])
    expected={key+".json" for key in events}
    require(all(p.name in expected for p in folder.glob("*.json")))
    for claim in _claims(_read(paths[1])):
        key=claim[1]["invocation"]
        event=events.pop(key)  # unrestricted ledger strings never become file paths
        path=folder/(key+".json")
        stamps[path]=(_stamp,_stamp(path))
        receipt=_read(path)
        row=_row(event,claim,receipt)
        run=receipt["attempts"][0]["runId"]
        require(str(UUID(run,version=4))==run and run not in seen and key not in seen)
        seen.update((key,run))
        yield row
    require(not events)


def _summary(rows):
    # Use the original pure reader on a private, minimized transient ledger.
    # cost_ledger.summary fills unobserved charge fields with zeros. Omit those.
    with TemporaryDirectory(prefix="orca-usage-") as tmp:
        path=Path(tmp)/"cost-ledger.jsonl"
        with path.open("x",encoding="utf-8") as stream:
            for row in rows:
                stream.write(json.dumps(row,ensure_ascii=False)+"\n")
        source=cost_ledger.summary(path)
    require(source["schema"]=="token-account/v1" and source["badRows"]==source["observationRows"]==0
            and source["countedRows"]==len(rows)>0 and source["amount"]["sourceCostUsdRows"]==0)
    keys=("input","output","total")
    totals={k:source["totals"][k] for k in keys}
    require(all(totals[k]==sum(item["tokens"][k] for item in rows) for k in keys))
    groups=[{k:item[k] for k in ("who","model","rows",*keys)} for item in source["byWhoModel"]]
    return dict(schema=source["schema"],countedRows=len(rows),totals=totals,byWhoModel=groups)


def projection(roots):
    """Require complete claims and generation pairs across every selected private ledger."""
    require(1<=len(roots)<=32 and len(roots)==len(set(roots)))
    stamps,seen={},set()
    rows=[row for root in roots for row in _selected(root,stamps,seen)]
    account=_summary(rows)
    for path,(inspect,before) in stamps.items():
        require(before==inspect(path))
    # Input events have no timestamp. Do not manufacture a fresh collection time.
    return dict(stale=True,tokenAccount=account)
