"""Pinned, one-shot CPU inference. The caller owns authorization, reservation and settlement."""
from enum import Enum
import json
import os
from pathlib import Path
import re
import signal
import subprocess
from tempfile import TemporaryDirectory
from time import monotonic

from batch2_protocol import digest
from .offline_assets import FINGERPRINT, CODER_FINGERPRINT, verify

CONTEXT = 4096
REVIEW_CONTEXTS = (8192,12288,16384)
MAX_OUTPUT = 768
TIMEOUT = 780


def timeout_seconds(context):
    """Wall clock limit of one authorized inference, excluding setup and reaping."""
    if type(context) is not int or context not in (CONTEXT, *REVIEW_CONTEXTS):
        raise ValueError("invalid local context")
    return TIMEOUT * (context // CONTEXT)


class StopReason(Enum):
    TIMEOUT = "本机推理已超时"
    AUTHORITY = "无法继续确认审阅依据或权限"
    PROCESS = "本机推理进程失败"
    OUTPUT = "本机推理输出或引擎校验未通过"
    ACCOUNTING = "本机推理计量无法核实"


class InferenceStopped(RuntimeError):
    def __init__(self, reason: StopReason):
        self.reason = StopReason(reason)
        super().__init__(self.reason.name)


def _encode(value):
    return json.dumps(value, ensure_ascii=False, allow_nan=False, separators=(",", ":"))


def _role(text):
    if not isinstance(text, str) or not text.strip() or "\x00" in text:
        raise ValueError("invalid prompt")
    return text.replace("<|", "＜|").replace("|>", "|＞")


def request(system, user, schema, max_tokens, *, engine=FINGERPRINT):
    if (not isinstance(schema, dict) or schema.get("type") != "object"
            or type(max_tokens) is not int or not 1 <= max_tokens <= MAX_OUTPUT):
        raise ValueError("invalid structured generation")
    prompt = ("<|im_start|>system\n" + _role(system) + "<|im_end|>\n<|im_start|>user\n"
              + _role(user) + "<|im_end|>\n<|im_start|>assistant\n")
    if engine == FINGERPRINT:
        prompt += "<think>\n\n</think>\n\n"
        template = "chatml-local-v1"
    elif engine == CODER_FINGERPRINT:
        template = "chatml-coder-v1"
    else:
        raise ValueError("unknown local engine")
    if len(prompt.encode()) > 24576 or len(_encode(schema).encode()) > 32768 or "$ref" in _encode(schema):
        raise ValueError("oversize or external schema")
    return dict(prompt=prompt, schema=schema, tokens=max_tokens, context=CONTEXT, format=template)


def _unique(items):
    obj = dict(items)
    if len(obj) != len(items):
        raise ValueError("ambiguous model output")
    return obj


def profile(log):
    return _profile(log,CONTEXT)


def _profile(log,context):
    def count(label):
        matches = re.findall(r"common_perf_print:\s+" + label + r" time\s*=\s*[\d.]+ ms\s*/\s*(\d+) (?:tokens|runs)", log)
        return int(matches[0]) if len(matches) == 1 else None
    total, prompt = count("total"), count("prompt eval")
    if total is None or prompt is None or not 0 < prompt <= total <= context:
        raise RuntimeError("incomplete local inference accounting")
    return dict(prompt=prompt, completion=total-prompt, total=total)


def decode(raw):
    # llama-completion decorates EOS in simple I/O mode. Reject partial text or other suffixes.
    data, end = json.JSONDecoder(object_pairs_hook=_unique).raw_decode(raw.lstrip())
    if not isinstance(data, dict) or raw.lstrip()[end:].strip() not in ("", "[end of text]"):
        raise ValueError("incomplete local answer")
    digest(data)
    return data


def generate(root, req, *, current, threads=4):
    """Run exactly once. Expiry, shutdown or lost authority kills the process without retry."""
    return _generate(root,req,current,CONTEXT,threads)


def _generate_acp_text(root, system, user, *, current, threads=4, reminders=()):
    """Keep the client context and exact last question in the original user role."""
    if (not isinstance(system,str) or len(system.encode())>12000 or _role(system)!=system
            or not isinstance(user,str) or len(user.encode())>256 or _role(user)!=user
            or verify(root)["fingerprint"]!=FINGERPRINT):
        raise ValueError("invalid ACP prompt or engine")
    if reminders:
        if (not isinstance(reminders,tuple) or len(reminders)!=2 or
                any(not isinstance(v,str) or len(v.encode())>2048 or _role(v)!=v for v in reminders)):
            raise ValueError("invalid ACP context")
        user="\n\n".join((*reminders,user))
    req=request(system,user,{"type":"object"},64,engine=FINGERPRINT)
    del req["schema"]
    return _generate(root,req,current,CONTEXT,threads,acp_text=True)


def generate_review(root,req,*,current):
    """Only the pinned local reviewer can use an expressly budgeted whole-patch window."""
    context=req["context"]
    if (type(context) is not int or context not in REVIEW_CONTEXTS or req["format"]!="chatml-local-v1"
            or len(req["prompt"].encode())+req["tokens"]+16>context):
        raise ValueError("invalid review context")
    return _generate(root,req,current,context)


def _generate(root, req, current, context, threads=4, *, acp_text=False):
    if type(threads) is not int or threads not in (1,2,4):
        raise ValueError("invalid CPU thread count")
    assets = verify(root)
    expected = "chatml-local-v1" if assets["fingerprint"] == FINGERPRINT else "chatml-coder-v1"
    if (current() is not True or req["format"] != expected or req["context"] != context or type(req["tokens"]) is not int
            or not 1 <= req["tokens"] <= MAX_OUTPUT):
        raise RuntimeError("local generation not authorized")
    with TemporaryDirectory(prefix="zhan-input-") as private:
        source = Path(private) / "request"
        form = Path(private) / "schema"
        source.write_text(req["prompt"], encoding="utf-8")
        if not acp_text:
            form.write_text(_encode(req["schema"]), encoding="utf-8")
        args = [assets["binary"], "--offline", "-m", assets["model"], "-ngl", "0",
                "-t", str(threads), "-tb", str(threads), "--poll", "0", "--poll-batch", "0",
                "-c", str(context), "-b", "512",
                "--no-context-shift", "--no-display-prompt", "--no-conversation", "--no-warmup",
                "--no-escape", "--simple-io", "--color", "off", "--log-colors", "off",
                "--temp", "0", "--seed", "41", "--perf", "-n", str(req["tokens"]),
                *([] if acp_text else ["-jf", str(form)]), "-f", str(source)]
        started = monotonic()
        env = {"LANG":"C.UTF-8", "HOME":private, "TMPDIR":private, "OMP_NUM_THREADS":str(threads)}
        try:
            proc = subprocess.Popen(args, cwd=Path(assets["binary"]).parent, stdin=subprocess.DEVNULL,
                                    stdout=subprocess.PIPE, stderr=subprocess.PIPE, start_new_session=True, env=env)
            out, log = _wait(proc, started, context, current)
        except OSError:
            raise InferenceStopped(StopReason.PROCESS) from None
        if proc.returncode:
            raise InferenceStopped(StopReason.PROCESS)
        try:
            trusted = len(out) <= 131072 and verify(root) == assets
        except (ValueError, OSError):
            trusted = False
        if not trusted:
            raise InferenceStopped(StopReason.OUTPUT)
        try:
            counts = _profile(log.decode("utf-8", errors="replace"),context)
        except (RuntimeError, ValueError):
            raise InferenceStopped(StopReason.ACCOUNTING) from None
        if counts["completion"] > req["tokens"] or counts["prompt"]+req["tokens"]>context:
            raise InferenceStopped(StopReason.ACCOUNTING)
        raw = out.decode("utf-8", errors="replace")
        return dict(raw=raw, counts=counts, elapsedMs=round((monotonic()-started)*1000),
                    engine=assets["fingerprint"], request=digest(req))


def _wait(proc, started, context, current):
    try:
        while True:
            try:
                return proc.communicate(timeout=0.75)
            except subprocess.TimeoutExpired:
                if monotonic()-started > timeout_seconds(context):
                    raise InferenceStopped(StopReason.TIMEOUT) from None
                try:
                    authorized = current()
                except Exception:
                    # A failed live check cannot authorize further work or disclose its inputs.
                    authorized = False
                if authorized is not True:
                    raise InferenceStopped(StopReason.AUTHORITY) from None
    finally:
        if proc.poll() is None:
            try:
                os.killpg(proc.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass  # The group exited after poll(). Still reap it and keep the stop reason.
            proc.communicate()
