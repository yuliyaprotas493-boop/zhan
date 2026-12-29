"""The owner's private discussions and standing registry, with no execution appointment."""
import os
import secrets

from batch2_protocol import Refusal, digest
from members.port import MemberPort
from verification.review_sources import directory, parse, read, require
from .batch2_host import CheckedPort
from .local_project import _publish
from .office import bind_discussions
from .orchestrator import Workbench
from .roster import prepare

MODE = "discussion-only"
_SCHEMA = "zhan.personal.v1"


def _sealed(data):
    directory(data, private=True)
    record = parse(read(data/"personal.json", 4096))
    require(set(record) == {"schema", "organization", "directory", "owner"}
            and record["schema"] == _SCHEMA and record["directory"] == digest(str(data)))
    organization = directory(data/"organization", private=True)
    for name in ("organization.json", "roster-v1.json"):
        require(parse(read(organization/name, 256)) == record["organization"])
    desk = directory(data/"desk", private=True)
    require(digest(parse(read(desk/".owner", 256))) == record["owner"])
    if any(os.path.lexists(data/p) for p in ("project.json", "work", "samples", "engineer.json", "reviewer.json")):
        raise Refusal("CONFLICTING_WORKSPACE")
    return record


def orders(data):
    _sealed(data)
    return dict(limit=0, goals=[], personalSpace=MODE)


class PersonalSpace:
    # This host cannot resolve a goal, accept a plan, issue a receipt or start a queue.
    rehearsal = False
    personal_space = True

    def __init__(self, data, record, member_port, *, create):
        self.root = data/"desk"/"private"
        self._record = record
        self.scope = dict(org_id=record["organization"], project_id="p-"+digest([_SCHEMA,record])[:24])
        self.roster_ref = digest(["personal-roster", self.scope])
        self.ports = {"C": CheckedPort("C", member_port, lambda *_: False)}
        authority = dict(deliberations=self.scope.copy())
        if create:
            self.root.mkdir(mode=0o700)
            _publish(self.root.parent/"authority.json", authority)
        else:
            directory(self.root, private=True)
            require(parse(read(self.root.parent/"authority.json", 4096)) == authority)
        self.plan(self.roster_ref)
        self.workbench = Workbench(self.root.parent/"goals", delegation=None)
        self.workbench.project_host = self
        bind_discussions(self, authority, create=create)
        if not create:
            # Let SQLite roll back an interrupted save before the first read.
            # create=False is essential: a missing partition is not an empty one.
            with self.deliberations._db(write=True) as db:
                db.execute("SELECT id,head,updated FROM topics LIMIT 0")
                db.execute("SELECT request,body FROM notes LIMIT 0")

    def plan(self, ref):
        # Shared roster and discussion readers validate this scope before and
        # after reads. This reference is deliberately not a project plan.
        if (ref != self.roster_ref or os.path.lexists(self.root.parent/"REVOKED")
                or _sealed(self.root.parent.parent) != self._record):
            raise Refusal("PERSONAL_SPACE_UNAVAILABLE")


def open_space(data, *, create=False):
    data = directory(data, private=True)
    desk = data/"desk"
    if create:
        require(all(p.name == ".running" for p in data.iterdir()), "请使用新的个人空间目录。")
        desk.mkdir(mode=0o700)
        home, org, _ = prepare(desk, None, data/"organization", None)
        owner = secrets.token_urlsafe(32)
        _publish(desk/".owner", owner)
        record = dict(schema=_SCHEMA, directory=digest(str(data)), organization=org, owner=digest(owner))
        _publish(data/"personal.json", record)
    else:
        record = _sealed(data)
        home, org, _ = prepare(desk, None, data/"organization", dict(org_id=record["organization"]))
    return PersonalSpace(data, record, MemberPort(home, {}), create=create)
