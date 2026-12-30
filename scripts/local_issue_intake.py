"""Run one signed GitHub request through workerd and its native Queue consumer.
Local-only, manual, no Cloudflare transport, no planners. Requires Node 24 and
the pinned Miniflare in integrations/github-issues/ for --receive only.
"""
import argparse
import base64
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import secrets
import select
import signal
import subprocess
import sys
import tempfile
import time

sys.path.insert(0, str(Path(__file__).resolve().parent))
import pull_issue_intake as inbox
from zhan_intake_export import LOCAL, decode, policy, private, read_private, read_store, require

RUNNER = Path(__file__).resolve().parents[1] / "integrations/github-issues/local_queue.mjs"
LEASE_MS = 5000
MAX_TRIES = 3
MAX_PENDING = 100
MAX_RECORDS = 4096


def authorization(path, keys, action):
    def load():
        p = policy(path, False)
        require(p["schema"] == LOCAL and p[action] is True)
        c = read_private(keys)
        require(set(c) == {"webhookSecret"} and isinstance(c["webhookSecret"], str)
                and len(c["webhookSecret"]) >= 32 and c["webhookSecret"].strip())
        return p, c["webhookSecret"]
    initial = load()

    def check():
        require(load() == initial)

    return *initial, check


def run_worker(request, persist):
    # Neither cloud credentials nor the owner's home directory enter Node.
    with tempfile.TemporaryDirectory() as empty:
        env = dict(PATH=os.environ["PATH"], HOME=empty, TMPDIR=empty, LANG="C.UTF-8")
        if os.environ.get("NODE_PATH"):
            env["NODE_PATH"] = os.environ["NODE_PATH"]
        with subprocess.Popen(["node", RUNNER], cwd=RUNNER.parent, env=env, start_new_session=True,
                              stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL) as child:
            try:
                child.stdin.write(json.dumps(request).encode() + b"\n")
                child.stdin.flush()
                require(select.select([child.stdout], [], [], 30)[0])
                first = decode(child.stdout.readline(400000))
                if "delivery" not in first:
                    require(first.get("status") in (400, 403, 413, 415, 503))
                    return first["status"]
                persist(first["delivery"])
                child.stdin.write(b"committed\n")
                child.stdin.close()
                require(child.wait(timeout=10) == 0)
                require(decode(child.stdout.read(512)) == {"status": 202, "committed": True, "consumerAck": True})
                return 202
            finally:
                # EOF cancels an uncommitted delivery. Let Miniflare dispose
                # workerd even after rejection or a failed SQLite transaction.
                child.stdin.close()
                try:
                    child.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    os.killpg(child.pid, signal.SIGKILL)


def prepare(db):
    db.execute("PRAGMA secure_delete=ON")
    db.execute("""CREATE TABLE IF NOT EXISTS local_jobs (
        message TEXT PRIMARY KEY, body BLOB, queued INTEGER NOT NULL,
        attempts INTEGER NOT NULL DEFAULT 0, visible INTEGER NOT NULL DEFAULT 0,
        lease TEXT UNIQUE, state TEXT NOT NULL DEFAULT 'pending',
        receipt TEXT NOT NULL, reference TEXT NOT NULL, updated INTEGER NOT NULL)""")
    db.execute("""CREATE TABLE IF NOT EXISTS local_history (
        message TEXT NOT NULL, at INTEGER NOT NULL, action TEXT NOT NULL, attempt INTEGER NOT NULL)""")


def record(db, message, now, action, attempt):
    db.execute("INSERT INTO local_history VALUES (?,?,?,?)", (message, now, action, attempt))


def packet(body):
    return {"metadata": {"CF-Content-Type": "json"}, "body": base64.b64encode(body).decode()}


def receive(path, keys, source):
    p, secret, check = authorization(path, keys, "allowQueue")
    req = read_private(source, limit=196608)
    require(set(req) == {"event", "signature", "raw"} and all(isinstance(x, str) for x in req.values()))
    require(len(req["raw"].encode()) <= 65536 and req["event"] == "issues"
            and re.fullmatch(r"sha256=[0-9a-f]{64}", req["signature"]))
    with inbox.store(p, True) as (db, fd):
        prepare(db)
        total, pending = db.execute("SELECT count(*),count(body) FROM local_jobs").fetchone()
        require(total < MAX_RECORDS and pending < MAX_PENDING)
        info = private(Path(p["store"]) / inbox.DB)

        def persist(msg):
            require(msg["attempts"] == 1 and re.fullmatch("[0-9a-f]{32}", msg["id"]))
            require(msg["body"] == dict(req, version=1))
            message = sha256(msg["id"].encode()).hexdigest()
            body = json.dumps(msg["body"], ensure_ascii=False, separators=(",", ":")).encode()
            row, _ = inbox.verify(packet(body), p, secret)
            now = int(time.time() * 1000)
            with db:
                db.execute("BEGIN IMMEDIATE")
                db.execute("""INSERT INTO local_jobs(message,body,queued,receipt,reference,updated)
                              VALUES(?,?,?,?,?,?)""", (message, body, now, row[0], row[2], now))
                record(db, message, now, "queued", 0)
                check()
            os.fsync(fd)
            require(os.path.samestat(private(Path(p["store"]), True), os.fstat(fd))
                    and os.path.samestat(private(Path(p["store"]) / inbox.DB), info))
            check()

        check()
        return run_worker(dict(req, repository=p["repository"], secret=secret), persist)


def transport(db, action, data):
    """Use durable leases, never acknowledge a stale or partially matched batch."""
    prepare(db)
    now = int(time.time() * 1000)
    with db:
        db.execute("BEGIN IMMEDIATE")
        if action == "pull":
            messages = []
            due = db.execute("""SELECT message,body,attempts FROM local_jobs WHERE body IS NOT NULL
                                AND visible<=? ORDER BY visible, rowid LIMIT ?""", (now, data["batch_size"])).fetchall()
            for message, body, attempt in due:
                if attempt >= MAX_TRIES:
                    db.execute("""UPDATE local_jobs SET state='dead',lease=NULL,body=NULL,updated=?
                                  WHERE message=?""", (now, message))
                    record(db, message, now, "dead", attempt)
                    continue
                token = secrets.token_hex(24)
                visible = now + data["visibility_timeout_ms"]
                db.execute("""UPDATE local_jobs SET lease=?,state='leased',attempts=attempts+1,
                              visible=?,updated=? WHERE message=?""",
                           (sha256(token.encode()).hexdigest(), visible, now, message))
                record(db, message, now, "leased", attempt+1)
                messages.append(dict(packet(body), lease_id=token))
            return {"messages": messages}

        require(action == "ack" and data["acks"] and data["retries"] == [])
        for ack in data["acks"]:
            result = db.execute("""UPDATE local_jobs SET body=NULL,lease=NULL,state='confirmed',updated=?
                                   WHERE state='leased' AND lease=? AND visible>?
                                   RETURNING message,attempts""",
                                (now, sha256(ack["lease_id"].encode()).hexdigest(), now)).fetchone()
            require(result is not None)
            record(db, result[0], now, "confirmed", result[1])
        return {"ackCount": len(data["acks"])}


def pull_once(path, keys):
    p, secret, check = authorization(path, keys, "allowPull")
    return inbox.consume(p, secret, check, transport, LEASE_MS)


def audit(path, page=1):
    p = policy(path, False)
    require(p["schema"] == LOCAL and 1 <= page <= 1000)
    with read_store(p) as (db, _):
        states = dict(db.execute("SELECT state,count(*) FROM local_jobs GROUP BY state"))
        events = db.execute("""SELECT j.reference,j.message,h.at,h.action,h.attempt
                               FROM local_history h JOIN local_jobs j ON h.message=j.message
                               ORDER BY h.rowid DESC LIMIT 100 OFFSET ?""", ((page-1)*100,)).fetchall()
        require(policy(path, False) == p)
        return dict(source="local", states=states, events=[
            dict(reference=ref, messageTag=key[:12], atMs=at, action=action, attempt=n)
            for ref, key, at, action, n in events])


class Parser(argparse.ArgumentParser):
    def error(self, message):
        self.exit(2, "参数错误，请用 --help 查看用法。\n")


def main():
    parser = Parser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--policy", required=True, type=Path)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--receive", type=Path, help="本机已签名请求的私有 JSON 副本")
    mode.add_argument("--pull-once", action="store_true")
    mode.add_argument("--audit", action="store_true")
    parser.add_argument("--page", type=int)
    parser.add_argument("--credentials", type=Path)
    args = parser.parse_args()
    try:
        if args.audit:
            require(args.credentials is None)
            print(json.dumps(audit(args.policy, 1 if args.page is None else args.page)))
            return 0
        require(args.credentials and args.page is None)
        if args.receive:
            status = receive(args.policy, args.credentials, args.receive)
            print("已存入本机队列。未连接云端。" if status == 202 else
                  f"本机入口未确认收存（{status}），请核对运行时、请求与本机记录。")
            return int(status != 202)
        total, added, ack = pull_once(args.policy, args.credentials)
        states = audit(args.policy)["states"]
        print(f"本机收件新增 {added} 条，本机队列确认 {ack}/{total} 条。未派发。"
              f"待拉取 {states.get('pending', 0)} 条，租约待核 {states.get('leased', 0)} 条，"
              f"停止重试 {states.get('dead', 0)} 条。")
        return int(total != ack or bool(states.get("dead")))
    except Exception:
        print("本机操作未完成。请核对本机策略、运行时、签名、容量及审计记录。未连接云端。", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
