"""One native CrewVela sequential group, private originals and strict re-reading."""
from contextlib import contextmanager
from datetime import datetime
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import shutil
from threading import Thread
from time import monotonic

from . import crewvela_codex as codex
from .acp_local_provider import MODEL, ROOT, ROUTE, Provider, _answer, assets, checksum, config, engine, require
from .acp_local_session import AGENT, OPEN_CODE, PIN, isolated
from .crewvela_local import MEMBER, _question

CHOICES = {"group": (MEMBER, "codex"), "opencode": (MEMBER,), "codex": ("codex",)}
AGENTS = {MEMBER: ("OpenCode", AGENT["version"], PIN, MODEL, ROUTE),
          "codex": ("Codex", codex._VERSION, codex.PIN, codex.MODEL, codex.MODEL)}
FUNDING = "本机离线推理，不使用平台账号"
SCHEMA = "zhan-crewvela-sequential/v1"


@contextmanager
def _opencode(question, enabled, threads):
    if enabled:
        require(assets.verify(ROOT)["fingerprint"] == assets.FINGERPRINT)
    with Provider("prompt" if enabled else "denied", question, threads) as server:
        # A text-only prompt for this isolated session. Retain blanket deny,
        # disabled plugins, a single local model and the provider's one-call gate.
        settings = config(server.server_port, server.nonce)
        settings["agent"]["build"] = dict(prompt=codex.SYSTEM)
        env = dict(OPENCODE_FREE_MODEL=ROUTE, OPENCODE_DISABLE_AUTOUPDATE="true",
                   OPENCODE_DISABLE_MODELS_FETCH="true", OPENCODE_DISABLE_DEFAULT_PLUGINS="true",
                   OPENCODE_CONFIG_CONTENT=json.dumps(settings))
        server.deadline = monotonic() + 220
        worker = Thread(target=server.serve_forever, kwargs=dict(poll_interval=0.05), daemon=True)
        worker.start()
        try:
            server.active.set()
            yield server, env
        finally:
            server.active.clear()
            server.shutdown()
            worker.join()


def run(opts):
    isolated(opts["hostNet"])
    enabled, choice = opts["enabled"], opts["choice"]
    members = CHOICES[choice]
    require(type(enabled) is bool and type(opts["limit"]) is int and opts["limit"] == len(members)*enabled
            and ROOT.exists() == (enabled and MEMBER in members)
            and codex.ROOT.exists() == (enabled and "codex" in members)
            and codex.ARCHIVE.exists() == (enabled and "codex" in members))
    question = _question(opts["question"])
    folder = Path("/tmp/crewvela")
    require(not folder.exists())
    os.environ.update(PATH="/bin:/usr/bin", CREWVELA_DATA_DIR=str(folder))
    from crewvela import crewvela_adapter as adapter
    require(not adapter.parse_mentions(question) and adapter.EVID == str(folder)
            and shutil.which("opencode", path=adapter.PATH) == str(OPEN_CODE)
            and shutil.which("codex", path=adapter.PATH) == str(codex.CODEX))
    entries = []
    started = monotonic()

    @contextmanager
    def scope(member, text):
        require(text == question and member == members[len(entries)])
        lane = _opencode(text, enabled, 4) if member == MEMBER else codex.endpoint(text, enabled, Path(adapter.SANDBOX), 4)
        _, _, pin, model, route = AGENTS[member]
        with lane as (server, env):
            require(not os.environ.keys() & env.keys())
            before = monotonic()
            os.environ.update(env)
            try:
                yield dict(model=route, funding=FUNDING)
            finally:
                for key in env:
                    os.environ.pop(key, None)
        files = list((folder/"results").glob("*.json"))
        require(len(files) == len(entries)+1)
        row = adapter.load_log()[-1]
        raw = (folder/"results"/(row["id"]+".json")).read_bytes()
        require(server.nonce.encode() not in raw and len(raw) <= 16384)
        entries.append(dict(client=pin, model=model, requests=server.requests, calls=server.calls,
                            elapsedMs=round((monotonic()-before)*1000), error=server.error,
                            provider=server.evidence, result=raw.decode(), resultDigest=sha256(raw).hexdigest()))

    native = adapter.group(question, mode="sequential", members=list(members), scope=scope)
    journal = (folder/"messages.jsonl").read_bytes()
    require(len(native["results"]) == len(entries) == len(members) and native["mode"] == "sequential"
            and journal == b"".join(json.dumps(r, ensure_ascii=False).encode()+b"\n" for r in native["results"]))
    return dict(schema=SCHEMA, choice=choice, limit=opts["limit"], network="loopback",
                elapsedMs=round((monotonic()-started)*1000), journal=journal.decode(),
                journalDigest=sha256(journal).hexdigest(), entries=entries)


def _hash(value):
    return type(value) is str and re.fullmatch("[0-9a-f]{64}", value)


def _integer(value, low, high):
    return type(value) is int and low <= value <= high


def _read_result(entry, member, text):
    raw = entry["result"]
    native = json.loads(raw, object_pairs_hook=engine._unique)
    label, version, client, model, route = AGENTS[member]
    require(entry["client"] == client and entry["model"] == model and checksum(raw) == entry["resultDigest"]
            and raw == json.dumps(native, ensure_ascii=False, indent=2, allow_nan=False)
            and re.fullmatch("[0-9]{8}-[0-9]{6}-[0-9a-f]{6}", native["id"])
            and datetime.fromisoformat(native["ts"]).tzinfo and native["kind"] == "group-sequential"
            and native["member"] == member and native["model"] == route and native["funding"] == FUNDING
            and native["message"] == text and native["dispatchStarted"] is True
            and native["command"] == member+" <private arguments>" and type(native["exit"]) is int
            and type(native["ok"]) is bool and type(native["reply"]) is str
            and _integer(entry["requests"], 1, 1) and _integer(entry["calls"], 0, 1)
            and _integer(entry["elapsedMs"], 1, 300000))
    return native, dict(client=label, version=version, model=model, elapsedMs=entry["elapsedMs"],
                        requestDigest=checksum(text), resultDigest=entry["resultDigest"])


def _answer_and_usage(member, info):
    if member == "codex":
        reply, counts = codex.response(info["stream"].encode())
        return reply, counts, info["inferenceMs"]
    generation = info["generation"]
    counts = generation["counts"]
    require(_answer(generation) == (info["answer"], "stop") and info["finishReason"] == "stop"
            and _hash(generation["request"]) and set(counts) == {"prompt", "completion", "total"}
            and _integer(counts["prompt"], 1, 4096-64) and _integer(counts["completion"], 1, 64)
            and _integer(counts["total"], 2, 4096) and counts["prompt"]+counts["completion"] == counts["total"])
    return info["answer"].strip(), counts, generation["elapsedMs"]


def verify(data, text, choice, limit):
    """Check both originals and the actual provider replies. No process launch or signing."""
    members = CHOICES[choice]
    require(_question(text) == text and data["schema"] == SCHEMA and data["network"] == "loopback"
            and data["choice"] == choice and _integer(limit, 0, len(members)) and limit in (0, len(members))
            and type(data["limit"]) is int and data["limit"] == limit
            and _integer(data["elapsedMs"], 1, 900000) and type(data["entries"]) is list
            and len(data["entries"]) == len(members) and checksum(data["journal"]) == data["journalDigest"])
    journal, ids, replies = [], set(), []
    for entry, member in zip(data["entries"], members, strict=True):
        native, row = _read_result(entry, member, text)
        require(native["id"] not in ids)
        ids.add(native["id"])
        journal.append(json.dumps(native, ensure_ascii=False)+"\n")
        info = entry["provider"]
        require(_hash(info["bodyDigest"]) and _integer(info["bodyBytes"], 1, 32768))
        if member == MEMBER:
            require(_hash(info["systemDigest"]) and _integer(info["systemBytes"], 1, 12000)
                    and info["systemBytes"] < info["bodyBytes"])
        if limit:
            require(entry["calls"] == 1 and entry["error"] is None and native["ok"] and native["exit"] == 0
                    and native["error"] == "")
            answer, usage, measured = _answer_and_usage(member, info)
            require(answer == native["reply"] and 0 < len(answer.encode()) <= 2048
                    and not answer.startswith("[error]") and _integer(measured, 1, entry["elapsedMs"]))
            row.update(text=answer, usage=usage, inferenceMs=measured, replyDigest=checksum(answer))
        else:
            fields = {"bodyDigest", "bodyBytes"} | ({"systemDigest", "systemBytes"} if member == MEMBER else set())
            require(entry["calls"] == 0 and entry["error"] == "budget_denied" and not native["ok"]
                    and native["exit"] == 1 and set(info) == fields
                    and native["reply"] == ("[error] provider error" if member == MEMBER else ""))
        replies.append(row)
    require("".join(journal) == data["journal"] and sum(r["elapsedMs"] for r in replies) <= data["elapsedMs"]+1)
    return dict(answers=replies, calls=limit, elapsedMs=data["elapsedMs"], journalDigest=data["journalDigest"])
