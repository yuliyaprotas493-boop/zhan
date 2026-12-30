"""Isolated, one-shot CrewVela OpenCode CLI. No bridge, queues or provider credentials."""
from datetime import datetime
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import shutil
from threading import Thread
from time import monotonic

from .acp_local_provider import MODEL, OUTPUT, ROOT, ROUTE, Provider, _answer, assets, checksum, config, require, validate_question
from .acp_local_session import AGENT, OPEN_CODE, PIN, isolated

MEMBER="opencode-free"  # The native CLI adapter key, not evidence of any online free plan.
EXPORT="crewvela-results.json"
PROBE="只回复ok两个字母，不要调用任何工具。"


def _question(text,*,historical=False):
    # OpenCode 1.19.6 run wraps a single argument containing spaces in extra
    # quotes. Keep historical failures verifiable, never rewrite a new question.
    require(not validate_question(text).startswith("-") and (historical or not any(c.isspace() for c in text)))
    return text


def _invoke(adapter,question,group):
    if not group:
        return adapter.ask(MEMBER,question,free_model=ROUTE)
    # Native group() has no free_model argument. Check its exact argv before it
    # can run. Only one explicit member, no mentions or alternate candidates.
    require(not adapter.parse_mentions(question) and
            adapter.MEMBERS[MEMBER][2](question)==["opencode","run","--format","json","-m",ROUTE,question])
    batch=adapter.group(question,mode="sequential",members=[MEMBER])
    native,=batch["results"]
    require(batch["mode"]=="sequential" and native["kind"]=="group-sequential")
    return native


def _projection(native,receipt):
    info=receipt["providerEvidence"]
    result=info.get("generation",{})
    ok=(native["ok"] is True and native["dispatchStarted"] is True and type(native["exit"]) is int
        and native["exit"]==0 and receipt["error"] is None and receipt["requests"]==receipt["calls"]==1
        and info.get("finishReason")=="stop" and native["reply"] and native["reply"]==info["answer"].strip())
    local=dict(schema="zhan-crewvela-local/v1",mode=receipt["mode"],network="loopback",
               model=MODEL,version=AGENT["version"],limit=int(receipt["mode"]=="prompt"),maxOutput=OUTPUT,
               requests=receipt["requests"],calls=receipt["calls"],elapsedMs=receipt["elapsedMs"],
               inferenceMs=result.get("elapsedMs"),usage=result.get("counts"),
               error=None if ok else receipt["error"] or "adapter_error",
               requestDigest=checksum(native["message"]),replyDigest=checksum(native["reply"]) if ok else None,
               resultDigest=receipt["resultDigest"])
    return dict(records=[dict(id=checksum(native["id"]),member=MEMBER,ts=native["ts"],ok=bool(ok),
                              dispatchStarted=native["dispatchStarted"],exit=native["exit"],local=local)])


def verify(receipt,export,raw,journal,question=None):
    """Match both original CrewVela files to the HTTP request and actual local CPU evidence."""
    from .legacy_source import _document
    native=_document(raw)
    require(_document(journal)==native and journal==json.dumps(native,ensure_ascii=False).encode()+b"\n"
            and raw==json.dumps(native,ensure_ascii=False,indent=2).encode()
            and sha256(raw).hexdigest()==receipt["resultDigest"]
            and sha256(journal).hexdigest()==receipt["journalDigest"]
            and re.fullmatch("[0-9]{8}-[0-9]{6}-[0-9a-f]{6}",native["id"])
            and datetime.fromisoformat(native["ts"]).tzinfo and receipt["agentSha256"]==PIN
            and native["member"]==MEMBER
            and type(native["ok"]) is bool and type(native["dispatchStarted"]) is bool
            and receipt["mode"] in ("prompt","denied") and type(receipt["calls"]) is int
            and type(receipt["seconds"]) is int and 1<=receipt["seconds"]<=220
            and type(receipt["requests"]) is int and 0<=receipt["calls"]<=receipt["requests"]
            and receipt["calls"]<=int(receipt["mode"]=="prompt")
            and type(receipt["elapsedMs"]) is int and 0<receipt["elapsedMs"]<=300000)
    text=_question(native["message"],historical=True)
    require(question is None or text==question)
    if "groupRoute" in receipt:
        require(receipt["groupRoute"]==ROUTE and receipt["mode"]=="denied" and not receipt["calls"]
                and native["kind"]=="group-sequential" and "model" not in native)
    else:
        require(native["kind"]=="ask" and native["model"]==ROUTE)
    info=receipt["providerEvidence"]
    if "rejectedAt" in info:
        require(receipt["error"]=="request_refused" and not native["ok"] and not receipt["calls"]
                and set(info)=={"rejectedAt"} and info["rejectedAt"] in
                ("headers","json","fields","messages","system","quoted_question","question"))
    if receipt["error"]=="budget_denied" or native["ok"]:
        require(receipt["requests"]==1 and native["dispatchStarted"] and type(native["exit"]) is int
                and type(info["systemBytes"]) is int and type(info["bodyBytes"]) is int
                and 0<info["systemBytes"]<=12000 and info["systemBytes"]<info["bodyBytes"]<=32768 and
                all(re.fullmatch("[a-f0-9]{64}",info[key]) for key in ("bodyDigest","systemDigest")))
    if receipt["error"]=="budget_denied":
        require(not native["ok"] and native["exit"]==1 and native["reply"]=="[error] provider error"
                and receipt["mode"]=="denied" and not receipt["calls"] and
                set(info)=={"bodyDigest","bodyBytes","systemDigest","systemBytes"})
    if "generation" in info:
        result=info["generation"]
        counts=result["counts"]
        require(receipt["calls"]==1 and result["engine"]==assets.FINGERPRINT and
                re.fullmatch("[a-f0-9]{64}",result["request"]) and
                type(result["elapsedMs"]) is int and 0<result["elapsedMs"]<=receipt["elapsedMs"] and
                set(counts)=={"prompt","completion","total"} and all(type(n) is int for n in counts.values())
                and 0<counts["prompt"]<=4096-OUTPUT and 0<=counts["completion"]<=OUTPUT
                and counts["prompt"]+counts["completion"]==counts["total"])
    # JSON comparison must distinguish booleans from integers, including exit codes.
    require(json.dumps(export,sort_keys=True)==json.dumps(_projection(native,receipt),sort_keys=True))
    public,=export["records"]
    if public["ok"]:
        # CrewVela's native extract() strips outer whitespace from the CLI text.
        # Preserve the exact HTTP content and recorded reply as separate evidence.
        require(_answer(info["generation"])==(info["answer"],"stop") and counts["completion"]>0
                and native["reply"]==info["answer"].strip() and native["reply"])
    return public


def run(opts):
    isolated(opts["hostNet"])
    started=monotonic()
    mode=opts["mode"]
    require(mode in ("denied","prompt") and type(opts["seconds"]) is int and 1<=opts["seconds"]<=220)
    group=opts.get("group",False)
    require(type(group) is bool and (not group or mode=="denied" and not ROOT.exists()))
    question=_question(opts.get("question",PROBE))
    folder=Path("/tmp/crewvela")
    require(not folder.exists())
    with Provider(mode,question,opts["threads"]) as server:
        server.deadline=started+opts["seconds"]
        if mode=="prompt":
            require(assets.verify(ROOT)["fingerprint"]==assets.FINGERPRINT)
        os.environ.update(PATH="/bin:/usr/bin",CREWVELA_DATA_DIR=str(folder),OPENCODE_FREE_MODEL=ROUTE,
                          OPENCODE_DISABLE_AUTOUPDATE="true",OPENCODE_DISABLE_MODELS_FETCH="true",
                          OPENCODE_DISABLE_DEFAULT_PLUGINS="true",
                          OPENCODE_CONFIG_CONTENT=json.dumps(config(server.server_port,server.nonce)))
        from crewvela import crewvela_adapter as adapter
        require(shutil.which("opencode",path=adapter.PATH)==str(OPEN_CODE) and adapter.EVID==str(folder))
        worker=Thread(target=server.serve_forever,kwargs=dict(poll_interval=0.05),daemon=True)
        worker.start()
        try:
            server.active.set()
            native=_invoke(adapter,question,group)
        finally:
            server.active.clear()
            server.shutdown()
            worker.join()
        path,=(folder/"results").glob("*.json")
        raw=path.read_bytes()
        journal=(folder/"messages.jsonl").read_bytes()
        require(path.stem==native["id"] and native==json.loads(raw)==json.loads(journal)
                and native["message"]==question and server.nonce.encode() not in raw+journal)
        receipt=dict(mode=mode,agentSha256=PIN,seconds=opts["seconds"],error=server.error,
                     elapsedMs=round((monotonic()-started)*1000),calls=server.calls,requests=server.requests,
                     resultDigest=sha256(raw).hexdigest(),journalDigest=sha256(journal).hexdigest(),
                     providerEvidence=server.evidence)
        if group:
            receipt["groupRoute"]=ROUTE
        return dict(receipt=receipt,export=_projection(native,receipt),result=raw.decode(),journal=journal.decode())
