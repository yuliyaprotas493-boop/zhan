"""Explicit local SHA256SUMS orders. One private root per approved project snapshot."""
from contextlib import contextmanager
from contextvars import ContextVar
import errno
import fcntl
import json
import os
import re
import stat
import time
from hashlib import file_digest, sha256
from pathlib import Path
from tempfile import NamedTemporaryFile

from batch2_protocol import Refusal, digest
from stage_g.dispatch import Appointment, run_digest
from .project_host import ProjectHost
from .project_intent import COSTS, DUPLICATES, HANDOVER, OBJECTIVE
from .project_jobs import MAX_BINARY, jobs, run_for, safe_path


def _rename_new(source,target):
    """Atomically publish a staged file or directory without replacing an existing entry."""
    import ctypes
    rename=getattr(ctypes.CDLL(None,use_errno=True),"renameat2",None)
    if rename is None:
        raise OSError(errno.ENOTSUP,"需要原子创建文件的能力")
    if rename(-100,os.fsencode(source),-100,os.fsencode(target),1):  # AT_FDCWD, RENAME_NOREPLACE
        code=ctypes.get_errno()
        raise OSError(code,os.strerror(code))


def _new_file(path, data):
    """Publish a fully synced, single-link file. A crash cannot leave a second link."""
    if getattr(os,"O_TMPFILE",0):
        try:
            fd=os.open(path.parent,os.O_TMPFILE|os.O_WRONLY|os.O_NOFOLLOW,0o600)
            with os.fdopen(fd,"wb") as tmp:
                tmp.write(data)
                tmp.flush()
                os.fsync(fd)
                # Linux linkat(AT_SYMLINK_FOLLOW) publishes the still-anonymous inode.
                os.link(f"/proc/self/fd/{fd}",path,src_dir_fd=fd,follow_symlinks=True)
            return
        except OSError as exc:
            if exc.errno not in (errno.EOPNOTSUPP,errno.EISDIR,errno.ENOENT,errno.EPERM,errno.EINVAL,errno.EXDEV):
                raise
    # Some Linux volumes lack O_TMPFILE, or procfs may be unavailable. Never use
    # replace() on an existing decision. Keep a pre-commit temp outside the new goal.
    isolated=path.name=="mandate.json" or path.parent.name in ("trial-requests","review-requests","engineering-requests")
    staging=path.parent.parent if isolated else path.parent
    tmp=NamedTemporaryFile(dir=staging,delete=False)
    published=False
    try:
        with tmp:
            tmp.write(data)
            tmp.flush()
            os.fsync(tmp.fileno())
        _rename_new(tmp.name,path)
        published=True
    finally:
        if not published:
            os.unlink(tmp.name)


def _publish(path, value):
    """Durably publish once. Never replace an existing record, even after a race."""
    data = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()
    try:
        _new_file(path,data)
    except FileExistsError:
        if path.is_symlink() or path.read_bytes() != data:
            raise Refusal("RECORD_CONFLICT")
    fd = os.open(path.parent, os.O_DIRECTORY | os.O_RDONLY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


_read_only=ContextVar("verify_content_records",default=False)


def records_read_only():
    return _read_only.get()


@contextmanager
def read_only_records():
    """Allow existing record references to be recomputed, never backfill a missing proof."""
    token=_read_only.set(True)
    try:
        yield
    finally:
        _read_only.reset(token)


def _stored(path,ref):
    """A content-addressed wake-up or replay must not write temporary files."""
    try:
        fd=os.open(path,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK)
    except FileNotFoundError:
        return False
    except OSError:
        if path.is_symlink():
            raise Refusal("RECORD_CONFLICT") from None
        raise
    try:
        before=os.fstat(fd)
        if not stat.S_ISREG(before.st_mode):
            raise Refusal("RECORD_CONFLICT")
        with os.fdopen(fd,"rb",closefd=False) as src:
            measured=file_digest(src,"sha256").hexdigest()
        after=path.lstat()
        if (measured!=ref or not os.path.samestat(before,after)
                or before.st_mtime_ns!=after.st_mtime_ns or before.st_size!=after.st_size):
            raise Refusal("RECORD_CONFLICT")
        return True
    finally:
        os.close(fd)


class _Records:
    def __init__(self, root):
        self.path = root / "records"
        if _read_only.get():
            if not self.path.is_dir():
                raise Refusal("MISSING_RECORD_ROOT")
        else:
            self.path.mkdir(mode=0o700, exist_ok=True)
        if self.path.is_symlink():
            raise Refusal("INVALID_RECORD_ROOT")

    def store(self, kind, obj):
        ref = digest([kind, obj])
        if _stored(self.path/ref,ref):
            return ref
        if _read_only.get():
            raise Refusal("MISSING_RECORD")
        _publish(self.path / ref, [kind, obj])
        return ref

    def read(self, ref):
        if not isinstance(ref, str) or not re.fullmatch("[a-f0-9]{64}", ref):
            raise Refusal("INVALID_REFERENCE")
        with os.fdopen(os.open(self.path / ref, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), "rb") as f:
            if not stat.S_ISREG(os.fstat(f.fileno()).st_mode):
                raise Refusal("INVALID_RECORD")
            row = json.load(f)
        if digest(row) != ref or not isinstance(row, list) or len(row) != 2:
            raise Refusal("RECORD_CHANGED")
        return row

    def resolve(self, ref):
        return self.read(ref)[1]


def _inventory(project, records):
    def fail(exc):
        raise exc

    entries = []
    for folder, dirs, files, fd in os.fwalk(project, onerror=fail, follow_symlinks=False):
        for name in dirs:
            safe_path(str((Path(folder) / name).relative_to(project)))
            if not stat.S_ISDIR(os.stat(name, dir_fd=fd, follow_symlinks=False).st_mode):
                raise Refusal("INVALID_DIRECTORY")
        for name in files:
            path = safe_path(str((Path(folder) / name).relative_to(project)))
            if len(entries) >= 99:
                raise Refusal("INVALID_INVENTORY")
            info = os.stat(name, dir_fd=fd, follow_symlinks=False)
            if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or info.st_size > MAX_BINARY:
                raise Refusal("INVALID_SOURCE")
            with os.fdopen(os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=fd), "rb") as f:
                if os.fstat(f.fileno()) != info:
                    raise Refusal("SOURCE_CHANGED")
                data = f.read(MAX_BINARY + 1)
            if len(data) != info.st_size:
                raise Refusal("SOURCE_CHANGED")
            descriptor = dict(path=path, sha256=sha256(data).hexdigest())
            ref = records.store("source", dict(text=json.dumps(descriptor, sort_keys=True)))
            entries.append(dict(ref=ref, **descriptor))
    if not entries:
        raise Refusal("INVALID_INVENTORY")
    return sorted(entries, key=lambda item: item["path"])


def _lanes(files):
    """Size a new order once. Reopening must preserve participant bindings."""
    try:
        cpus = len(os.sched_getaffinity(0))
    except (AttributeError, OSError):
        cpus = getattr(os, "process_cpu_count", os.cpu_count)() or 1
    try:
        quota, period = Path("/sys/fs/cgroup/cpu.max").read_text().split()
        if quota != "max":
            cpus = min(cpus, int(quota) // int(period))
    except FileNotFoundError:
        return max(1, min(files, cpus, 4))  # No cgroup v2 quota interface. Use process affinity.
    except (OSError, ValueError, ZeroDivisionError):
        cpus = 1
    return max(1, min(files, cpus, 4))


class _LocalOrders(ProjectHost):
    """Bind each approved budget share before Workbench can create a workspace."""
    def _submit_plan(self, plan_ref, plan, request_id, *, original=None):
        if not isinstance(request_id, str) or not re.fullmatch(r"[a-zA-Z0-9._:-]{1,128}", request_id):
            raise ValueError("invalid request id")
        if self.plan(plan_ref) != plan:
            raise Refusal("UNAUTHORIZED_PLAN")
        assigned = getattr(self, "mandated_objective", None)
        if assigned:
            from .project_intent import match_objective
            if plan["objective"] != assigned or (original is not None and
                                                 match_objective(self, original) != assigned):
                raise Refusal("UNAUTHORIZED_PLAN")
        claims = self.root / "orders"
        claims.mkdir(mode=0o700, exist_ok=True)
        fd = os.open(claims, os.O_DIRECTORY | os.O_RDONLY | os.O_NOFOLLOW)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX)
            if HANDOVER in self.approved_options or COSTS in self.approved_options:
                from .project_queue import check_claims
                check_claims(self, plan_ref, request_id)
            for claim in claims.iterdir():
                if not re.fullmatch("[a-f0-9]{64}", claim.name):
                    continue  # an interrupted atomic publish may leave a temporary file
                if claim.is_symlink() or (claim.name == plan_ref) != (json.loads(claim.read_bytes()) == request_id):
                    raise Refusal("REQUEST_ALREADY_BOUND")
            if not (claims / plan_ref).exists():
                _publish(claims / plan_ref, request_id)
        finally:
            os.close(fd)
        return super()._submit_plan(plan_ref, plan, request_id, original=original)


def _quote_basis(project, entries):
    from .costs import MAX_QUOTE, parse
    from .project_sources import read_source
    return parse({item["path"]: read_source(project, item, MAX_QUOTE) for item in entries})


def open_project(root: Path, project: Path, objective: str, *, duplicates=False, organization=None,
                 handover_check=False, compare_costs=False, development=None) -> ProjectHost:
    """Bind an explicit local order. Reopening cannot silently authorize a new tree."""
    if type(duplicates) is not bool or objective in (DUPLICATES, HANDOVER):
        raise ValueError("duplicates requires a separate primary objective")
    if type(handover_check) is not bool or (handover_check and (not duplicates or objective != OBJECTIVE)):
        raise ValueError("handover requires both default single orders")
    if (type(compare_costs) is not bool or (objective == COSTS) != compare_costs
            or (compare_costs and duplicates)):
        raise ValueError("cost comparison requires a separate grant")
    if development is not None:
        from .development import validate_config, DevelopmentHost
        validate_config(development)
        if duplicates or handover_check or compare_costs:
            raise ValueError("development requires a separate project grant")
    root = Path(root).resolve()
    project = Path(project).resolve(strict=True)
    if (not isinstance(objective, str) or not objective.strip() or not project.is_dir()
            or root.is_relative_to(project) or project.is_relative_to(root)):
        raise ValueError("require objective and disjoint private and project directories")
    root.mkdir(mode=0o700, parents=True, exist_ok=True)
    records = _Records(root)
    order = root / "order.json"
    revoked = root / "REVOKED"
    if os.path.lexists(revoked) or order.is_symlink():
        raise Refusal("UNAUTHORIZED_PLAN")
    if not order.exists():
        if (root / "private").exists() or (root / "goals").exists():
            raise Refusal("MISSING_ORDER")
        entries = _inventory(project, records)
        if compare_costs:
            basis = _quote_basis(project, entries)
    from .roster import prepare, WORKERS, LEAD
    prior = records.read(json.loads(order.read_bytes()))[1] if order.exists() else None
    home, org, db = prepare(root, project, organization, prior)
    pid = "p-" + digest(str(project) if organization is None else [str(project), str(root)])[:24]
    expected = dict(org_id=org, project_id=pid, project_root_digest=digest(str(project)))
    lead = LEAD
    if not order.exists():
        available = [mid for mid in WORKERS if db.get_member(mid)["status"] == "active"]
        if not available or db.get_member(lead)["status"] != "active":
            raise Refusal("MEMBER_INACTIVE")
        chosen = available[:_lanes(len(entries))]
        index = records.store("source", dict(text=json.dumps({"index": True})))
        primary = dict(**expected, objective=objective, inventory=entries,
                       policy_version=1, index_ref=index, lanes=len(chosen), worker_ids=chosen)
        if development is not None:
            primary["development"] = development
        if compare_costs:
            primary.update(report="costs", costBasis=basis)
        if duplicates:
            snapshot = primary.copy()
            primary["duplicates_ref"] = records.store("plan", dict(snapshot, objective=DUPLICATES, report="duplicates"))
            if handover_check:
                primary["handover_ref"] = records.store("plan", dict(snapshot, objective=HANDOVER, report="handover"))
        _publish(order, records.store("plan", primary))
    base = json.loads(order.read_bytes())
    kind, plan = records.read(base)
    if (kind != "plan" or plan["objective"] != objective or plan.get("development") != development
            or ("report" in plan) != compare_costs
            or ("costBasis" in plan) != compare_costs
            or ("duplicates_ref" in plan) != duplicates or ("handover_ref" in plan) != handover_check
            or any(plan[k] != v for k, v in expected.items())):
        raise Refusal("UNAUTHORIZED_PLAN")
    if compare_costs and (plan["report"] != "costs" or digest(plan["costBasis"]) != digest(
            _quote_basis(project, plan["inventory"]))):
        raise Refusal("CHANGED_COST_BASIS")
    if type(plan.get("lanes")) is not int or not 1 <= plan["lanes"] <= min(4, len(plan["inventory"])):
        raise Refusal("INVALID_LANES")
    workers = plan.get("worker_ids", WORKERS[:plan["lanes"]])
    if (len(set(workers)) != plan["lanes"] or len(workers) != plan["lanes"]
            or not set(workers).issubset(WORKERS)):
        raise Refusal("INVALID_TEAM")
    options = {objective: base} if development is None else {}
    plans = {base: plan}
    snapshot = {k: v for k, v in plan.items() if k not in ("duplicates_ref", "handover_ref")}
    for name, report in ((DUPLICATES, "duplicates"), (HANDOVER, "handover")):
        if report + "_ref" not in plan:
            continue
        ref = plan[report + "_ref"]
        derived = dict(snapshot, objective=name, report=report)
        if records.read(ref) != ["plan", derived]:
            raise Refusal("UNAUTHORIZED_PLAN")
        options[name] = ref
        plans[ref] = derived
    tasks = {ref: jobs(data) for ref, data in plans.items()}
    hashes = {ref: digest(data) for ref, data in plans.items()}

    def register(ref):
        if development is None or not allowed(expected, base):
            raise Refusal("NO_DEVELOPMENT_GRANT")
        candidate = records.resolve(ref)
        if (candidate.get("source") != base or candidate.get("policy_version") != 1
                or any(candidate.get(k) != v for k,v in expected.items())
                or candidate.get("lanes") != plan["lanes"] or "inventory" in candidate
                or len(candidate["jobs"]) > development["files"]):
            raise Refusal("INVALID_CHANGE_PLAN")
        tasks[ref] = jobs(candidate)
        hashes[ref] = digest(candidate)
        plans[ref] = candidate

    def allowed(scope, candidate):
        return (scope == expected and candidate in plans and not os.path.lexists(revoked)
                and not order.is_symlink() and json.loads(order.read_bytes()) == base)

    def selected(gid, *, appointment=False):
        # Single-order hosts only need to read the full goal when assigning work.
        if not duplicates and not compare_costs and development is None and not appointment:
            if not allowed(host.scope, base):
                raise Refusal("UNAUTHORIZED_PLAN")
            return base
        meta = host.workbench.meta(gid)
        first = meta["proposal"]["units"][0]["run"]["input"]
        ref = first["plan_ref"]
        if (meta["goalId"] != gid or meta["delegation"]["coreScope"] != expected
                or not allowed(host.scope, ref) or first["plan_hash"] != hashes[ref]):
            raise Refusal("UNAUTHORIZED_PLAN")
        return ref

    def matches(ticket, ref):
        job = tasks[ref].get(ticket.unit_id)
        return job and ticket.run_digest == run_digest(run_for(ref, hashes[ref], ticket.goal_id, job))

    def cancelled(ticket):
        try:
            return not matches(ticket, selected(ticket.goal_id))
        except (Refusal, KeyError, OSError, ValueError):
            return True

    def authorize(role, message):
        k = message["key"]
        if k["org_id"] != org or k["project_id"] != pid or k["revision"] != 1:
            return False
        if development is not None:
            if (role, message["op"]) in {("B","lookup"), ("B","settle"), ("B","hold"), ("B","release"), ("C","release")}:
                return True
            if not allowed(expected,base):
                return False
            if k["unit_id"].startswith("proposal-"):
                return host.changes.allow_proposal(k)
            bound = selected(k["goal_id"])
            return bound != base and k["unit_id"] in tasks[bound] and host.changes.allow_work(k, bound)
        if k["unit_id"] not in tasks[base]:
            return False
        # Final accounting and release survive withdrawal of execution authority.
        return ((role, message["op"]) in {("B", "lookup"), ("B", "settle"), ("B", "release"), ("C", "release")}
                or (selected(k["goal_id"]) in plans if duplicates or compare_costs else allowed(expected, base)))

    def member(uid):
        return lead if uid == "index" else workers[(int(uid.split("-")[1]) - 1) % len(workers)]

    def appoint(ticket):
        uid = ticket.unit_id
        ref = selected(ticket.goal_id, appointment=True)
        if not matches(ticket, ref):
            raise Refusal("UNBOUND_WORK")
        mid = member(uid)
        aid = db.assign_task(mid, pid, ticket.goal_id, unit_ref=uid, authority_ref=ref)["assignment_id"]
        expiry = int(time.time()) + 3600
        assignment = records.store("assignment", dict(**host.key(ticket), assignment_id=aid,
                                   runtime_id=ticket.invocation_id, model_id="rust", expires=expiry))
        return Appointment(ticket, mid, assignment, expiry, lead if ticket.group else None)

    def current(lease):
        a = lease.appointment
        t = a.ticket
        ref = selected(t.goal_id)
        if not matches(t, ref) or a.member_id != member(t.unit_id):
            return False
        kind, binding = records.read(a.appointment_id)
        row = db.get_assignment(binding["assignment_id"])
        return (kind == "assignment" and all(binding[k] == v for k, v in host.key(t).items())
                and row["authority_ref"] == ref and row["status"] == "active"
                and row["member_id"] == a.member_id and row["goal_ref"] == t.goal_id
                and row["unit_ref"] == t.unit_id and row["project_id"] == pid
                and binding["expires"] == a.expires_at > time.time()
                and db.get_member(a.member_id)["status"] == "active"
                and db.get_member(lead)["status"] == "active")

    def policy(key, binding):
        controller = db.current_controller(pid, key["goal_id"], key["unit_id"])
        expiry = records.resolve(binding["assignment_ref"])["expires"]
        sources = {src: dict(version=1, required=True, origin="explicit", trust="owner", domain="project",
                            digest=digest(records.resolve(src)), expires=expiry, conflict=False, ancestors=[])
                   for src in tasks[selected(key["goal_id"])][key["unit_id"]]["sources"]}
        return dict(key=key, binding=binding, epoch=controller["fence"], runtime_id=key["invocation_id"],
                    model_id="rust", expires=expiry, sources=sources)

    def review(key, bundle):
        from .local_review import review_for
        if records.resolve(bundle["contract_ref"])["plan_ref"] != selected(key["goal_id"]):
            raise Refusal("UNAUTHORIZED_PLAN")
        return review_for(host, key, bundle)

    def authenticate(kind, record_ref, key, obj):
        if kind == "review":
            from .local_review import authenticate_review
            return authenticate_review(host, key, record_ref, obj)
        return (kind in {"contract", "candidate", "manifest", "member_history", "tool"}
                and records.read(record_ref) == [kind, obj])

    def plan_for_text(scope, text):
        ref = options.get(text)
        return ref if allowed(scope, ref) else None

    factory = _LocalOrders if duplicates or compare_costs else ProjectHost
    if development is not None:
        from .offline_assets import MODEL_NAMES
        factory = DevelopmentHost
    steps = len(tasks[base]) * (2 if duplicates else 1) if development is None else development["steps"]
    host = factory(root, project=project, member_root=home, org_id=org, project_id=pid, authorize_plan=allowed,
                       plan_for_text=plan_for_text,
                       authorize=authorize, store=records.store, resolve=records.resolve, policy=policy,
                       family=lambda model: "rust" if model == "rust" else (
                           "qwen" if development and development["calls"] and model == MODEL_NAMES[development["engine"]] else None), authenticate=authenticate,
                       step_cap=steps, proposal_calls=development["calls"] if development else 0, parallelism=plan["lanes"],
                       appoint=appoint, current=current,
                       review_for=review, cancelled=cancelled)
    try:
        host.ports["C"].target.bind_registry(org, db)
        host.roster_ref = base
        host.approved_options = options.copy()
        host.inventory_count = len(plan.get("inventory", ()))
        if development is not None:
            host.register_candidate = register
        if handover_check or compare_costs:
            from .project_queue import BackgroundOrder
            host.workbench.background_order = BackgroundOrder(host, options[COSTS if compare_costs else HANDOVER])
        host.trusted_reviewer = None
        host.accept_retain = lambda key, mid, verification: (selected(key["goal_id"]) in plans
            and key["org_id"] == org and key["project_id"] == pid and key["unit_id"] in tasks[base]
            and member(key["unit_id"]) == mid and db.get_member(mid)["status"] == "active")
        return host
    except Exception:
        host.close()
        raise
