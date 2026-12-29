from __future__ import annotations
from .common import (
    MemberError, Path, SCHEMA_VERSION, _json, _json_read, os, sqlite3, uuid,
)


class DatabaseMixin:
    def __init__(self, db_path: str | Path):
        self.path = Path(db_path).expanduser().absolute()
        self.path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        parent_stat = self.path.parent.stat()
        if parent_stat.st_uid != os.getuid() or parent_stat.st_mode & 0o077:
            raise MemberError("member database directory must be owned by this user and private")
        if self.path.is_symlink():
            raise MemberError("member database may not be a symlink")
        if self.path.exists():
            st = self.path.stat()
            if st.st_uid != os.getuid() or st.st_mode & 0o077:
                raise MemberError("member database must be owned by this user and private")
        else:
            try:
                fd = os.open(self.path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
            except FileExistsError:
                st = self.path.lstat()
                if self.path.is_symlink() or st.st_uid != os.getuid() or st.st_mode & 0o077:
                    raise MemberError("invalid concurrent registry")
            else:
                os.close(fd)
        self._identity = self.path.stat()
        self._initialize()

    def _connect(self) -> sqlite3.Connection:
        current = self.path.lstat()
        parent = self.path.parent.stat()
        if (not os.path.samestat(self._identity, current) or self.path.is_symlink()
                or current.st_uid != os.getuid() or current.st_mode & 0o077
                or parent.st_uid != os.getuid() or parent.st_mode & 0o077):
            raise MemberError("member database changed or is not private")
        # Creation is confined to __init__. A lost file must never silently start a new ledger.
        db = sqlite3.connect(self.path.as_uri() + "?mode=rw", uri=True, timeout=10, isolation_level=None)
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA foreign_keys=ON")
        db.execute("PRAGMA busy_timeout=10000")
        return db

    def _initialize(self) -> None:
        db = self._connect()
        try:
            tables = {row[0] for row in db.execute(
                "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'")}
            if "metadata" in tables:
                row = db.execute("SELECT value FROM metadata WHERE key='schema_version'").fetchone()
                if not row or int(row[0]) != SCHEMA_VERSION:
                    raise MemberError("unsupported or unversioned member registry schema")
            elif tables:
                raise MemberError("unversioned member registry schema")
            db.execute("PRAGMA journal_mode=WAL")
            schema_sql = """
                CREATE TABLE IF NOT EXISTS lease_versions (
                    project_id TEXT, goal_ref TEXT, unit_ref TEXT, fence INTEGER,
                    revision INTEGER NOT NULL, assignment_ref TEXT NOT NULL,
                    PRIMARY KEY(project_id,goal_ref,unit_ref,fence)
                );
                CREATE TABLE IF NOT EXISTS metadata (
                    key TEXT PRIMARY KEY, value TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS members (
                    member_id TEXT PRIMARY KEY,
                    member_kind TEXT NOT NULL CHECK(member_kind IN ('formal','temporary')),
                    display_name TEXT NOT NULL,
                    purpose TEXT NOT NULL DEFAULT '',
                    status TEXT NOT NULL CHECK(status IN ('candidate','active','dormant','paused','retired','reclaimed')),
                    cohort_id TEXT,
                    parent_member_id TEXT REFERENCES members(member_id),
                    profile_json TEXT NOT NULL DEFAULT '{}',
                    created_at REAL NOT NULL,
                    updated_at REAL NOT NULL,
                    version INTEGER NOT NULL DEFAULT 1
                );
                CREATE TABLE IF NOT EXISTS seats (
                    seat_id TEXT PRIMARY KEY,
                    label TEXT NOT NULL,
                    purpose TEXT NOT NULL DEFAULT '',
                    status TEXT NOT NULL DEFAULT 'active' CHECK(status IN ('active','paused','retired')),
                    created_at REAL NOT NULL
                );
                CREATE TABLE IF NOT EXISTS assignments (
                    assignment_id TEXT PRIMARY KEY,
                    member_id TEXT NOT NULL REFERENCES members(member_id),
                    seat_id TEXT REFERENCES seats(seat_id),
                    project_id TEXT NOT NULL,
                    goal_ref TEXT,
                    unit_ref TEXT,
                    authority_ref TEXT NOT NULL,
                    scope_json TEXT NOT NULL,
                    status TEXT NOT NULL CHECK(status IN ('active','paused','handed_off','ended','revoked')),
                    predecessor_id TEXT REFERENCES assignments(assignment_id),
                    created_at REAL NOT NULL,
                    started_at REAL,
                    ended_at REAL
                );
                CREATE INDEX IF NOT EXISTS assignments_project_member
                    ON assignments(project_id, member_id, status);
                CREATE INDEX IF NOT EXISTS assignments_task
                    ON assignments(project_id, goal_ref, unit_ref, status);
                CREATE TABLE IF NOT EXISTS member_events (
                    event_id TEXT PRIMARY KEY,
                    member_id TEXT NOT NULL REFERENCES members(member_id),
                    event_type TEXT NOT NULL,
                    actor_ref TEXT NOT NULL,
                    source_ref TEXT,
                    at REAL NOT NULL,
                    detail_json TEXT NOT NULL DEFAULT '{}'
                );
                CREATE TABLE IF NOT EXISTS responsibility_facts (
                    fact_id TEXT PRIMARY KEY,
                    assignment_id TEXT NOT NULL REFERENCES assignments(assignment_id),
                    member_id TEXT NOT NULL REFERENCES members(member_id),
                    project_id TEXT NOT NULL,
                    goal_ref TEXT NOT NULL,
                    unit_ref TEXT,
                    runtime_id TEXT,
                    model_id TEXT,
                    event_type TEXT NOT NULL,
                    source_system TEXT NOT NULL,
                    source_ref TEXT NOT NULL,
                    evidence_json TEXT NOT NULL,
                    outcome TEXT,
                    occurred_at REAL NOT NULL,
                    recorded_at REAL NOT NULL,
                    fence INTEGER,
                    late INTEGER NOT NULL DEFAULT 0,
                    related_member_id TEXT REFERENCES members(member_id),
                    detail_json TEXT NOT NULL DEFAULT '{}',
                    UNIQUE(source_system, source_ref, event_type)
                );
                CREATE INDEX IF NOT EXISTS responsibility_project_task
                    ON responsibility_facts(project_id, goal_ref, unit_ref, occurred_at);
                CREATE INDEX IF NOT EXISTS responsibility_member
                    ON responsibility_facts(member_id, project_id, occurred_at);
                CREATE TABLE IF NOT EXISTS leases (
                    project_id TEXT NOT NULL,
                    goal_ref TEXT NOT NULL,
                    unit_ref TEXT NOT NULL,
                    fence INTEGER NOT NULL,
                    assignment_id TEXT NOT NULL REFERENCES assignments(assignment_id),
                    member_id TEXT NOT NULL REFERENCES members(member_id),
                    runtime_id TEXT NOT NULL,
                    model_id TEXT NOT NULL,
                    state TEXT NOT NULL CHECK(state IN ('active','returned','expired','transferred','revoked')),
                    token_hash TEXT,
                    acquired_at REAL NOT NULL,
                    expires_at REAL NOT NULL,
                    updated_at REAL NOT NULL,
                    PRIMARY KEY(project_id, goal_ref, unit_ref)
                );
                CREATE TABLE IF NOT EXISTS lease_history (
                    project_id TEXT NOT NULL,
                    goal_ref TEXT NOT NULL,
                    unit_ref TEXT NOT NULL,
                    fence INTEGER NOT NULL,
                    assignment_id TEXT NOT NULL REFERENCES assignments(assignment_id),
                    member_id TEXT NOT NULL REFERENCES members(member_id),
                    runtime_id TEXT NOT NULL,
                    model_id TEXT NOT NULL,
                    state TEXT NOT NULL,
                    acquired_at REAL NOT NULL,
                    expires_at REAL NOT NULL,
                    ended_at REAL,
                    related_member_id TEXT REFERENCES members(member_id),
                    PRIMARY KEY(project_id, goal_ref, unit_ref, fence)
                );
                CREATE TABLE IF NOT EXISTS experiences (
                    experience_id TEXT PRIMARY KEY,
                    member_id TEXT NOT NULL REFERENCES members(member_id),
                    project_id TEXT NOT NULL,
                    method TEXT NOT NULL,
                    applies_to_json TEXT NOT NULL,
                    conditions TEXT NOT NULL,
                    counterexamples TEXT NOT NULL,
                    outcome TEXT NOT NULL CHECK(outcome IN ('useful','failure','mixed','unknown')),
                    confidence_bps INTEGER NOT NULL CHECK(confidence_bps BETWEEN 0 AND 10000),
                    model_scope TEXT NOT NULL,
                    evidence_json TEXT NOT NULL,
                    status TEXT NOT NULL CHECK(status IN ('candidate','confirmed','rejected','retracted','corrected')),
                    created_at REAL NOT NULL,
                    updated_at REAL NOT NULL,
                    correction_of TEXT REFERENCES experiences(experience_id)
                );
                CREATE INDEX IF NOT EXISTS experiences_scope
                    ON experiences(member_id, project_id, status);
                CREATE TABLE IF NOT EXISTS experience_reviews (
                    review_id TEXT PRIMARY KEY,
                    experience_id TEXT NOT NULL REFERENCES experiences(experience_id),
                    reviewer_member_id TEXT NOT NULL REFERENCES members(member_id),
                    decision TEXT NOT NULL CHECK(decision IN ('confirm','reject','retract','correct')),
                    confidence_bps INTEGER,
                    evidence_fact_id TEXT,
                    reason_ref TEXT,
                    at REAL NOT NULL
                );
            """
            db.executescript(
                "BEGIN IMMEDIATE;\n" + schema_sql +
                "\nINSERT OR IGNORE INTO metadata(key,value) VALUES('schema_version','" +
                str(SCHEMA_VERSION) + "');\nCOMMIT;"
            )
        except Exception:
            if db.in_transaction:
                db.rollback()
            raise
        finally:
            db.close()
        os.chmod(self.path, 0o600)

    @staticmethod
    def _member(row: sqlite3.Row) -> dict:
        return {
            "member_id": row["member_id"], "kind": row["member_kind"],
            "display_name": row["display_name"], "purpose": row["purpose"],
            "status": row["status"], "cohort_id": row["cohort_id"],
            "parent_member_id": row["parent_member_id"],
            "profile": _json_read(row["profile_json"], {}),
            "created_at": row["created_at"], "updated_at": row["updated_at"],
            "version": row["version"],
        }

    def _fact(self, row: sqlite3.Row) -> dict:
        return {
            "fact_id": row["fact_id"], "assignment_id": row["assignment_id"],
            "member_id": row["member_id"], "project_id": row["project_id"],
            "goal_ref": row["goal_ref"], "unit_ref": row["unit_ref"],
            "runtime_id": row["runtime_id"], "model_id": row["model_id"],
            "event_type": row["event_type"], "source_system": row["source_system"],
            "source_ref": row["source_ref"], "evidence": _json_read(row["evidence_json"], []),
            "outcome": row["outcome"], "occurred_at": row["occurred_at"],
            "recorded_at": row["recorded_at"], "fence": row["fence"],
            "late": bool(row["late"]), "related_member_id": row["related_member_id"],
            "details": _json_read(row["detail_json"], {}),
        }

    @staticmethod
    def _event(db: sqlite3.Connection, member_id: str, event_type: str,
               actor_ref: str, source_ref: str | None, now: float, details: dict | None = None) -> None:
        db.execute("INSERT INTO member_events VALUES(?,?,?,?,?,?,?)",
                   ("mev_" + uuid.uuid4().hex, member_id, event_type, actor_ref,
                    source_ref, now, _json(details or {})))
