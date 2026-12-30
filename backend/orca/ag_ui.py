"""Outbound AG-UI RunAgentInput / SSE text profile. No remote tools or redirects."""
import http.client
import json
import os
import stat
import socket
import threading
import time
from urllib.parse import urlsplit
import uuid


class StreamError(ValueError):
    """Only fixed reason codes may cross the receipt boundary."""


def events(response, check):
    remaining = 4 * 1024 * 1024
    data = []
    while remaining > 0:
        check()
        line = response.readline(min(remaining, 262144) + 1)
        check()
        if not line:
            raise StreamError("incomplete_stream")
        remaining -= len(line)
        if remaining < 0 or len(line) > 262144:
            raise StreamError("stream_limit")
        line = line.rstrip(b"\r\n")
        if line.startswith(b"data:"):
            data.append(line[5:].removeprefix(b" "))
        elif not line and data:
            event = json.loads(b"\n".join(data))
            data.clear()
            if not isinstance(event, dict) or not isinstance(event.get("type"), str):
                raise StreamError("invalid_event")
            yield event
    raise StreamError("stream_limit")


def read_text(stream, thread, run):
    started = False
    active = None
    chunks = False
    seen = set()
    parts = []
    for event in stream:
        kind = event["type"]
        if event.get("subagentRunId"):
            raise StreamError("nested_run")
        if kind == "RUN_ERROR":
            raise StreamError("run_error")
        if event.get("threadId", thread) != thread or event.get("runId", run) != run:
            raise StreamError("identity_mismatch")
        if kind in ("RUN_STARTED", "RUN_FINISHED") and not {"threadId", "runId"} <= event.keys():
            raise StreamError("missing_identity")
        if not started:
            if kind != "RUN_STARTED":
                raise StreamError("missing_start")
            started = True
            continue
        if kind == "RUN_FINISHED":
            if event.get("outcome", {"type":"success"}) != {"type":"success"} or "interrupt" in event:
                raise StreamError("interrupted")
            if (active and not chunks) or not "".join(parts).strip():
                raise StreamError("incomplete_message")
            return "".join(parts)
        if kind in ("STEP_STARTED", "STEP_FINISHED", "STATE_SNAPSHOT", "STATE_DELTA",
                    "MESSAGES_SNAPSHOT", "CUSTOM", "RAW", "REASONING_START", "REASONING_END",
                    "REASONING_MESSAGE_START", "REASONING_MESSAGE_CONTENT", "REASONING_MESSAGE_END"):
            continue
        if kind.startswith("TOOL_CALL"):
            raise StreamError("tool_not_authorized")
        mid = event.get("messageId")
        chunk = kind == "TEXT_MESSAGE_CHUNK"
        if event.get("role", "assistant") != "assistant":
            raise StreamError("invalid_role")
        if kind == "TEXT_MESSAGE_START" or (chunk and mid and mid != active):
            if (active and not chunks) or not isinstance(mid, str) or not mid or mid in seen:
                raise StreamError("invalid_start")
            if seen:
                parts.append("\n")
            seen.add(mid)
            active, chunks = mid, chunk
            if not chunk:
                continue
        if not active or (mid != active and not (chunk and mid is None)):
            raise StreamError("invalid_message")
        if kind == "TEXT_MESSAGE_END":
            active, chunks = None, False
        elif kind in ("TEXT_MESSAGE_CONTENT", "TEXT_MESSAGE_CHUNK"):
            delta = event.get("delta")
            if not isinstance(delta, str):
                raise StreamError("invalid_delta")
            parts.append(delta)
        else:
            raise StreamError("unsupported_event")
    raise StreamError("incomplete_stream")


def host_route(source, model, effort):
    """The host opts a specific existing member into a compatible HTTP endpoint."""
    path = os.environ["CONSOLE_AG_UI_ROUTES_FILE"]
    if not os.path.isabs(path):
        raise ValueError("absolute route file required")
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, "rb") as handle:
        info = os.fstat(fd)
        if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid()
                or info.st_mode & 0o077 or info.st_size > 262144):
            raise ValueError("private routes required")
        route = json.load(handle)[source["id"]]
    choices = route if isinstance(route, list) else [route]
    matches = [r for r in choices if isinstance(r, dict) and r.get("model") == model
               and r.get("funding") == source["funding"] and r.get("effort", "default") == effort
               and r.get("adapter", "ag-ui") == source["adapter"]
               and r.get("quotaPool", source["quotaPool"] if source["adapter"] == "ag-ui" else None) == source["quotaPool"]]
    if len(matches) != 1:
        raise ValueError("missing or ambiguous route")
    return matches[0]


def can_review(source):
    if source["adapter"] != "ag-ui":
        return True
    try:
        return host_route(source, next(iter(source["models"])), "default").get("reportsModel") is True
    except (OSError, KeyError, ValueError, TypeError, RecursionError):
        return False


class Client:
    def __init__(self, source, model=None, effort="default"):
        self.model = model or next(iter(source["models"]))
        route = host_route(source, self.model, effort)
        self.reports_model = route.get("reportsModel") is True
        self.model_confirmed = False
        url = urlsplit(route["url"])
        if (not url.hostname or url.username is not None or url.password is not None
                or url.fragment or url.query or url.path.startswith("//")):
            raise ValueError("invalid endpoint")
        if url.scheme == "https":
            transport = http.client.HTTPSConnection
        elif url.scheme == "http" and url.hostname in ("127.0.0.1", "::1"):
            transport = http.client.HTTPConnection
        else:
            raise ValueError("HTTPS required")
        # A bounded, single-machine inference route can have a cold CPU model.
        # Its idle watchdog and cancellation remain the same as any other route.
        self.local_cpu = (url.scheme=="http" and url.hostname=="127.0.0.1" and
                          source.get("quotaPool")=="local-cpu" and source.get("funding")=="free" and
                          route.get("localCompute") is True and self.reports_model)
        self.conn = transport(url.hostname, url.port, timeout=15)
        self.path = url.path or "/"
        self.headers = {"Accept":"text/event-stream", "Content-Type":"application/json"}
        if "token" in route:
            token = route["token"]
            if not isinstance(token, str) or not token or not token.isascii() or not token.isprintable():
                raise ValueError("invalid credential")
            self.headers["Authorization"] = "Bearer " + token
        self.sid, self.run = str(uuid.uuid4()), str(uuid.uuid4())
        self.permission_requests = 0
        self.text_parts = []
        self.cancel_check = None

    def close(self):
        self.conn.close()

    def checked_events(self, response, check):
        for event in events(response, check):
            if event["type"] == "RUN_STARTED":
                metadata = event.get("metadata")
                name = metadata.get("model") if isinstance(metadata, dict) else None
                if (self.reports_model or name is not None) and name != self.model:
                    raise StreamError("model_identity_mismatch")
                self.model_confirmed = self.reports_model and name == self.model
            yield event

    def send(self, prompt, timeout):
        deadline = time.monotonic() + timeout
        def check():
            if self.cancel_check and self.cancel_check():
                self.cancel_requested = True
                raise StreamError("local_cancel")
            if time.monotonic() >= deadline:
                raise StreamError("deadline")
        payload = dict(threadId=self.sid, runId=self.run, state={}, tools=[], context=[],
                       forwardedProps={}, messages=[dict(id=str(uuid.uuid4()), role="user", content=prompt)])
        sock = self.conn.sock
        def abort():
            try:
                sock.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
        timer = threading.Timer(timeout, abort)
        timer.daemon = True
        timer.start()
        try:
            check()
            self.conn.request("POST", self.path, json.dumps(payload).encode(), self.headers)
            with self.conn.getresponse() as response:
                if response.status == 429:
                    delay = response.getheader("Retry-After", "")
                    seconds = int(delay) if len(delay) <= 8 and delay.isascii() and delay.isdecimal() else None
                    self.failure = "provider_quota"
                    return {"error":{"code":429, "data":{"retryAfterSeconds":seconds}}}
                if response.status != 200 or response.headers.get_content_type() != "text/event-stream":
                    raise StreamError("http_or_media_error")
                self.text_parts.append(read_text(self.checked_events(response, check), self.sid, self.run))
            return {"result":{"stopReason":"end_turn"}}
        except StreamError as error:
            self.failure = str(error)
        except (OSError, ValueError, RecursionError, http.client.HTTPException):
            self.failure = "transport_or_decode_error"
        finally:
            timer.cancel()
        return {"error":{"message":"AG-UI response requires review"}}
