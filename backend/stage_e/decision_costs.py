"""Read a signed cost delivery for the owner's private journal. Never dispatch or sign."""
from contextlib import closing, contextmanager, ExitStack, nullcontext
from functools import wraps
import fcntl
import logging
import os
import re
import sqlite3
import stat
from time import monotonic, sleep
from unicodedata import normalize

from batch2_protocol import Refusal
from verification.review_costs import _label
from verification.review_sources import HEX, Sources, OpenJournal, checksum, directory, encode, offline_db, parse, read
from .project_intent import COSTS, _COST_QUERY, preview


_MAX_FEN = 99_999_999_999


def _check(condition):
    if not condition:
        raise ValueError("成本比较证据不完整或已变化")


def _identity(gid, capsule, months):
    _check(type(gid) is str and re.fullmatch(r"g-[a-f0-9]{10}", gid)
           and type(capsule) is str and HEX.fullmatch(capsule)
           and type(months) is int and 1 <= months <= 120)


def _best(options, budget):
    lowest = options[0]["totalFen"]
    return [o["name"] for o in options if o["totalFen"] == lowest and lowest <= budget]


def check_snapshot(obj) -> None:
    """Check the journal value in isolation. Never use journal data as fresh authority."""
    _check(type(obj) is dict and set(obj) == {"goalId", "capsule", "artifactSha256", "original", "months",
                                            "budgetFen", "options", "best"})
    _identity(obj["goalId"], obj["capsule"], obj["months"])
    budget, options = obj["budgetFen"], obj["options"]
    _check(type(obj["artifactSha256"]) is str and HEX.fullmatch(obj["artifactSha256"])
           and type(obj["original"]) is str and len(obj["original"]) <= 100 and _COST_QUERY.fullmatch(obj["original"])
           and type(budget) is int and 0 <= budget <= _MAX_FEN
           and type(options) is list and 2 <= len(options) <= 32)
    names, order = set(), []
    for item in options:
        _check(type(item) is dict and set(item) == {"name", "source", "totalFen"})
        name = _label(item["name"], 48)
        _label(item["source"], 120)
        key = " ".join(normalize("NFKC", name).casefold().split())
        amount = item["totalFen"]
        _check(key and key not in names and type(amount) is int and 0 <= amount <= _MAX_FEN * (obj["months"] + 2))
        names.add(key)
        order.append((amount, name))
    _check(order == sorted(order) and type(obj["best"]) is list and obj["best"] == _best(options, budget))


def _project(gid, capsule, original, months, raw):
    report = parse(raw)
    _check(report["minMonths"] <= months <= report["maxMonths"])
    options = [dict(name=o["name"], source=o["source"],
                    totalFen=o["upfrontFen"] + months * o["monthlyFen"] + o["exitFen"])
               for o in report["options"]]
    options.sort(key=lambda o: (o["totalFen"], o["name"]))
    band, = [b for b in report["bands"] if b["from"] <= months <= b["through"]]
    result = dict(goalId=gid, capsule=capsule, artifactSha256=checksum(raw), original=original,
                  months=months, budgetFen=report["budgetFen"], options=options, best=band["best"])
    check_snapshot(result)
    return result


def _regular(path):
    info = path.lstat()
    _check(stat.S_ISREG(info.st_mode) and info.st_uid == os.getuid() and info.st_nlink == 1)
    return info.st_dev, info.st_ino


class ReadOverlap(ValueError):
    """The database was stable but a sibling may have opened and closed a WAL."""


def stable_read(read):
    """Repeat a pure read from its entry point. Never wrap signing, writes or dispatch."""
    @wraps(read)
    def run(*args,**kwargs):
        for attempt in range(3):
            try:
                return read(*args,**kwargs)
            except ReadOverlap:
                if attempt==2:
                    raise
                sleep(0.02*(attempt+1))
    return run


@contextmanager
def _reader(path):
    """Use SQLite's active WAL view. A concurrent commit invalidates the whole read."""
    parent_time = directory(path.parent).stat().st_ctime_ns
    identity = _regular(path)
    original_time = path.stat().st_ctime_ns
    def changed_sidecars():
        # Only a quiet WAL transition permits a *new* read. Never reuse partial
        # query results, and never map a writer or a changed main file to this case.
        _check(_regular(path)==identity and path.stat().st_ctime_ns==original_time)
        if os.path.lexists(str(path)+"-journal"):
            raise ValueError("台账写入尚未完成，请核对原单。")
        for suffix in ("-wal","-shm"):
            side=path.with_name(path.name+suffix)
            try:
                _regular(side)
                if suffix=="-wal" and side.lstat().st_size:
                    raise ValueError("台账写入记录正在变化，请核对原单。")
            except FileNotFoundError:
                pass
        raise ReadOverlap("台账读者发生变化，须重新核对。")

    sidecars = {}
    for suffix in ("-wal", "-journal", "-shm"):
        side = path.with_name(path.name + suffix)
        if os.path.lexists(side):
            try:
                sidecars[suffix] = _regular(side)
            except FileNotFoundError:
                changed_sidecars()
    if not sidecars:
        # A normal read-only connection can still create WAL/SHM in an idle WAL database.
        # Only a stable file with no sidecars before AND after can use the offline reader.
        try:
            with offline_db(path) as conn:
                yield conn
        except OpenJournal as exc:
            # A concurrent SELECT can leave an empty WAL open. A transaction, changed
            # database or another database's exception must still abort this operation.
            if exc.path != path:
                raise
            changed_sidecars()
        # offline_db has already checked the file identity, ctime and sidecars.
        # Do not use this snapshot. Only a fresh read of the full evidence may pass.
        if path.parent.stat().st_ctime_ns != parent_time:
            raise ReadOverlap("核对期间记录目录有变化，请稍后重新核对本单。")
        return
    if set(sidecars) != {"-wal", "-shm"}:
        changed_sidecars()
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True, timeout=1)) as conn:
        conn.execute("PRAGMA trusted_schema=OFF")
        conn.execute("PRAGMA query_only=ON")
        version = conn.execute("PRAGMA data_version").fetchone()
        conn.execute("BEGIN")
        yield conn
        conn.rollback()
        if _regular(path)!=identity or conn.execute("PRAGMA data_version").fetchone()!=version:
            raise ValueError("核对时台账已发生变化，请重新查看原单。")
        try:
            intact=all(_regular(path.with_name(path.name + k)) == v for k, v in sidecars.items())
        except FileNotFoundError:
            intact=False
        if not intact:
            changed_sidecars()


class _Live(Sources):
    """Share one transaction per database across all packet checks, including re-reads."""
    def __init__(self, host, stack):
        self.host, self.stack, self.connections = host, stack, {}
        members = host.ports["C"].target
        org = host.scope["org_id"]
        super().__init__(host.root.parent, host.project, None if org == "local" else members.root)
        _check(self.costs and self.registry == members.registry_path(org) and self.scope == host.scope
               and self.base == host.roster_ref and self.authority["deliberations"] == host.scope
               and self.authority["reviewer"] == host.trusted_reviewer
               and self.authority["rehearsal"] is host.rehearsal)

    def db(self, path):
        _check(self.host.check_discussion_grant() is True)
        if path not in self.connections:
            self.connections[path] = self.stack.enter_context(_reader(path))
        return nullcontext(self.connections[path])


def _settled(s, meta):
    from verification.review_sources import digest
    expected = []
    for unit in meta["delegation"]["history"]:
        candidate = s.record("candidate", unit["bundle"]["candidate_ref"])
        receipt = s.record("receipt", candidate["receipt_ref"])
        expected.append((unit["invocation_id"], digest(receipt["key"]), receipt["request_hash"],
                         receipt["provider_id"], digest(receipt), "execution", "steps", 1, 1))
    with s.db(s.w / "private/budget-ledger.sqlite3") as db:
        rows = db.execute("""SELECT invocation, scope_hash, l.request_hash, receipt, payload_hash,
                                    pool_id, unit, amount, actual
            FROM leases l JOIN resource_lines USING(lease_id) JOIN resource_scope s USING(lease_id)
            WHERE goal_id=? AND status='settled' AND pending=0 AND conflict IS NULL AND l.request_hash=s.request_hash
            ORDER BY invocation""", (meta["goalId"],)).fetchall()
        _check(rows == sorted(expected) and db.execute(
            "SELECT settled,spent,unknown_usage FROM totals").fetchall() == [(len(expected), 0, 0)])


def _capsule(folder, meta, capsule):
    from .continuity.capsule import verify_chain, compute_integrity, list_capsules
    root = directory(folder / "continuity")
    seq = meta["capsule"]["seq"]
    _check(type(seq) is int and seq >= 1)
    name = f"{seq:06d}-{capsule}.json"
    head = read(root / "HEAD", 1024)
    _check(parse(head) == dict(seq=seq, integrity=capsule, capsule=name))
    directory(root / "capsules")
    for path in list_capsules(root):
        _regular(path)
    _regular(root / "ledger.jsonl")
    archive = directory(root / "archive")
    if os.path.lexists(archive / "index.jsonl"):
        for line in read(archive / "index.jsonl").splitlines():
            entry = parse(line)
            _check(re.fullmatch(r"[^/.][^/]*", entry["file"]))
            _regular(archive / entry["file"])
    chain = verify_chain(root)
    _check(chain["ok"] and chain["capsules"] + chain["archived"] == chain["ledger_entries"] == seq)
    c = parse(read(root / "capsules" / name))
    _check(c["integrity"] == capsule == compute_integrity(c) and c["seq"] == seq
           and c["goal_id"] == meta["goalId"] and c["goal"]["text"] == meta["text"]
           and c["plan"]["structure"]["digest"] == meta["delegation"]["plan"])
    wb = c["workbench"]
    _check(wb["status"] == "completed" and wb["paused"] is False and wb["executionMode"] == "delegated"
           and wb["kernelStateDigest"] == meta["kernelState"]["stateDigest"])
    fingerprints = {f["ref"]: f["sha256"] for f in wb["sourceFingerprints"]}
    for path, key in (("kernel-plan.json", "kernelPlan"), ("kernel-state.json", "kernelState")):
        raw = read(folder / path, 32 * 1024 * 1024)
        _check(checksum(raw) == fingerprints[path] and encode(parse(raw)) == encode(meta[key]))
    receipts = meta["receipts"]
    expected = {k: {p: r.get(p) for p in ("invocationId", "status", "sandbox", "peakTreeRssKb", "durationMs")}
                for k, r in receipts.items()}
    _check(encode(expected) == encode(wb["receipts"]) and {s["id"] for s in c["steps"]} == set(receipts)
           and all(s["state"] == "done" and s["attempts"] == 1 for s in c["steps"]))
    artifacts = [dict(a, role="unit-output", present=True) for r in receipts.values() for a in r["artifacts"]]
    _check(sorted(map(encode, artifacts)) == sorted(map(encode, c["artifacts"])))
    return c, chain, head


def _report(host, folder, report, meta, c, chain):
    from .continuity.verify import REPORT_SCHEMA, TARGET_MEMORY_BYTES, check_budget
    from .handoff import cost_facts
    from .project_acceptance import _passed

    marker = {"ownerRequested", "automaticDeliveryCheck"} & set(report)
    _check(marker == {"ownerRequested"} or (marker == {"automaticDeliveryCheck"} and hasattr(host, "auto_flow")))
    trial = getattr(host.workbench, "trial", None)
    if trial is not None:
        _check(trial.matches(report) and trial.intact())
    _check(report[next(iter(marker))] is True and report["schema"] == REPORT_SCHEMA
           and _passed(report, c["integrity"]) and report["failing"] == []
           and encode(report["capsule"]) == encode(dict(seq=c["seq"], integrity=c["integrity"]))
           and report["overall"] == "task_and_integrity_passed"
           and encode(report["taskVerdict"]) == encode(dict(passed=True, status="completed", reasons=[]))
           and encode(report["integrityVerdict"]) == encode(dict(passed=True, sourceVerdict="PASS", failing=[]))
           and type(report["generated_at"]) is int and report["generated_at"] >= c["created_at"])
    checks = report["checks"]
    _check([row["name"] for row in checks] == ["capsule_chain_integrity", "capsule_no_secrets",
           "command:state-readable", "resources", "authorization_boundary", "budget"]
           and all(row["status"] == "pass" for row in checks))
    _check((trial is not None) == ("mode" in checks[4]))
    _check(checks[0] == dict(chain, name="capsule_chain_integrity", status="pass")
           and checks[1]["hits"] == [] and checks[4]["violations"] == []
           and checks[5] == dict(check_budget(c["budget"]), name="budget"))
    run, = report["runs"]
    _check(run["name"] == "state-readable" and run["timed_out"] is checks[2]["timed_out"] is False
           and run["exit_code"] == checks[2]["exit_code"] == checks[2]["expect_exit"] == 0
           and run["argv"][-3:] == ["-c", "import json,sys;json.load(open(sys.argv[1]))",
                                    str(folder / "kernel-plan.json")]
           and checks[3]["problems"] == [] and checks[3]["memory_target_bytes"] == TARGET_MEMORY_BYTES
           and checks[3]["total_wall_ms"] == run["wall_ms"]
           and checks[3]["peak_tree_rss_bytes"] == run["peak_tree_rss_bytes"] <= checks[3]["memory_target_bytes"]
           and checks[3]["peak_tree_processes"] == run["peak_tree_processes"])
    wb = report["workbench"]
    rows = meta["receipts"].values()
    _check(wb["runtimeReceipts"] == len(rows) and wb["cost"] == cost_facts(meta)
           and wb["extraPaidSpendUsd"] == 0 and wb["sandboxes"] == sorted({str(r.get("sandbox")) for r in rows})
           and wb["totalUnitDurationMs"] == sum(r.get("durationMs") or 0 for r in rows)
           and wb["maxUnitPeakTreeRssKb"] == max(r.get("peakTreeRssKb") or 0 for r in rows)
           and wb["sandboxedReceipts"] == sum(str(r.get("sandbox")).startswith("bwrap") for r in rows))


def _read(host, folder, gid, capsule, months):
    from verification.review_packet import _packet
    from .project_jobs import proposal
    from .project_verification import evidence_current

    meta_raw = read(folder / "meta.json", 32 * 1024 * 1024)
    meta = parse(meta_raw)
    _check(meta["goalId"] == gid and meta["delegation"]["coreScope"] == host.scope
           and meta["status"] == "completed" and meta["capsule"]["integrity"] == capsule
           and meta["executionMode"] == "delegated" and meta["paused"] is False
           and not any(d["state"] == "pending" for d in meta["decisions"].values())
           and evidence_current(host, meta))
    host._check_goal(gid)
    with ExitStack() as stack:
        s = _Live(host, stack)
        plan = s.plans[s.base]
        _check(preview(host, meta["text"])[1] == s.base and meta["proposal"] == proposal(s.base, plan, gid)
               and plan["costBasis"]["minMonths"] <= months <= plan["costBasis"]["maxMonths"])
        report = read(folder / "verification-report.json")
        c, chain, head = _capsule(folder, meta, capsule)
        _report(host, folder, parse(report), meta, c, chain)
        goal, = _packet(s)["goals"]
        _check(goal["goal"] == gid and goal["plan"] == s.base and goal["units"][-1]["output"] == "COSTS.json")
        _settled(s, meta)
        for item in s.items:
            _check(checksum(read(s.project / item["path"], 8192)) == item["sha256"])
        output = read(folder / "files" / "work" / gid / "COSTS.json")
        _check(output == s.cost_report and read(folder / "verification-report.json") == report
               and read(folder / "continuity/HEAD", 1024) == head
               and read(folder / "meta.json", 32 * 1024 * 1024) == meta_raw)
        result = _project(gid, capsule, meta["text"], months, output)
    host._check_goal(gid)
    trial = getattr(host.workbench, "trial", None)
    if trial is not None:
        _check(trial.intact())
    _check(host.check_discussion_grant() is True)
    return result


def _shared(stream, timeout=0.25):
    """A restart may still hold the goal lock for a brief automatic check."""
    deadline = monotonic() + timeout
    while True:
        try:
            fcntl.flock(stream, fcntl.LOCK_SH | fcntl.LOCK_NB)
            return
        except BlockingIOError:
            remaining = deadline - monotonic()
            if remaining <= 0:
                raise
            sleep(min(0.01, remaining))


def snapshot(host, gid: str, capsule: str, months: int) -> dict:
    """A short shared goal lock prevents a simultaneous recheck from replacing the report."""
    _identity(gid, capsule, months)
    try:
        if not hasattr(host, "deliberations") or host.check_discussion_grant() is not True:
            raise Refusal("OWNER_GRANT_REQUIRED")
        _check(host.approved_options == {COSTS: host.roster_ref})
        folder = directory(host.workbench.gdir(gid))
        _check(folder == host.root.parent / "goals" / gid)
        lock = folder / ".command.lock"
        identity = _regular(lock)
        with os.fdopen(os.open(lock, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), "rb") as stream:
            _shared(stream)
            info = os.fstat(stream.fileno())
            _check((info.st_dev, info.st_ino) == identity == _regular(lock))
            result = _read(host, folder, gid, capsule, months)
            _check(_regular(lock) == identity)
            return result
    except (ImportError, OSError, sqlite3.Error, ValueError, TypeError, AttributeError, IndexError,
            KeyError, OverflowError, RecursionError, StopIteration, RuntimeError) as error:
        logging.debug("Unable to confirm quoted costs (%s)", type(error).__name__)
        raise ValueError("成本比较证据不可用，请核对当前授权与已核验的交付。") from None
