"""One bounded OpenAI-compatible stream for OpenCode inside a fresh network namespace."""
from hashlib import sha256
from hmac import compare_digest
from http.server import BaseHTTPRequestHandler, HTTPServer
import json
from pathlib import Path
from secrets import token_hex
import socket
from threading import Event
from time import monotonic, time

from . import offline_assets as assets, offline_inference as engine

MODEL=assets.MODEL_NAMES[assets.FINGERPRINT]
ROUTE="zhan/"+MODEL
ROOT=Path("/weights")
# Both launchers mount an empty tmpfs here. Never bind an operator's home.
HOME_MOUNT="/home"
WORK=str(Path(HOME_MOUNT)/"work")
OUTPUT=64


def require(ok):
    if not ok:
        raise ValueError("ACP local check failed")


def checksum(text):
    return sha256(text.encode()).hexdigest()


def validate_question(text):
    # Do not trim, normalize, escape or template the supplied question.
    require(isinstance(text,str) and 1<=len(text)<=80 and len(text.encode())<=256
            and text.strip()==text and text.isprintable() and any("一"<=c<="龥" for c in text)
            and not any(c in text for c in "<>|/@\\"))
    return text


def config(port,nonce):
    route=dict(npm="@ai-sdk/openai-compatible",name="Zhan offline",
               options=dict(baseURL=f"http://127.0.0.1:{port}/v1",apiKey=nonce,timeout=810000),
               models={MODEL:dict(name=MODEL,limit=dict(context=engine.CONTEXT,output=OUTPUT),
                                  tool_call=False,reasoning=False)})
    return dict(model=ROUTE,small_model=ROUTE,enabled_providers=["zhan"],provider={"zhan":route},
                permission={"*":"deny"},share="disabled",autoupdate=False,compaction=dict(auto=False),
                agent=dict(title=dict(disable=True),summary=dict(disable=True)))


def _messages(raw,question,*,evidence=None):
    # A rejection may identify the failing check, never the client payload.
    checks={} if evidence is None else evidence
    checks["rejectedAt"]="json"
    data=json.loads(raw.decode(),object_pairs_hook=engine._unique)
    checks["rejectedAt"]="fields"
    require(type(data) is dict and set(data)=={"model","max_tokens","messages","stream","stream_options"}
            and data["model"]==MODEL and type(data["max_tokens"]) is int and data["max_tokens"]==OUTPUT
            and data["stream"] is True and data["stream_options"]=={"include_usage":True}
            and data["stream_options"]["include_usage"] is True and type(data["messages"]) is list)
    checks["rejectedAt"]="messages"
    system,user=data["messages"]
    checks["rejectedAt"]="system"
    require(type(system) is dict and set(system)=={"role","content"} and system["role"]=="system"
            and type(system["content"]) is str and 0<len(system["content"].encode())<=12000
            and engine._role(system["content"])==system["content"])
    checks["rejectedAt"]="quoted_question" if user==dict(role="user",content='"'+question+'"') else "question"
    require(user==dict(role="user",content=validate_question(question)))
    del checks["rejectedAt"]
    return system["content"]


def _answer(result):
    text=result["raw"]
    require(result["engine"]==assets.FINGERPRINT and "\ufffd" not in text and "\0" not in text)
    # Only remove llama-completion's EOS decoration. Keep the raw engine stream separately.
    answer,marker,suffix=text.partition("[end of text]")
    require(answer.strip() and not suffix.strip())
    ended=bool(marker) or result["counts"]["completion"]<OUTPUT
    return answer, "stop" if ended else "length"


class Provider(HTTPServer):
    def __init__(self,mode,question,threads):
        require(mode in ("check","denied","prompt") and type(threads) is int and threads in (1,2,4))
        require([name for _,name in socket.if_nameindex()]==["lo"])
        self.nonce=token_hex(32)
        self.qwen=False
        self.question=validate_question(question)
        self.active=Event()
        self.threads=threads
        self.deadline=0
        self.evidence={}
        self.error=None
        self.calls=self.requests=0
        self.limit=int(mode=="prompt")
        super().__init__(("127.0.0.1",0),_Handler)

    def handle_error(self,*args):
        self.error=self.error or "provider_error"


class _Handler(BaseHTTPRequestHandler):
    protocol_version="HTTP/1.1"

    def log_message(self,*args):
        pass

    def setup(self):
        super().setup()
        self.connection.settimeout(5)

    def _frame(self,payload):
        self.wfile.write(f"{len(payload):x}\r\n".encode()+payload+b"\r\n")
        self.wfile.flush()

    def _live(self):
        if monotonic()>=self.server.deadline:
            self.server.error="engine_timeout"
            return False
        if not self.server.active.is_set() or self.server.error:
            return False
        if monotonic()-self.last>5:
            self._frame(b": waiting\n\n")
            self.last=monotonic()
        return True

    def _event(self,choices,**extra):
        data=dict(self.meta,choices=choices,**extra)
        self._frame(b"data: "+json.dumps(data,ensure_ascii=False).encode()+b"\n\n")

    def _complete(self,system,reminders=()):
        s=self.server
        self.send_response(200)
        self.send_header("Content-Type","text/event-stream")
        self.send_header("Transfer-Encoding","chunked")
        self.send_header("Connection","close")
        self.end_headers()
        self.last=monotonic()
        self._frame(b": waiting\n\n")
        s.calls+=1
        result=engine._generate_acp_text(ROOT,system,s.question,current=self._live,threads=s.threads,reminders=reminders)
        s.evidence["generation"]=result
        answer,reason=_answer(result)
        s.evidence.update(answer=answer,finishReason=reason)
        require(self._live())
        counts=result["counts"]
        self.meta=dict(id="chatcmpl-"+token_hex(10),model=MODEL,created=int(time()),object="chat.completion.chunk")
        self._event([dict(index=0,delta=dict(role="assistant",content=answer),finish_reason=None)])
        self._event([dict(index=0,delta={},finish_reason=reason)])
        self._event([],usage=dict(prompt_tokens=counts["prompt"],completion_tokens=counts["completion"],
                                  total_tokens=counts["total"]))
        self._frame(b"data: [DONE]\n\n")
        self.wfile.write(b"0\r\n\r\n")
        self.wfile.flush()

    def do_POST(self):
        s=self.server
        self.close_connection=True
        s.requests+=1
        checks={"rejectedAt":"headers"}
        try:
            require(s.active.is_set() and s.requests==1 and not s.error and not s.calls
                    and self.path=="/v1/chat/completions" and self.client_address[0]=="127.0.0.1"
                    and self.headers.get_all("Host")==[f"127.0.0.1:{s.server_port}"]
                    and len(self.headers.get_all("Authorization",[]))==1
                    and compare_digest(self.headers["Authorization"],"Bearer "+s.nonce)
                    and self.headers.get_content_type()=="application/json"
                    and not self.headers.get_all("Transfer-Encoding")
                    and len(self.headers.get_all("Content-Length",[]))==1)
            length=int(self.headers["Content-Length"])
            require(0<length<=32768)
            payload=self.rfile.read(length)
            require(len(payload)==length)
            reminders=()
            if s.qwen:
                from .acp_qwen import messages
                checks["rejectedAt"]="qwen_messages"
                system,reminders=messages(payload,s.question)
                s.evidence["contextDigests"]=[checksum(v) for v in reminders]
            else:
                system=_messages(payload,s.question,evidence=checks)
            s.evidence.update(systemDigest=checksum(system),systemBytes=len(system.encode()),
                              bodyDigest=sha256(payload).hexdigest(),bodyBytes=length)
        except (OSError,ValueError,TypeError,KeyError,RecursionError):
            if not s.evidence:
                s.evidence.update(checks)
            s.error=s.error or "request_refused"
            self.send_error(400)
            return
        if s.calls>=s.limit:
            s.error="budget_denied"
            self.send_error(403)
            return
        try:
            self._complete(system,reminders)
        except engine.InferenceStopped as exc:
            s.error=s.error or "engine_"+exc.reason.name.lower()
        except (OSError,RuntimeError,KeyError,TypeError,ValueError):
            s.error="engine_error"
