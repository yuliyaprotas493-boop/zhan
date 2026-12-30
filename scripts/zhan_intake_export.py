"""Read one page of a pre-existing, authorized private GitHub receipt store.
No network, credentials, queue acknowledgement or writes to the receipt store.
"""
import argparse
from contextlib import closing, contextmanager
import fcntl
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import sqlite3
import stat
import sys
import time


DB = "github-received-v1.sqlite3"
SCHEMA = "zhan.github-received/v1"
LOCAL = "zhan.github-local-policy/v1"


def require(valid):
    if not valid:
        raise ValueError("invalid intake")


def outside_kit(path):
    tools = Path(__file__).resolve().parent
    require(tools.name != "tools" or not path.is_relative_to(tools.parent))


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


def read_private(path, *, limit=16384):
    private(path.parent, True)
    info = private(path)
    require(0 < info.st_size <= limit)
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, "rb") as file:
        require(os.path.samestat(info, os.fstat(fd)))
        data = file.read(limit+1)
        require(len(data) == info.st_size and os.fstat(fd).st_ctime_ns == info.st_ctime_ns)
    return decode(data)


def policy(path, online):
    p = read_private(path)
    common = {"schema", "repository", "store", "expiresAt", "ttlSeconds", "allowPull", "includeTitles"}
    if p["schema"] == LOCAL:
        # A local spool can never opt in to the Cloudflare transport.
        require(not online and set(p) == common | {"allowQueue"} and type(p["allowQueue"]) is bool)
    else:
        require(set(p) == common | {"accountId", "queueId"} and p["schema"] == "zhan.github-pull-policy/v1"
                and all(re.fullmatch("[0-9a-f]{32}", p[k]) for k in ("accountId", "queueId")))
    require(re.fullmatch(r"[A-Za-z0-9_.-]{1,100}/[A-Za-z0-9_.-]{1,100}", p["repository"])
            and not any(s in (".", "..") for s in p["repository"].split("/"))
            and type(p["expiresAt"]) is int and time.time() < p["expiresAt"] <= 253402300799
            and type(p["ttlSeconds"]) is int and 60 <= p["ttlSeconds"] <= 604800
            and type(p["includeTitles"]) is bool and type(p["allowPull"]) is bool
            and (not online or p["allowPull"]))
    root = Path(p["store"])
    outside_kit(root)
    require(root != path.parent and ".github-issue-inbox" not in root.parts)
    private(root, True)
    return p


@contextmanager
def lock_store(p):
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
        yield root, fd, bool(names)
    finally:
        os.close(fd)


def scope_for(p):
    if p.get("schema") == LOCAL:
        return sha256(json.dumps([LOCAL, p["repository"]]).encode()).hexdigest()
    return sha256(json.dumps([p[k] for k in ("accountId", "queueId", "repository")]).encode()).hexdigest()


@contextmanager
def read_store(p, *, pinned=None):
    with lock_store(p) as (root, fd, present):
        require(present)
        if pinned is not None:
            # V9 pins this rollback-mode store across requests. A read-only
            # SQLite connection to a WAL database can still create sidecars.
            require(os.listdir(fd) == [DB] and os.path.samestat(private(root / DB), os.fstat(pinned))
                    and os.pread(pinned, 2, 18) == b"\x01\x01")
        uri = (root / DB).as_uri() + "?mode=ro"
        with closing(sqlite3.connect(uri, uri=True, timeout=0)) as db:
            db.execute("PRAGMA trusted_schema=OFF")
            db.execute("PRAGMA query_only=ON")
            if pinned is not None:
                db.execute("PRAGMA temp_store=MEMORY")
                db.setlimit(sqlite3.SQLITE_LIMIT_LENGTH, 131072)
                db.execute("BEGIN")
                # Never accept a view over raw queue payloads in place of a receipt table.
                tables = {name: kind for _, name, kind, *_ in db.execute("PRAGMA main.table_list")}
                require(tables.get("owner") == tables.get("receipts") == "table"
                        and tables.get("queue_confirmations", "table") == "table")
            require(db.execute("SELECT scope FROM owner LIMIT 2").fetchall() == [(scope_for(p),)])
            yield db, fd


def _queue(db,key):
    row=db.execute("SELECT deliveries,confirmed,last_confirmed FROM queue_confirmations WHERE id=?",(key,)).fetchone()
    if row is None:
        return None
    n,confirmed,last=row
    require(type(n) is int and type(confirmed) is int and 0<n<2**53 and 0<=confirmed<=n)
    require(last is None if not confirmed else type(last) is int and 0<last<=253402300799)
    return dict(deliveries=n,confirmed=confirmed,lastConfirmedAt=last)


def project_page(db, p, page, *, confirmations=False):
    """One receipt projection for both the offline CLI and the V9 owner view."""
    confirmations = confirmations or p["schema"] == LOCAL
    tag = sha256(p["repository"].lower().encode("ascii")).hexdigest()
    rows = []
    tracked = confirmations and db.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name='queue_confirmations'").fetchone()
    more = False
    for key, ref, received, title in db.execute(
            "SELECT id,reference,received,title FROM receipts ORDER BY rowid DESC LIMIT 101 OFFSET ?",
            ((page-1)*100,)):
        if len(rows) == 100:
            more = True
            break
        require(re.fullmatch("[0-9a-f]{64}", key) and re.fullmatch("#[1-9][0-9]{0,19}", ref)
                and type(received) is int and 0 <= received <= 253402300799
                and type(title) is str and len(title) <= 256)
        rows.append(dict(id=key, repositoryTag=tag, reference=ref, receivedAt=received,
                         title=title if p["includeTitles"] else "", status="received"))
        if confirmations:
            rows[-1]["queue"] = _queue(db, key) if tracked else None
    if not rows:
        return None, False
    schema = "zhan.github-received/v2" if confirmations else SCHEMA
    if p["schema"] == LOCAL:
        # Never export a local broker receipt as a cloud acknowledgement.
        schema = "zhan.github-local-received/v1"
    return {"schema": schema, "items": rows}, more


def export(policy_path, output, page=1, *, confirmations=False):
    outside_kit(output)
    p = policy(policy_path, False)
    require(type(page) is int and 1 <= page <= 1000000 and output.is_absolute()
            and output.suffix == ".json" and output.parent != Path(p["store"]))
    parent = private(output.parent, True)
    with read_store(p) as (db, _):
        document, _ = project_page(db, p, page, confirmations=confirmations)
        if document is None:
            return 0
        data = json.dumps(document, ensure_ascii=False).encode()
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
    return len(document["items"])


class Parser(argparse.ArgumentParser):
    def error(self, message):
        self.exit(2, "参数错误。只接受策略、输出文件、页码和队列确认选项，请用 --help 查看用法。\n")


def main():
    parser = Parser(description="从已授权的本机工单收件库只读导出。不联网、不确认租约、不需要凭据。",
                    epilog="在安装包根目录 zhan-project 运行，源码版将 tools/ 换成 scripts/。\n"
                           "python3 -IB tools/zhan_intake_export.py --policy /个人目录/策略.json --output /个人目录/本次工单.json",
                    formatter_class=argparse.RawDescriptionHelpFormatter, allow_abbrev=False)
    parser.add_argument("--policy", required=True, type=Path, help="已有的私有收件策略文件")
    parser.add_argument("--output", required=True, type=Path, help="安装包外私有目录下的全新 JSON 文件，须绝对路径")
    parser.add_argument("--page", type=int, default=1, help="从 1 开始，每页最多 100 条")
    parser.add_argument("--confirmations",action="store_true",help="附带本机记录的投递次数和队列确认次数，旧记录保留未知")
    args = parser.parse_args()
    try:
        count = export(args.policy, args.output, args.page, confirmations=args.confirmations)
    except (OSError, ValueError, TypeError, KeyError, RecursionError, OverflowError, sqlite3.Error):
        print("未能导出。请核对授权期限，确认收件库和全新输出文件均在安装包外的私有目录。", file=sys.stderr)
        return 1
    print(f"已导出 {count} 条本机收件摘要。" if count else "本页没有收件，未写入文件。")
    return 0


if __name__ == "__main__":
    sys.exit(main())
