"""Offline, owner-operated transfer of member records into a fresh organization."""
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
from time import monotonic
from tempfile import TemporaryDirectory
from uuid import uuid4

from stage_e.roster import OPERATORS, SEATS, _seed, bot_id
from .common import (_EVENT_TYPES, _SOURCE_SYSTEMS, _identifier, _json, _now, _refs)
from .constitution import CORE, KEY, OFFICE, constitution
from .archive_integrity import _check, _require, _validate_links
from .office import ACTIONS, ACTOR
from .port import MemberPort
from .store import MemberError, MemberStore, SCHEMA_VERSION

FORMAT = "zhan.member-continuity/v1"
FILE = "continuity-v1.json"
MAX_BYTES = 32 * 1024 * 1024
# Freeze the export surface even if MemberStore grows new columns in the future.
TABLES = {
    "members": ("member_id member_kind display_name purpose status cohort_id parent_member_id "
                "profile_json created_at updated_at version"),
    "seats": "seat_id label purpose status created_at",
    "assignments": ("assignment_id member_id seat_id project_id goal_ref unit_ref authority_ref "
                    "scope_json status predecessor_id created_at started_at ended_at"),
    "member_events": "event_id member_id event_type actor_ref source_ref at detail_json",
    "responsibility_facts": ("fact_id assignment_id member_id project_id goal_ref unit_ref runtime_id "
                             "model_id event_type source_system source_ref evidence_json outcome occurred_at "
                             "recorded_at fence late related_member_id detail_json"),
    "experiences": ("experience_id member_id project_id method applies_to_json conditions counterexamples "
                    "outcome confidence_bps model_scope evidence_json status created_at updated_at correction_of"),
    "experience_reviews": ("review_id experience_id reviewer_member_id decision confidence_bps "
                           "evidence_fact_id reason_ref at"),
}
ORG = re.compile("org_[0-9a-f]{32}")
SENSITIVE = re.compile(r"-----BEGIN [^\n]*PRIVATE KEY|\bBearer\s+\S+|\bsk-[A-Za-z0-9_-]{16,}"
                       r"|(?:password|secret|token|api[_-]?key)\s*[:=]", re.I)


def _private(path, *, directory=False):
    st = path.lstat()
    ok = stat.S_ISDIR(st.st_mode) if directory else stat.S_ISREG(st.st_mode) and st.st_nlink == 1
    _require(ok and st.st_uid == os.getuid() and not st.st_mode & 0o077, "须使用本人的私有目录与普通文件")
    return st


def _read(path, limit):
    info = _private(path)
    with os.fdopen(os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), "rb") as f:
        _require(os.fstat(f.fileno()) == info and info.st_size <= limit)
        data = f.read(limit + 1)
        _require(len(data) == info.st_size)
        return data


@contextmanager
def _stage(source, target):
    source, target = Path(source).absolute(), Path(target).absolute()
    _require(source.resolve(strict=True) == source and target.parent.resolve(strict=True) == target.parent,
             "路径不得含链接或上级跳转")
    _private(source, directory=True)
    _require(not target.is_relative_to(source) and not os.path.lexists(target), "须指定源目录外不存在的新目标")
    _require(not any(os.path.lexists(p / marker) for p in target.parents
                     for marker in ("organization.json", "roster-v1.json", "order.json")),
             "目标不得位于现有组织或工作区内")
    parent = target.parent.stat()
    _require(parent.st_uid in (0, os.getuid()) and
             (not parent.st_mode & 0o022 or parent.st_mode & stat.S_ISVTX), "目标父目录不安全")
    with TemporaryDirectory(dir=target.parent) as tmp:
        yield source, target, Path(tmp)


def _catalog(db):
    return db.execute("SELECT type,name,sql FROM sqlite_master ORDER BY type,name").fetchall()


@contextmanager
def _snapshot(home, template):
    fd = os.open(home, os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        fcntl.flock(fd, fcntl.LOCK_SH | fcntl.LOCK_NB)
        org = json.loads(_read(home / "organization.json", 128))
        _require(ORG.fullmatch(org) and json.loads(_read(home / "roster-v1.json", 128)) == org,
                 "组织与名册标记不一致")
        file = MemberPort(home, {}).registry_path(org)
        _require(file.resolve(strict=True) == file)
        _private(file.parent, directory=True)
        before = _private(file)
        for suffix in ("-shm", "-wal", "-journal"):
            sidecar = Path(str(file) + suffix)
            if os.path.lexists(sidecar):
                _private(sidecar)
        # On a stopped, checkpointed registry avoid even creating empty WAL sidecars.
        wal = os.path.lexists(str(file) + "-wal")
        _require(not os.path.lexists(str(file) + "-journal"), "请先正常关闭成员库")
        _require(not wal or os.path.lexists(str(file) + "-shm"), "请先正常关闭成员库")
        uri = file.as_uri() + ("?mode=ro" if wal else "?mode=ro&immutable=1")
        with closing(sqlite3.connect(":memory:")) as snap, closing(sqlite3.connect(uri, uri=True)) as src:
            src.execute("PRAGMA trusted_schema=OFF")
            page_size = src.execute("PRAGMA page_size").fetchone()[0]
            _require(src.execute("PRAGMA page_count").fetchone()[0] * page_size <= MAX_BYTES * 4, "成员库过大")
            deadline = monotonic() + 30

            def check_time(status, remaining, total):
                _require(monotonic() <= deadline and total <= MAX_BYTES * 4 // page_size, "快照超出限制")

            src.backup(snap, pages=256, progress=check_time)
            if not wal:
                after = file.lstat()
                _require(os.path.samestat(before, after) and before.st_mtime_ns == after.st_mtime_ns
                         and before.st_ctime_ns == after.st_ctime_ns and not os.path.lexists(str(file) + "-wal"),
                         "备份时名册发生变化")
            snap.execute("PRAGMA trusted_schema=OFF")
            with closing(template._connect()) as expected:
                expected.row_factory = None
                _require(_catalog(snap) == _catalog(expected), "成员库结构不匹配")
            _check(snap)
            snap.row_factory = sqlite3.Row
            yield org, snap
    finally:
        os.close(fd)


def _historical(value):
    if re.fullmatch(r"archive\.[0-9a-f]{64}", value):
        return value
    return "archive." + sha256(value.encode()).hexdigest()


def _portable(table, row):
    """Idempotent projection. No free-form profiles, event payloads, grants or runtime handles."""
    row = {field: row[field] for field in TABLES[table].split()}
    if "project_id" in row and row["project_id"] != OFFICE:
        row["project_id"] = _historical(_identifier(row["project_id"], "project"))
    if table == "members":
        _require(_identifier(row["member_id"], "member").startswith("mem_"))
        profile = json.loads(row["profile_json"])
        _require(isinstance(profile, dict))
        public = {k: _identifier(profile[k], k) for k in ("originSeat", "foundingSeat") if k in profile}
        if "originSeat" in public:
            _require(public["originSeat"] in SEATS and bot_id(public["originSeat"]) == row["member_id"])
        if "foundingSeat" in public:
            public["capabilities"] = []
        if row["member_kind"] == "temporary":
            row.update(display_name="[reclaimed]", purpose="", cohort_id="archived")
            public = {}
        row["profile_json"] = _json(public)
    elif table == "assignments":
        row.update(authority_ref="archived", scope_json="[]")
    elif table == "member_events":
        if row["actor_ref"] not in ("organization.owner", KEY, "continuity"):
            row["actor_ref"] = "archived"
        details = json.loads(row["detail_json"])
        allowed = ("assignment_id", "from_assignment", "to_assignment")
        links = {k: details[k] for k in allowed if details.get(k) is not None}
        _require(all(isinstance(v, str) and re.fullmatch("asgn_[a-f0-9]{32}", v) for v in links.values()))
        if row["event_type"] == "office_change":
            _require(row["actor_ref"] == ACTOR)
            _require(details.get("action") in ACTIONS)
            for field in ("previous", "seat"):
                _require(details.get(field) is None or details[field] in CORE)
                links[field] = details.get(field)
            links["action"] = details["action"]
        if row["actor_ref"] == "continuity":
            for field in ("previous", "status"):
                if details.get(field) in ("candidate", "active", "dormant", "paused", "retired", "reclaimed"):
                    links[field] = details[field]
        row.update(source_ref=None, detail_json=_json(links))
    elif table == "responsibility_facts":
        _require(row["event_type"] in _EVENT_TYPES and row["source_system"] in _SOURCE_SYSTEMS)
        details = json.loads(row["detail_json"])
        link = {}
        if re.fullmatch("experience://exp_[a-f0-9]{32}", str(details.get("candidate_ref"))):
            link = dict(candidate_ref=details["candidate_ref"], candidate_sha256=details["candidate_sha256"])
            _require(re.fullmatch("[a-f0-9]{64}", link["candidate_sha256"]))
        row.update(runtime_id=None, detail_json=_json(link), source_ref=_historical(row["source_ref"]))
    elif table == "experience_reviews":
        row["reason_ref"] = None
    elif table == "experiences":
        tags = json.loads(row["applies_to_json"])
        _require(isinstance(tags, list) and tags and all(_identifier(t, "tag") for t in tags))
    if "evidence_json" in row:
        refs = _refs(json.loads(row["evidence_json"]))
        row["evidence_json"] = _json([dict(r, ref=_historical(r["ref"])) for r in refs])
    return row


def _validate_row(row, schema):
    _require(set(row) == {r[1] for r in schema})
    for _, name, kind, required, _, pk in schema:
        value = row[name]
        if value is None:
            _require(not required and not pk)
        elif kind == "TEXT":
            _require(isinstance(value, str))
            if name.endswith("_id") or name in ("goal_ref", "unit_ref", "event_type", "model_scope"):
                _identifier(value, name)
        elif kind == "INTEGER":
            _require(type(value) is int)
        else:
            _require(kind == "REAL" and type(value) in (int, float))


def _load(store, data, *, restoring):
    _require(set(data) == {"format", "schema", "organization", "at", "charter", "tables"}
             and type(data["at"]) is float and type(data["schema"]) is int
             and data["format"] == FORMAT and data["schema"] == SCHEMA_VERSION
             and ORG.fullmatch(data["organization"]) and set(data["tables"]) == set(TABLES))
    charter = data["charter"]
    _require(set(charter) == {"policy", "founders"} and set(charter["founders"]) == CORE
             and len(set(charter["founders"].values())) == len(CORE)
             and all(re.fullmatch(r"mem_[0-9a-f]{32}", mid) for mid in charter["founders"].values()))
    for row in data["tables"]["members"]:
        seat = json.loads(row["profile_json"]).get("foundingSeat")
        _require(seat is None or charter["founders"].get(seat) == row["member_id"])
    with closing(store._connect()) as db, db:
        db.row_factory = None
        db.execute("BEGIN IMMEDIATE")
        db.execute("PRAGMA defer_foreign_keys=ON")
        db.execute("INSERT INTO metadata VALUES(?,?)", (KEY, _json(charter)))
        for table in TABLES:
            schema = db.execute(f"PRAGMA table_info({table})").fetchall()
            columns = [r[1] for r in schema]
            _require(columns == TABLES[table].split() and isinstance(data["tables"][table], list))
            marks = ",".join("?" for _ in columns)
            for row in data["tables"][table]:
                _validate_row(row, schema)
                _require(_portable(table, row) == row)
                db.execute(f"INSERT INTO {table} VALUES({marks})", tuple(row[c] for c in columns))
        _validate_links(db)
        if restoring:
            _isolate(store, db)
            _check(db)
    _seed(store, create=False)
    constitution(store)


def _isolate(store, db):
    now = _now()
    for aid, mid, state in db.execute("""SELECT assignment_id,member_id,status FROM assignments
                                      WHERE status IN ('active','paused')""").fetchall():
        store._event(db, mid, "archive_closed", "continuity", None, now,
                     {"assignment_id": aid, "previous": state})
    db.execute("UPDATE assignments SET status='revoked',ended_at=? WHERE status IN ('active','paused')", (now,))
    for mid, kind, state in db.execute("SELECT member_id,member_kind,status FROM members").fetchall():
        new = state
        if kind == "temporary":
            new = "reclaimed"
        elif state == "active" and mid not in OPERATORS:
            new = "paused"
        if new != state:
            db.execute("UPDATE members SET status=?,updated_at=?,version=version+1 WHERE member_id=?", (new, now, mid))
        store._event(db, mid, "archive_imported", "continuity", None, now, {"previous": state, "status": new})


def _write(path, raw, mode):
    with os.fdopen(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, mode), "wb") as f:
        f.write(raw)
        f.flush()
        os.fsync(f.fileno())


def _sync_dirs(*paths):
    for path in paths:
        fd = os.open(path, os.O_DIRECTORY | os.O_NOFOLLOW)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)


def _summary(data, digest):
    return dict(sha256=digest, counts={k: len(v) for k, v in data["tables"].items()})


def backup(organization, to):
    with _stage(organization, to) as (home, target, temp):
        check = MemberStore(temp / "validation.sqlite3")
        with _snapshot(home, check) as (org, db):
            charter = json.loads(db.execute("SELECT value FROM metadata WHERE key=?", (KEY,)).fetchone()[0])
            tables = {t: [_portable(t, r) for r in db.execute(f"SELECT * FROM {t} ORDER BY rowid")] for t in TABLES}
            data = dict(format=FORMAT, schema=SCHEMA_VERSION, organization=org, at=_now(),
                        charter=charter, tables=tables)
        raw = _json(data).encode()
        _require(len(raw) <= MAX_BYTES and not SENSITIVE.search(raw.decode()), "档案过大或含疑似凭据")
        _load(check, data, restoring=False)
        _write(temp / FILE, raw, 0o400)
        target.mkdir(mode=0o700)
        os.link(temp / FILE, target / FILE)
        (temp / FILE).unlink()
        _sync_dirs(target, target.parent)
        return _summary(data, sha256(raw).hexdigest())


def restore(archive, to, sha256_digest):
    with _stage(archive, to) as (source, target, temp):
        raw = _read(source / FILE, MAX_BYTES)
        _require(sha256(raw).hexdigest() == sha256_digest, "档案摘要不匹配")
        data = json.loads(raw)
        _require(_json(data).encode() == raw and not SENSITIVE.search(raw.decode()))
        org = "org_" + uuid4().hex
        path = MemberPort(temp, {}).registry_path(org)
        _load(MemberStore(path), data, restoring=True)
        with closing(sqlite3.connect(path)) as db:
            _require(db.execute("PRAGMA journal_mode=DELETE").fetchone() == ("delete",))
        target.mkdir(mode=0o700)
        out = MemberPort(target, {}).registry_path(org)
        out.parent.parent.mkdir(mode=0o700)
        out.parent.mkdir(mode=0o700)
        os.link(path, out)
        path.unlink()
        _sync_dirs(out.parent, out.parent.parent, target)
        for name in ("roster-v1.json", "organization.json"):
            _write(target / name, _json(org).encode(), 0o600)
        _sync_dirs(target, target.parent)
        return dict(_summary(data, sha256_digest), organization=org)


def main(argv=None):
    parser = argparse.ArgumentParser(description="离线迁移私有组织成员档案。目标必须是不存在的新目录。")
    commands = parser.add_subparsers(required=True, dest="action")
    save = commands.add_parser("backup")
    save.add_argument("--organization", required=True)
    load = commands.add_parser("restore")
    load.add_argument("--archive", required=True)
    load.add_argument("--sha256", required=True, help="备份时另行保管的摘要")
    for command in (save, load):
        command.add_argument("--to", required=True)
    args = parser.parse_args(argv)
    try:
        result = (backup(args.organization, args.to) if args.action == "backup"
                  else restore(args.archive, args.to, args.sha256))
    except (OSError, sqlite3.Error, ValueError, KeyError, IndexError, TypeError, AttributeError,
            RecursionError, OverflowError):
        parser.error("迁移失败。请核对私有路径、新目标、档案摘要、格式与成员库完整性。")
    print(_json(result))


if __name__ == "__main__":
    main()
