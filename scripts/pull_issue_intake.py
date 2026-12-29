"""Single, explicitly authorized Cloudflare pull or offline V9 receipt export."""
import argparse
import base64
from collections import Counter
from contextlib import closing, contextmanager
import fcntl
from hashlib import sha256
from http.client import HTTPSConnection
import json
import os
from pathlib import Path
import re
import sqlite3
import ssl
import stat
import sys
import time

backend = Path(__file__).resolve().parents[1] / "backend"
sys.path[:0] = [str(backend), str(backend / "orca")]
import github_issue_queue
import issue_event


DB = "github-received-v1.sqlite3"
BATCH = 5
SCHEMA = "zhan.github-received/v1"


def require(valid):
    if not valid:
        raise ValueError("invalid intake")


def unique(pairs):
    result = {}
    for key, value in pairs:
        require(key not in result)
        result[key] = value
    return result


def decode(data):
    obj = json.loads(data.decode("utf-8"), object_pairs_hook=unique,
                     parse_constant=lambda _: require(False))
    require(isinstance(obj, dict))
    return obj


def private(path, directory=False):
    st = path.lstat()
    require(path.is_absolute() and path.resolve() == path and st.st_uid == os.getuid()
            and not st.st_mode & 0o077 and
            (stat.S_ISDIR(st.st_mode) if directory else
             stat.S_ISREG(st.st_mode) and st.st_nlink == 1))
    return st


def read_private(path):
    private(path.parent, True)
    info = private(path)
    require(0 < info.st_size <= 16384)
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, "rb") as file:
        require(os.path.samestat(info, os.fstat(fd)))
        data = file.read(16385)
        require(len(data) == info.st_size and os.fstat(fd).st_ctime_ns == info.st_ctime_ns)
    return decode(data)


def policy(path, online):
    p = read_private(path)
    require(set(p) == {"schema", "accountId", "queueId", "repository", "store",
                       "expiresAt", "ttlSeconds", "allowPull", "includeTitles"}
            and p["schema"] == "zhan.github-pull-policy/v1"
            and all(re.fullmatch("[0-9a-f]{32}", p[k]) for k in ("accountId", "queueId"))
            and re.fullmatch(r"[A-Za-z0-9_.-]{1,100}/[A-Za-z0-9_.-]{1,100}", p["repository"])
            and not any(s in (".", "..") for s in p["repository"].split("/"))
            and type(p["expiresAt"]) is int and time.time() < p["expiresAt"] <= 253402300799
            and type(p["ttlSeconds"]) is int and 60 <= p["ttlSeconds"] <= 604800
            and type(p["includeTitles"]) is bool and type(p["allowPull"]) is bool
            and (not online or p["allowPull"]))
    root = Path(p["store"])
    require(root != path.parent and ".github-issue-inbox" not in root.parts)
    private(root, True)
    return p


def credentials(path):
    c = read_private(path)
    require(set(c) == {"queueToken", "webhookSecret"}
            and re.fullmatch(r"[!-~]{1,4096}", c["queueToken"])
            and isinstance(c["webhookSecret"], str) and len(c["webhookSecret"]) >= 32
            and c["webhookSecret"].strip() and c["webhookSecret"] != c["queueToken"])
    return c


@contextmanager
def store(p, online):
    # One owner/process at a time, including the pull and lease acknowledgement.
    root = Path(p["store"])
    info = private(root, True)
    fd = os.open(root, os.O_RDONLY | os.O_NOFOLLOW | os.O_DIRECTORY)
    try:
        require(os.path.samestat(info, os.fstat(fd)))
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        names = set(os.listdir(fd))
        require(not names or DB in names and names <= {DB, DB + "-journal"})
        for name in names:
            private(root / name)
        if not names:
            require(online)
            os.close(os.open(DB, os.O_RDWR | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW,
                             0o600, dir_fd=fd))
        empty = private(root / DB).st_size == 0
        uri = (root / DB).as_uri() + ("?mode=rw" if online else "?mode=ro")
        with closing(sqlite3.connect(uri, uri=True, timeout=0)) as db:
            db.execute("PRAGMA trusted_schema=OFF")
            scope = sha256(json.dumps([p[k] for k in ("accountId", "queueId", "repository")]).encode()).hexdigest()
            if online:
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
    finally:
        os.close(fd)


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
    row = (github_issue_queue._identity(rules, raw), sha256(raw).hexdigest(),
           "#" + str(issue["number"]), int(now), title)
    return row, min(now, created) + p["ttlSeconds"]


def pull_once(policy_path, credential_path):
    p = policy(policy_path, True)
    keys = credentials(credential_path)

    def authorized():
        require(policy(policy_path, True) == p and credentials(credential_path) == keys)

    with store(p, True) as (db, fd):
        identity = private(Path(p["store"]) / DB)
        authorized()
        started = time.monotonic()
        result = post(p, keys["queueToken"], "pull", {"batch_size": BATCH, "visibility_timeout_ms": 60000})
        messages = result["messages"]
        require(isinstance(messages, list) and len(messages) <= BATCH)
        leases = [m.get("lease_id") if isinstance(m, dict) else None for m in messages]
        counts = Counter(k for k in leases if isinstance(k, str))
        candidates = []
        for lease, msg in zip(leases, messages):
            if not isinstance(lease, str) or not re.fullmatch(r"[!-~]{1,2048}", lease) or counts[lease] != 1:
                continue
            try:
                row, until = verify(msg, p, keys["webhookSecret"])
            except (ValueError, TypeError, KeyError, AttributeError, OverflowError, RecursionError, IndexError):
                continue
            candidates.append((lease, row, until))

        authorized()
        accepted = []
        added = 0
        with db:
            db.execute("BEGIN IMMEDIATE")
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
                accepted.append((lease, until))
            authorized()
        os.fsync(fd)
        acks = [{"lease_id": lease} for lease, until in accepted if time.time() < until]
        if acks:
            authorized()
            require(time.monotonic() - started < 48
                    and os.path.samestat(private(Path(p["store"]), True), os.fstat(fd))
                    and os.path.samestat(private(Path(p["store"]) / DB), identity))
            status = post(p, keys["queueToken"], "ack", {"acks": acks, "retries": []})
            # The Queues wire format uses camelCase. An empty/ambiguous
            # response is never evidence of successful acknowledgement.
            require(isinstance(status, dict) and status.get("warnings") in (None, {})
                    and type(status.get("ackCount")) is int and status["ackCount"] == len(acks)
                    and type(status.get("retryCount", 0)) is int and status.get("retryCount", 0) == 0
                    and "ack_count" not in status and "retry_count" not in status)
        return len(messages), added, len(acks)


def export(policy_path, output, page=1):
    p = policy(policy_path, False)
    require(type(page) is int and 1 <= page <= 1000000 and output.is_absolute()
            and output.suffix == ".json" and output.parent != Path(p["store"]))
    parent = private(output.parent, True)
    tag = sha256(p["repository"].lower().encode("ascii")).hexdigest()
    with store(p, False) as (db, _):
        rows = []
        for key, ref, received, title in db.execute(
                "SELECT id,reference,received,title FROM receipts ORDER BY rowid DESC LIMIT 100 OFFSET ?",
                ((page-1)*100,)):
            require(re.fullmatch("[0-9a-f]{64}", key) and re.fullmatch("#[1-9][0-9]{0,19}", ref)
                    and type(received) is int and 0 <= received <= 253402300799 and len(title) <= 256)
            rows.append(dict(id=key, repositoryTag=tag, reference=ref, receivedAt=received,
                             title=title if p["includeTitles"] else "", status="received"))
        if not rows:
            return 0
        data = json.dumps({"schema": SCHEMA, "items": rows}, ensure_ascii=False).encode()
        require(policy(policy_path, False) == p)
        fd = os.open(output.parent, os.O_DIRECTORY | os.O_NOFOLLOW | os.O_RDONLY)
        try:
            require(os.path.samestat(parent, os.fstat(fd)))
            target = os.open(output.name, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600, dir_fd=fd)
            with os.fdopen(target, "wb") as stream:
                stream.write(data)
                stream.flush()
                os.fsync(stream.fileno())
            os.fsync(fd)
        finally:
            os.close(fd)
    return len(rows)


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--policy", required=True, type=Path)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--output", type=Path)
    mode.add_argument("--pull-once", action="store_true")
    parser.add_argument("--credentials", type=Path)
    parser.add_argument("--page", type=int)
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
