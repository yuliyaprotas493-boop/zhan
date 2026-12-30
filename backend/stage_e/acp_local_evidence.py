"""Verify internal consistency of one selected result. No accounts, network or signing."""
from datetime import datetime
import json
import re

from .acp_local_provider import MODEL, OUTPUT, ROUTE, _answer, assets, checksum, engine, require, validate_question
from .acp_local_session import AGENT, PIN


def _count(value):
    return type(value) is int and 0<=value<2**53


def _hash(value):
    return isinstance(value,str) and re.fullmatch("[0-9a-f]{64}",value)


def _strict_match(left,right):
    # True and 1 compare equal in Python, but not in a metering receipt.
    return json.dumps(left,sort_keys=True,allow_nan=False)==json.dumps(right,sort_keys=True,allow_nan=False)


def _session_bounds(row,qwen,mode):
    updates=row["updates"]
    require(type(updates) is list and all(type(kind) is str for kind in updates)
            and not {"tool_call","tool_call_update"}.intersection(updates))
    # Early OpenCode handshake and refusal receipts predate deadline recording.
    if qwen or mode=="prompt" or "seconds" in row:
        require(_count(row.get("seconds")) and 1<=row["seconds"]<=780)
        if mode=="prompt":
            require(_count(row["promptStartedMs"]) and row["promptStartedMs"]<1000*row["seconds"])


def verify(receipt,export,question=None):
    """Compare unmodified private bytes, public projection, native stages and engine counters."""
    require(set(export)=={"generatedAt","providers"} and datetime.fromisoformat(export["generatedAt"]).tzinfo)
    public,=export["providers"]
    local=receipt["local"]
    mode=local["mode"]
    from . import acp_qwen
    qwen=receipt["provider"]=="qwen-code"
    agent,route,pin=(acp_qwen.AGENT,acp_qwen.ROUTE,acp_qwen.PIN) if qwen else (AGENT,ROUTE,PIN)
    require(receipt["agentSha256"]==pin and (qwen or receipt["provider"]=="opencode")
            and mode in ("check","denied","prompt") and type(receipt["ok"]) is bool
            and _count(receipt["permissionRequests"]) and _count(receipt["elapsedMs"]))
    if mode!="check":
        validate_question(receipt["question"])
    if question is not None:
        require(mode!="check" and question==receipt["question"])
    evidence=receipt["providerEvidence"]
    generated=evidence.get("generation",{})
    reply=receipt["reply"]
    calls,requests=local["calls"],local["requests"]
    require(_count(calls) and _count(requests) and calls<=int(mode=="prompt") and calls<=requests)
    if generated:
        usage=generated["counts"]
        require(calls==1 and _count(generated["elapsedMs"]) and _hash(generated["request"])
                and generated["elapsedMs"]<=receipt["elapsedMs"] and generated["engine"]==assets.FINGERPRINT and set(usage)=={"prompt","completion","total"}
                and all(map(_count,usage.values())) and 0<usage["prompt"]<=engine.CONTEXT-OUTPUT
                and usage["completion"]<=OUTPUT and usage["total"]==usage["prompt"]+usage["completion"])
    if reply is not None:
        require(type(reply) is str and reply and _count(receipt["firstChunkMs"])
                and receipt["firstChunkMs"]<=receipt["elapsedMs"])
    expected=dict(schema="zhan-acp-local/v1",mode=mode,model=MODEL,network="loopback",
                  requests=requests,calls=calls,limit=int(mode=="prompt"),maxOutput=OUTPUT,
                  firstChunkMs=receipt["firstChunkMs"],elapsedMs=receipt["elapsedMs"],
                  inferenceMs=generated.get("elapsedMs"),usage=generated.get("counts"),error=receipt["error"],
                  requestDigest=checksum(receipt["question"]) if mode!="check" else None,
                  replyDigest=checksum(reply) if reply else None)
    fields=("provider","stage","agent","protocolVersion","permissionRequests","stopReason","ok","local")
    require(_strict_match(local,expected) and _strict_match(public,{k:receipt[k] for k in fields if k in receipt}))
    if receipt["ok"] or (mode=="denied" and receipt["error"]=="budget_denied"):
        # Do not let the private verifier accept metrics rejected by the public importer.
        from .channel_lines import _local_acp
        _local_acp(public)
        _session_bounds(receipt,qwen,mode)
        require(receipt["agent"]==agent and _count(receipt["protocolVersion"]) and receipt["protocolVersion"]==1
                and _count(receipt["exit"]) and _hash(receipt["sessionDigest"])
                and receipt["exit"]==0 and receipt["permissionRequests"]==0 and receipt["currentModel"]==route)
        stages=receipt["stages"]
        methods=["initialize","session/new","session/set_config_option"]
        if mode!="check":
            methods.append("session/prompt")
            if qwen:
                require(evidence["systemBytes"]==len(acp_qwen.SYSTEM.encode()) and
                        evidence["systemDigest"]==checksum(acp_qwen.SYSTEM) and
                        len(evidence["contextDigests"])==2 and all(map(_hash,evidence["contextDigests"])))
            require(_hash(evidence["bodyDigest"]) and _hash(evidence["systemDigest"]) and requests==1
                    and _count(evidence["systemBytes"]) and _count(evidence["bodyBytes"])
                    and 0<evidence["systemBytes"]<evidence["bodyBytes"]<=32768
                    and _count(receipt["promptStartedMs"]) and
                    stages[-2]["elapsedMs"]<=receipt["promptStartedMs"]<=stages[-1]["elapsedMs"])
        times=[s["elapsedMs"] for s in stages]+[receipt["elapsedMs"]]
        require([s["method"] for s in stages]==methods and all(map(_count,times)) and sorted(times)==times)
        if mode=="prompt":
            require(receipt["stage"]=="done" and receipt["stopReason"]=="end_turn" and receipt["error"] is None
                    and "agent_message_chunk" in receipt["updates"]
                    and calls==1 and reply and reply==evidence["answer"] and evidence["finishReason"]=="stop"
                    and _answer(generated)==(reply,"stop")
                    and receipt["promptStartedMs"]+generated["elapsedMs"]-1<=receipt["firstChunkMs"]<=stages[-1]["elapsedMs"])
        else:
            require(not calls and not generated and reply is None and receipt["stopReason"] is None
                    and receipt["firstChunkMs"] is None)
            if mode=="denied":
                require(not receipt["ok"] and receipt["stage"]=="session/prompt" and receipt["code"]==-32603)
            else:
                require(receipt["stage"]=="done-no-prompt" and receipt["error"] is None and not requests)
    return public
