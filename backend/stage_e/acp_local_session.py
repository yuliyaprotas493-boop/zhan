"""Sandbox entry point. The native Orca client owns framing and rejects permission requests."""
from datetime import datetime, timezone
from hashlib import file_digest
import json
import os
from pathlib import Path
import socket
import sys
from threading import Thread
from time import monotonic

from orca.acp_client import AcpClient, PROMPT_TEXT
from .acp_local_provider import MODEL, ROUTE, OUTPUT, ROOT, Provider, assets, checksum, config, require

OPEN_CODE=Path("/bin/opencode")
PIN="aab0a58cd7fc5a1f17495b76c08e79989d331653d8b63156aca2f6e9e36d1173"
WORK="/home/work"
AGENT=dict(name="OpenCode",version="1.19.6")


def isolated(net,*,qwen=False):
    require(Path.cwd()==Path(WORK) and os.environ.get("HOME")==WORK
            and Path(__file__)==Path("/kit/backend/stage_e/acp_local_session.py")
            and os.stat("/proc/self/ns/net").st_ino!=net
            and [name for _,name in socket.if_nameindex()]==["lo"])
    if not qwen:
        with OPEN_CODE.open("rb") as f:
            require(file_digest(f,"sha256").hexdigest()==PIN)


def _bound(options):
    model,=[o for o in options if o["id"]=="model"]
    return model["currentValue"]==ROUTE and len(model["options"])==1


class _Text(list):
    first=None

    def append(self,part):
        if part and self.first is None:
            self.first=monotonic()
        super().append(part)


def _talk(client,provider,record,mode,started):
    trace=record["stages"]
    def call(method,params,timeout):
        record["stage"]=method
        response=client.call(method,params,timeout)
        trace.append(dict(method=method,elapsedMs=round((monotonic()-started)*1000)))
        if not response:
            record["error"]="transport"
            raise ValueError
        if "error" in response:
            code=response["error"].get("code")
            record["code"]=code if type(code) is int else None
            record["error"]="rpc_error"
            raise ValueError
        require(response["jsonrpc"]=="2.0" and isinstance(response["result"],dict))
        return response["result"]

    hello=call("initialize",dict(protocolVersion=1,clientCapabilities=dict(
               fs=dict(readTextFile=False,writeTextFile=False),terminal=False),
               clientInfo=dict(name="console-acp-client",version="1.0")),30)
    agent,route,bound=AGENT,ROUTE,_bound
    if provider.qwen:
        from . import acp_qwen
        agent,route,bound=acp_qwen.AGENT,acp_qwen.ROUTE,acp_qwen.bound
    require(hello.get("agentInfo")==agent and hello["protocolVersion"]==1)
    record.update(agent=agent,protocolVersion=1)
    new=call("session/new",dict(cwd=WORK,mcpServers=[]),60)
    sid=new["sessionId"]
    require(isinstance(sid,str) and 0<len(sid)<256 and bound(new["configOptions"]))
    if provider.qwen:
        require(new["models"]["currentModelId"]==route)
    record["sessionDigest"]=checksum(sid)
    client.bound_session_id=sid
    selected=call("session/set_config_option",dict(sessionId=sid,configId="model",value=route),30)
    require(bound(selected["configOptions"]) and not (client.permission_requests or client.text_parts))
    client.config_guard=bound
    record["currentModel"]=route
    if mode=="check":
        record.update(ok=True,stage="done-no-prompt")
        return
    client.text_parts=_Text()
    record["promptStartedMs"]=round((monotonic()-started)*1000)
    provider.active.set()
    try:
        answer=call("session/prompt",dict(sessionId=sid,prompt=[dict(type="text",text=provider.question)]),820)
    finally:
        provider.active.clear()
    stop=answer.get("stopReason")
    require(stop in ("end_turn","max_tokens","max_turn_requests","refusal","cancelled"))
    record["stopReason"]=stop
    require(stop=="end_turn" and not client.config_violation and not client.permission_requests
            and "agent_message_chunk" in client.updates and not {"tool_call","tool_call_update"} & set(client.updates)
            and provider.evidence.get("finishReason")=="stop" and provider.calls==provider.requests==1
            and "".join(client.text_parts)==provider.evidence["answer"] and not provider.error)
    record.update(ok=True,stage="done")


def run(opts):
    qwen=opts.get("qwen") is True
    isolated(opts["hostNet"],qwen=qwen)
    started=monotonic()
    mode=opts["mode"]
    question=opts.get("question",PROMPT_TEXT)
    row=dict(provider="opencode",stage="spawn",ok=False,stopReason=None,permissionRequests=0,
             question=question,stages=[],error=None,reply=None,firstChunkMs=None)
    pin=PIN
    with Provider(mode,question,opts["threads"]) as server:
        if qwen:
            from . import acp_qwen
            pin=acp_qwen.PIN
            row["provider"]="qwen-code"
            server.qwen=True
        require(type(opts["seconds"]) is int and 1<=opts["seconds"]<=780)
        server.deadline=started+opts["seconds"]
        row["seconds"]=opts["seconds"]
        worker=Thread(target=server.serve_forever,kwargs=dict(poll_interval=0.05),daemon=True)
        worker.start()
        client=None
        try:
            if mode=="prompt":
                require(assets.verify(ROOT)["fingerprint"]==assets.FINGERPRINT)
            if qwen:
                command,env=acp_qwen.launch(server)
            else:
                command=[str(OPEN_CODE),"acp"]
                env=dict(OPENCODE_DISABLE_AUTOUPDATE="true",OPENCODE_DISABLE_MODELS_FETCH="true",
                         OPENCODE_DISABLE_DEFAULT_PLUGINS="true",
                         OPENCODE_CONFIG_CONTENT=json.dumps(config(server.server_port,server.nonce)))
            client=AcpClient(command,env,cwd=WORK)
            _talk(client,server,row,mode,started)
        except (OSError,KeyError,AttributeError,TypeError,ValueError,RuntimeError):
            row["error"]=row["error"] or "protocol_check"
        finally:
            server.active.clear()
            if client:
                client.close()
                row.update(permissionRequests=client.permission_requests,updates=client.updates,
                           exit=client.p.returncode,reply="".join(client.text_parts) or None)
                if getattr(client.text_parts,"first",None) is not None:
                    row["firstChunkMs"]=round((client.text_parts.first-started)*1000)
                if client.p.returncode:
                    row["error"]=row["error"] or "agent_exit"
            server.shutdown()
            worker.join()
        row["elapsedMs"]=round((monotonic()-started)*1000)
        row["error"]=server.error or row["error"]
        if row["error"] or server.calls>server.limit or row["permissionRequests"]:
            row["ok"]=False
        info=server.evidence.get("generation",{})
        public={k:row[k] for k in ("provider","stage","agent","protocolVersion","permissionRequests",
                                    "stopReason","ok") if k in row}
        public["local"]=dict(schema="zhan-acp-local/v1",mode=mode,model=MODEL,network="loopback",
                             requests=server.requests,calls=server.calls,limit=server.limit,maxOutput=OUTPUT,
                             firstChunkMs=row["firstChunkMs"],elapsedMs=row["elapsedMs"],
                             inferenceMs=info.get("elapsedMs"),usage=info.get("counts"),error=row["error"],
                             requestDigest=checksum(question) if mode!="check" else None,
                             replyDigest=checksum(row["reply"]) if row["reply"] else None)
        row.update(local=public["local"],providerEvidence=server.evidence,agentSha256=pin)
        exported=dict(generatedAt=datetime.now(timezone.utc).isoformat(),providers=[public])
        return dict(receipt=row,export=exported)
