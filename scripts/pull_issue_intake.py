"""仅在获得仓库及队列授权后拉取 Cloudflare 工单。确认租约会移除对应的云端消息。
离线导出不需要凭据。操作说明见 integrations/github-issues/local.md。
"""
import argparse
import base64
from collections import Counter
from contextlib import closing, contextmanager
from hashlib import sha256
from http.client import HTTPSConnection
import json
import os
from pathlib import Path
import re
import sqlite3
import ssl
import sys
import time

backend = Path(__file__).resolve().parents[1] / "backend"
if Path(__file__).resolve().parent.name == "tools":
    sys.dont_write_bytecode = True
sys.path[:0] = [str(backend), str(backend / "orca"), str(Path(__file__).resolve().parent)]
import issue_event


from zhan_intake_export import (DB, SCHEMA, decode, export, lock_store, policy, private, read_private,
                                read_store, require, scope_for)


BATCH = 5


def credentials(path):
    c = read_private(path)
    require(set(c) == {"queueToken", "webhookSecret"}
            and re.fullmatch(r"[!-~]{1,4096}", c["queueToken"])
            and isinstance(c["webhookSecret"], str) and len(c["webhookSecret"]) >= 32
            and c["webhookSecret"].strip() and c["webhookSecret"] != c["queueToken"])
    return c


@contextmanager
def store(p, online):
    if not online:
        with read_store(p) as opened:
            yield opened
        return
    with lock_store(p) as (root, fd, present):
        if not present:
            os.close(os.open(DB, os.O_RDWR | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW,
                             0o600, dir_fd=fd))
        empty = private(root / DB).st_size == 0
        uri = (root / DB).as_uri() + "?mode=rw"
        with closing(sqlite3.connect(uri, uri=True, timeout=0)) as db:
            db.execute("PRAGMA trusted_schema=OFF")
            scope = scope_for(p)
            db.execute("PRAGMA synchronous=FULL")
            if empty:
                with db:
                    db.execute("BEGIN IMMEDIATE")
                    db.execute("CREATE TABLE owner (scope TEXT NOT NULL)")
                    db.execute("INSERT INTO owner VALUES (?)", (scope,))
                    db.execute("""CREATE TABLE receipts (
                        id TEXT PRIMARY KEY, digest TEXT NOT NULL, reference TEXT UNIQUE NOT NULL,
                        received INTEGER NOT NULL, title TEXT NOT NULL)""")
            os.fsync(fd)
            require(db.execute("SELECT scope FROM owner").fetchall() == [(scope,)])
            yield db, fd


def post(p, token, action, payload):
    require(action in ("pull", "ack"))
    route = f"/client/v4/accounts/{p['accountId']}/queues/{p['queueId']}/messages/{action}"
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    context.load_default_certs()
    # http.client makes a direct request, never uses HTTP_PROXY or follows a Location.
    with closing(HTTPSConnection("api.cloudflare.com", timeout=10, context=context)) as client:
        client.request("POST", route, json.dumps(payload).encode(),
                       {"Content-Type": "application/json", "Authorization": "Bearer " + token})
        response = client.getresponse()
        require(response.status == 200)
        data = response.read(1048577)
        require(len(data) <= 1048576)
        answer = decode(data)
        require(answer.get("success") is True and answer.get("errors") == [])
        return answer.get("result")


def verify(message, p, secret):
    require(message["metadata"]["CF-Content-Type"] == "json")
    body = base64.b64decode(message["body"], validate=True)
    require(len(body) <= 131072)
    envelope = decode(body)
    require(set(envelope) == {"version", "event", "raw", "signature"}
            and type(envelope["version"]) is int and envelope["version"] == 1
            and envelope["event"] == "issues" and re.fullmatch("sha256=[0-9a-f]{64}", envelope["signature"]))
    raw = envelope["raw"].encode("utf-8")
    rules = dict(source="github", eventKind="issue", acceptNewIssues=True,
                 repository=p["repository"], proposalTtlSeconds=p["ttlSeconds"])
    now = time.time()
    issue_event.verify(rules, raw, secret=secret, signature=envelope["signature"],
                       event_name="issues", now=now)
    event = decode(raw)
    issue = event["issue"]
    require(event["action"] == "opened" and not {"comment", "pull_request", "check_run", "review"} & event.keys()
            and "pull_request" not in issue and issue.get("state", "open") == "open"
            and max(issue["number"], issue["id"]) <= 2**53 - 1
            and "\0" not in issue["title"] and "\0" not in (issue.get("body") or ""))
    created = issue_event.github_issue_opened_time(rules, event, now=now)
    title = ""
    if p["includeTitles"]:
        title = re.sub(r"[\x00-\x1f\x7f-\x9f\u202a-\u202e\u2066-\u2069]", " ", issue["title"]).strip()
        title.encode("utf-8")
    row = (issue_event.github_issue_opened_identity(rules, event), sha256(raw).hexdigest(),
           "#" + str(issue["number"]), int(now), title)
    return row, min(now, created) + p["ttlSeconds"]


def pull_once(policy_path, credential_path):
    p = policy(policy_path, True)
    keys = credentials(credential_path)

    def authorized():
        require(policy(policy_path, True) == p and credentials(credential_path) == keys)

    return consume(p, keys["webhookSecret"], authorized,
                   lambda db, action, payload: post(p, keys["queueToken"], action, payload))


def consume(p, secret, authorized, transport, visibility_ms=60000):
    """The transport never chooses receipts. Recheck signatures and commit before ACK."""
    with store(p, True) as (db, fd):
        identity = private(Path(p["store"]) / DB)
        authorized()
        started = time.monotonic()
        result = transport(db, "pull", {"batch_size": BATCH, "visibility_timeout_ms": visibility_ms})
        messages = result["messages"]
        require(isinstance(messages, list) and len(messages) <= BATCH)
        leases = [m.get("lease_id") if isinstance(m, dict) else None for m in messages]
        counts = Counter(k for k in leases if isinstance(k, str))
        candidates = []
        for lease, msg in zip(leases, messages):
            if not isinstance(lease, str) or not re.fullmatch(r"[!-~]{1,2048}", lease) or counts[lease] != 1:
                continue
            try:
                row, until = verify(msg, p, secret)
            except (ValueError, TypeError, KeyError, AttributeError, OverflowError, RecursionError, IndexError):
                continue
            candidates.append((lease, row, until))

        authorized()
        accepted = []
        added = 0
        with db:
            db.execute("BEGIN IMMEDIATE")
            # Record attempted receipts atomically with local deduplication. No
            # lease, request body or secret survives the request.
            db.execute("""CREATE TABLE IF NOT EXISTS queue_confirmations (
                id TEXT PRIMARY KEY, deliveries INTEGER NOT NULL CHECK(deliveries>0),
                confirmed INTEGER NOT NULL CHECK(confirmed>=0 AND confirmed<=deliveries),
                last_confirmed INTEGER)""")
            for lease, row, until in candidates:
                key, digest, reference, _, _ = row
                # Do not let array order pick a winner between conflicting copies.
                if time.time() >= until:
                    continue
                if any((other[0] == key or other[2] == reference) and other[1] != digest
                       for _, other, _ in candidates):
                    continue
                existing = db.execute("SELECT id,digest,reference FROM receipts WHERE id=? OR reference=?",
                                      (key, reference)).fetchall()
                if existing and existing != [row[:3]]:
                    continue
                if not existing:
                    db.execute("INSERT INTO receipts VALUES (?,?,?,?,?)", row)
                    added += 1
                db.execute("""INSERT INTO queue_confirmations(id,deliveries,confirmed) VALUES (?,1,0)
                              ON CONFLICT(id) DO UPDATE SET deliveries=deliveries+1""",(key,))
                accepted.append((lease,until,key))
            authorized()
        os.fsync(fd)
        current = [(lease,key) for lease, until, key in accepted if time.time() < until]
        acks = [{"lease_id": lease} for lease,_ in current]
        if acks:
            authorized()
            require(time.monotonic() - started < visibility_ms * 0.0008
                    and os.path.samestat(private(Path(p["store"]), True), os.fstat(fd))
                    and os.path.samestat(private(Path(p["store"]) / DB), identity))
            status = transport(db, "ack", {"acks": acks, "retries": []})
            # The Queues wire format uses camelCase. An empty/ambiguous
            # response is never evidence of successful acknowledgement.
            require(isinstance(status, dict) and status.get("warnings") in (None, {})
                    and type(status.get("ackCount")) is int and status["ackCount"] == len(acks)
                    and type(status.get("retryCount", 0)) is int and status.get("retryCount", 0) == 0
                    and "ack_count" not in status and "retry_count" not in status)
            # Only a complete unambiguous reply covers these particular attempts.
            # Missing responses stay unknown even after a later successful pull.
            authorized()
            require(os.path.samestat(private(Path(p["store"]), True), os.fstat(fd))
                    and os.path.samestat(private(Path(p["store"]) / DB), identity))
            with db:
                db.execute("BEGIN IMMEDIATE")
                at=int(time.time())
                for key,n in Counter(k for _,k in current).items():
                    written=db.execute("""UPDATE queue_confirmations SET confirmed=confirmed+?,last_confirmed=?
                                          WHERE id=? AND confirmed+?<=deliveries""",(n,at,key,n))
                    require(written.rowcount==1)
                authorized()
            os.fsync(fd)
        return len(messages), added, len(acks)


class Parser(argparse.ArgumentParser):
    def error(self, message):
        # Bad arguments can contain credentials. Never quote them.
        self.exit(2, "参数错误，请用 --help 查看用法。\n")


def main():
    parser = Parser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--policy", required=True, type=Path, help="本人私有策略文件的绝对路径")
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--output", type=Path, help="只读本机库并新建 JSON 摘要，不联网")
    mode.add_argument("--pull-once", action="store_true", help="从云端取一批，收件落盘后确认对应租约")
    parser.add_argument("--credentials", type=Path, help="仅云端拉取时提供私有凭据文件的绝对路径")
    parser.add_argument("--page", type=int, help="导出页码，从 1 开始，每页最多 100 条")
    args = parser.parse_args()
    try:
        if args.pull_once:
            require(args.credentials is not None and args.page is None)
            total, added, ack = pull_once(args.policy, args.credentials)
            print(f"本机新增 {added} 条，提交确认 {ack}/{total} 条。未规划、未派发。")
            return int(ack != total)
        require(args.credentials is None)
        count = export(args.policy, args.output, args.page if args.page is not None else 1)
        print(f"已导出 {count} 条本机收件摘要。" if count else "本页没有收件，未写入文件。")
        return 0
    except Exception:
        print("收件操作未完成。请核对私有配置、有效期、存储位置和服务状态。确认结果不明时保留本机记录。", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
