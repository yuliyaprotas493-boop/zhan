"""The installed personal launcher's private directory of local projects.

Registration pins the user's selection. Only an engineering project can grant
work or consume an order. No host, member service or queue runs here.
"""
import base64
from contextlib import contextmanager
import fcntl
import os
from pathlib import Path
import re
import secrets
import sqlite3
import stat
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unicodedata import normalize

from batch2_protocol import Refusal, digest
from verification.review_mandate import declared_objective
from verification.review_sources import checksum, directory, parse, read, require
from . import development_intake, engineering, personal_space, text_scope, work_order, work_site
from .decision_costs import _reader
from .local_project import _publish
from .project_sources import MAX_TEXT


_VERSION = "zhan.project-shelf.v1"
# The browser sees the session identifier. It cannot mint a preview by itself.
_NONCE = secrets.token_hex(32)
_INVALID = (ValueError, KeyError, TypeError, IndexError, AttributeError, OSError, RuntimeError,
            sqlite3.Error, Refusal)
_ROLES = ("engineer", "reviewer")


class _Denied(Refusal):
    pass


class ProjectExists(ValueError):
    pass


def _title(title):
    require(type(title) is str and 1 <= len(title) <= 40 and "/" not in title)
    work_site.catalogue({title: ""})  # Same single-component restrictions as local archives.
    return normalize("NFKC", title).casefold()


def _names(names):
    require(type(names) is list and 1 <= len(names) <= 99 and all(type(n) is str for n in names))
    inventory = dict.fromkeys(names)
    require(len(inventory) == len(names))
    work_site.catalogue(inventory)  # Also rejects a file doubling as a parent directory.
    require(len({p for name in names for p in Path(name).parents}) <= 512)


def _entry(owner,key,form):
    entry=dict(title=form["title"],names=[f["path"] for f in form["files"]],
               binding=digest([owner,key,form]))
    if "basedOn" in form:
        origin=form["basedOn"]
        require(text_scope.local(form["engineer"],form["reviewer"]) and form["orders"]==1
                and type(origin) is dict and set(origin)=={
                    "id","title","goal","trial","capsuleSha256","trialArchiveSha256"}
                and origin["id"]==digest([owner,_title(origin["title"])]) and origin["id"]!=key
                and type(origin["goal"]) is str and re.fullmatch("g-[0-9a-f]{10}",origin["goal"])
                and all(type(origin[k]) is str and work_site.HEX.fullmatch(origin[k])
                        for k in ("trial","capsuleSha256","trialArchiveSha256")))
        entry["basedOn"]=origin
    return entry


def _validate(form):
    require(type(form) is dict and form.keys() == {"title", "engineer", "reviewer", "orders", "files"})
    _title(form["title"])
    work_order.configuration(form["engineer"], form["reviewer"], form["orders"])
    require(declared_objective(form["reviewer"]) is None)
    files = form["files"]
    require(type(files) is list and 1 <= len(files) <= 99)
    for f in files:
        require(type(f) is dict and f.keys() == {"path", "size", "sha256"}
                and type(f["size"]) is int and 0 <= f["size"] <= MAX_TEXT
                and type(f["sha256"]) is str and work_site.HEX.fullmatch(f["sha256"]))
    require(sum(f["size"] for f in files) <= 4 * 1024 * 1024)
    _names([f["path"] for f in files])
    if text_scope.local(form["engineer"],form["reviewer"]):
        text_scope.source_types([f["path"] for f in files])


def _copies(files, contents):
    require(type(contents) is list and len(contents) == len(files))
    copies = {}
    for f, encoded in zip(files, contents):
        require(type(encoded) is str and len(encoded) == 4 * ((f["size"] + 2) // 3))
        raw = base64.b64decode(encoded, validate=True)
        require(len(raw) == f["size"] and checksum(raw) == f["sha256"]
                and base64.b64encode(raw).decode("ascii") == encoded)
        copies[f["path"]] = raw
    return copies


def _regular(path):
    directory(path.parent)
    info = path.lstat()
    require(stat.S_ISREG(info.st_mode) and info.st_uid == os.getuid() and info.st_nlink == 1)


def readable_work(data):
    work = directory(data / "work", private=True)
    directory(work / "private", private=True)
    _regular(work / ".owner")
    require(not any(os.path.lexists(work / name) for name in
                    ("REVOKED", "DEVELOPMENT_REVOKED", "GOVERNANCE_REVOKED", "DELIBERATIONS_REVOKED")))
    return work


def _balance(data, form):
    # settings() is intentionally sufficient for a newly registered project.
    # If startup left any evidence, never let open_project bootstrap a fresh ledger.
    if os.path.lexists(data / ".running"):
        _regular(data / ".running")
    fresh = {"engineer.json", "reviewer.json", "project.json", "samples", ".running"}
    if all(p.name in fresh for p in data.iterdir()):
        return form["orders"], None
    work = readable_work(data)
    office = directory(data / "organization", private=True)
    org = parse(read(office / "organization.json", 128))
    require(re.fullmatch("org_[a-f0-9]{32}", org) and parse(read(office / "roster-v1.json", 128)) == org)
    _regular(office / "members" / checksum(org.encode()) / "registry.sqlite3")
    source = str(data / "samples")
    scope = dict(org_id=org, project_id="p-" + digest([source, str(work)])[:24],
                 project_root_digest=digest(source))
    policy = work_order.configuration(form["engineer"], form["reviewer"], form["orders"])
    grant = dict(reviewer=form["reviewer"], rehearsal=False, manageSeats=scope, deliberations=scope,
                 development=dict(scope=scope, policy=policy))
    require(digest(parse(read(work / "authority.json", 16384))) == digest(grant))
    ref = parse(read(work / "order.json", 128))
    plan = work_site.record(work, "plan", ref)
    inventory = work_site.catalogue({f["path"]: f["sha256"] for f in form["files"]})
    require(plan["objective"] == work_order.OBJECTIVE and plan["inventory"] == inventory
            and all(plan[k] == v for k, v in scope.items()) and digest(plan["development"]) == digest(policy))
    goals = directory(work / "goals")
    with _reader(goals / ".requests.sqlite3") as db:
        left = development_intake.remaining(SimpleNamespace(config=policy), db)
        orders = dict(db.execute("SELECT goal,mandate FROM development_orders LIMIT 65"))
        require(len(orders) + left == policy["orders"])
        requests = db.execute("SELECT goal FROM requests LIMIT 65").fetchall()
        require(len(requests) == len(orders) and {g for g, in requests} == orders.keys())
        # A committed order awaiting publication still spends one slot. The
        # original recovery path alone can publish its mandate on restart.
        for goal, mandate in orders.items():
            require(re.fullmatch("g-[a-f0-9]{10}", goal) and work_site.HEX.fullmatch(mandate))
            pointer = goals / goal / "mandate.json"
            if os.path.lexists(pointer):
                require(parse(read(pointer, 128)) == mandate)
        require(all(p.name in orders for p in goals.glob("g-*")))
    return left, ref


def _registration(folder, owner, key):
    """The shelf index. No source file or role credential is opened here."""
    require(type(key) is str and work_site.HEX.fullmatch(key))
    directory(folder, private=True)
    marker, = [p for p in folder.iterdir() if p.name not in ("project","reference")]
    require(marker.name == "entry.json" or re.fullmatch("started-[a-f0-9]{64}\\.json", marker.name))
    entry = parse(read(marker, 128 * 1024))
    title, names = entry["title"], entry["names"]
    require(digest([owner, _title(title)]) == key)
    _names(names)
    data = directory(folder / "project", private=True)
    if os.path.lexists(data / "work"):
        directory(data / "work", private=True)
    return marker,entry,data


def _read_project(folder, owner, key, *, select=None):
    marker,entry,data=_registration(folder,owner,key)
    title,names=entry["title"],entry["names"]
    if select is not None and not select(data,marker.name):
        return None
    conf = engineering.settings(data, None, None, None, None)
    files = []
    for name in names:
        raw = read(data / "samples" / name, MAX_TEXT)
        files.append(dict(path=name, size=len(raw), sha256=checksum(raw)))
    form = dict(title=title, files=files, orders=conf["orders"], **{k: conf[k] for k in _ROLES})
    _validate(form)
    reference=folder/"reference"
    if text_scope.local(form["engineer"],form["reviewer"]):
        directory(reference,private=True)
        require({p.name for p in reference.iterdir()}=={"project.json","samples"}
                and parse(read(reference/"project.json",512))==dict(sources=conf["sources"]))
        work_site.materials(reference/"samples",{f["path"]:f["sha256"] for f in files},sealed=True)
    else:
        require(not os.path.lexists(reference))
    if "basedOn" in entry:
        form["basedOn"]=entry["basedOn"]
    require(entry == _entry(owner,key,form)
            and conf["sources"] == digest({f["path"]: f["sha256"] for f in files}))
    left, ref = _balance(data, form)
    require(marker.name == "entry.json" or marker.name == f"started-{ref}.json")
    return form, left, ref


def _publish_rename(source, target):
    require(not os.path.lexists(target))
    source.rename(target)
    fd = os.open(target.parent, os.O_DIRECTORY | os.O_RDONLY | os.O_NOFOLLOW)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


class Shelf:
    def __init__(self, profile: Path, session: str, authorize):
        require(type(session) is str and re.fullmatch("[0-9a-f]{32}", session) and callable(authorize))
        self.profile = Path(profile).absolute()
        self.root = self.profile.with_name("zhan-projects-" + digest(str(self.profile)))
        self.session, self.authorize = session, authorize
        self.programs=None

    def _check(self):
        try:
            allowed = self.authorize() is True and not os.path.lexists(self.profile / "desk/REVOKED")
        except _INVALID:
            allowed = False
        if not allowed:
            raise _Denied("PERSONAL_SPACE_UNAVAILABLE")

    def _owner(self):
        return digest([_VERSION, personal_space._sealed(self.profile)])

    def _marked(self, owner):
        directory(self.root, private=True)
        require(parse(read(self.root / "shelf.json", 256)) == owner)

    @contextmanager
    def _access(self, *, write=False):
        self._check()
        try:
            # Serialize creators even before the shelf exists. The service's
            # distinct .running lock stays entirely with the launcher.
            directory(self.profile, private=True)
            fd = os.open(self.profile, os.O_DIRECTORY | os.O_RDONLY | os.O_NOFOLLOW)
            try:
                fcntl.flock(fd, fcntl.LOCK_EX if write else fcntl.LOCK_SH)
                self._check()
                owner = self._owner()
                if os.path.lexists(self.root):
                    self._marked(owner)
                yield owner
                if not write:
                    self._check()
            finally:
                os.close(fd)
        except (ProjectExists, _Denied):
            raise
        except _INVALID:
            raise ValueError("请核对工程登记、授权、原件与预览。") from None

    def _view(self, owner, form, remaining, ref, *, action):
        key = digest([owner, _title(form["title"])])
        token = digest([_NONCE, self.session, action, key, form, remaining, ref])
        return dict(form, id=key, preview=token, remaining=remaining)

    def _new(self, owner, form, *, origin=None):
        _validate(form)
        if text_scope.local(form["engineer"],form["reviewer"]):
            from .text_programs import binding
            require(self.programs is not None and self.programs==
                    binding(self.profile,digest(personal_space._sealed(self.profile)),form))
        if origin is not None:
            form=dict(form,basedOn=origin)
        view = self._view(owner, form, form["orders"], None, action="create")
        if os.path.lexists(self.root / view["id"]):
            raise ProjectExists("工程名已登记，请重开原工程或另取名称。")
        _entry(owner,view["id"],form)
        return view

    def preview(self, form):
        with self._access() as owner:
            return self._new(owner, form)

    def _scan(self,visit):
        """Isolate an unreadable registration and all its rows as one unit."""
        with self._access() as owner:
            items, blocked = [], 0
            if self.root.exists():
                for folder in self.root.iterdir():
                    if folder.name == "shelf.json":
                        continue
                    self._check()
                    try:
                        rows = visit(owner,folder.name)
                    except _INVALID:
                        blocked += 1
                        continue
                    items.extend(rows)
            return dict(items=sorted(items, key=lambda item: item["title"]), blocked=blocked)

    def scan(self,visit,*,select=None):
        def inspect(owner,key):
            view=self._inspect(owner,key,select=select)
            return [] if view is None else visit(view)
        return self._scan(inspect)

    def registrations(self,visit):
        """Choice hints only. A subsequent inspect must verify all selected bytes."""
        def summary(owner,key):
            marker,entry,data=_registration(self.root/key,owner,key)
            return visit(key,marker.name,entry,data)
        return self._scan(summary)

    def list(self):
        return self.scan(lambda view:[dict(id=view["id"], title=view["title"],
                                           sources=len(view["files"]), orders=view["orders"])])

    def _inspect(self, owner, key, *, select=None):
        require(type(key) is str and work_site.HEX.fullmatch(key))
        record = _read_project(self.root / key, owner, key, select=select)
        if record is None:
            return None
        form, left, ref = record
        if text_scope.local(form["engineer"],form["reviewer"]):
            from .text_programs import binding
            binding(self.profile,digest(personal_space._sealed(self.profile)),form)
        return self._view(owner, form, left, ref, action="reopen")

    def inspect(self, id, *, select=None):
        with self._access() as owner:
            return self._inspect(owner, id, select=select)

    def location(self, id):
        self.inspect(id)
        return self.root / id / "project"

    def reopen(self, id, preview):
        with self._access() as owner:
            require(self._inspect(owner, id)["preview"] == preview)
            return self.root / id / "project"

    def mark_started(self, id):
        """Only the launcher calls this, before it releases the first connection.

        A single durable rename binds the registration to the existing plan.
        Even losing *both* work and organization cannot restore the initial quota.
        """
        with self._access(write=True) as owner:
            require(type(id) is str and work_site.HEX.fullmatch(id))
            folder = self.root / id
            _, _, ref = _read_project(folder, owner, id)
            require(ref is not None)
            self._check()
            if os.path.lexists(folder / "entry.json"):
                _publish_rename(folder / "entry.json", folder / f"started-{ref}.json")

    def create(self, form, preview, contents, *, before_publish=None):
        with self._access(write=True) as owner:
            view = self._new(owner, form)
            require(view["preview"] == preview)
            copies = _copies(form["files"], contents)
            return self._save(owner,view,copies,before_publish=before_publish)

    def _save(self,owner,view,copies,*,before_publish=None):
        """Called under the exclusive shelf lock, after approval of this view."""
        form={k:v for k,v in view.items() if k not in ("preview","id","remaining")}
        require(list(copies)==[f["path"] for f in form["files"]])
        key = view["id"]
        new = not os.path.lexists(self.root)
        parent = self.root.parent if new else self.root
        self._check()
        with TemporaryDirectory(dir=parent, prefix="zhan-stage-") as tmp:
            staged = Path(tmp)
            if new:
                staged = staged / "shelf"
                staged.mkdir(mode=0o700)
                _publish(staged / "shelf.json", owner)
            folder = staged / key
            folder.mkdir(mode=0o700)
            with TemporaryDirectory(dir="/tmp", prefix="zhan-project-") as tmp_source:
                src = Path(tmp_source)
                work_site.write_copy(src / "source", copies)
                for role in _ROLES:
                    _publish(src / role, form[role])
                engineering.settings(folder / "project", src / "source", src / "engineer",
                                     src / "reviewer", form["orders"])
            if text_scope.local(form["engineer"],form["reviewer"]):
                # Split the owner's bytes before publication. Only the first
                # copy goes to the workbench. The checker independently reads
                # and verifies its own frozen catalogue on every inspection.
                reference=folder/"reference"
                reference.mkdir(mode=0o700)
                work_site.write_copy(reference/"samples",copies)
                _publish(reference/"project.json",dict(sources=digest({k:checksum(v) for k,v in copies.items()})))
            _publish(folder / "entry.json", _entry(owner,key,form))
            saved, _, _ = _read_project(folder, owner, key)
            require(self._view(owner, saved, saved["orders"], None, action="create") == view)
            require(owner == self._owner())
            if not new:
                self._marked(owner)
            source, target = (staged, self.root) if new else (folder, self.root / key)
            self._check()
            if before_publish is not None:
                before_publish()
            _publish_rename(source, target)
        return self.root / key / "project"
