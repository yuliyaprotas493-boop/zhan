"""One explicit owner decision on a saved idea and a specific project.

A preview cannot send work. Only the current desktop can carry the confirmed
selection through its normal handoff. The project still uses its one ordinary
personal-intake transaction, including the existing idempotency and quota rules.
"""
from dataclasses import dataclass
import os
import re
import sqlite3
from types import SimpleNamespace

from batch2_protocol import Refusal, digest
from members.studio import team
from verification.review_sources import HEX, checksum, parse, read, require
from . import development_intake, personal_intake, text_programs, text_scope, work_order, work_site
from .continuity.trial import ProjectSeal
from .decision_costs import _reader, stable_read
from .project_follow_up import _destination
from .project_continuation import Grant, checked_orders, grant_stamp
from .project_shelf import _copies, readable_work


@dataclass(frozen=True)
class Selection:
    topic: str
    binding: str
    engineering: bool = False
    first: bool = False
    # Empty is a positive decision on the first order. None means no relay.
    previous: tuple[tuple[str,str], ...] | None = None
    grant: Grant | None = None

    @property
    def expected(self):
        return grant_stamp(self.grant) if self.previous is not None else None

    @property
    def replacing(self):
        return grant_stamp(self.grant,withdrawn=True) if self.previous is not None else None


ENGINEERING = "commissions/engineering/"
_ROUTES = ("commissions/",ENGINEERING)
PREVIEWS = {path+k for path in _ROUTES for k in ("projects","preview","prepare")}
SUBMISSIONS = {path+k for path in _ROUTES for k in ("open","create")}


def _scope(book, topic, head, destination, package, terms, remaining, plan):
    return digest(["personal-commission/v1", book.binding, topic, head, destination,
                   package, {role:list(term) for role,term in terms.items()}, remaining, plan])


def _local_registration(data, marker):
    """Exclude unopened or commissioned projects before touching any source.

    A positive match grants nothing. Shelf still verifies the registration,
    the pinned program pair, all originals and the live balance.
    """
    if marker == "entry.json":
        return False
    config = parse(read(data/"project.json", 16384))
    if not text_scope.local(config["engineer"], config["reviewer"]):
        return False
    readable_work(data)
    return True


def _ordinary(data, marker):
    config = parse(read(data/"project.json", 16384))
    return not text_scope.local(config["engineer"],config["reviewer"])


@stable_read
def _choice(book,topic,key,marker,entry,data):
    """Read a title, capacity and prior link only. Never enumerate source bytes."""
    config = parse(read(data/"project.json", 16384))
    engineer,reviewer = config["engineer"],config["reviewer"]
    if text_scope.local(engineer,reviewer):
        return []
    policy = work_order.configuration(engineer,reviewer,config["orders"])
    require(config["mode"] == work_order.ENGINE and "basedOn" not in entry)
    remaining,assigned = policy["orders"],False
    if os.path.lexists(data/"work"):
        work = readable_work(data)
        ref,scope,destination = _destination(work)
        require(marker in ("entry.json",f"started-{ref}.json") and destination==digest([scope,ref,policy]))
        request = personal_intake.request_key(book.binding,topic,destination)
        with _reader(work/"goals/.requests.sqlite3") as db:
            remaining = development_intake.remaining(SimpleNamespace(config=policy),db)
            assigned = development_intake.lookup(db,request) is not None
        require(not assigned or remaining<policy["orders"])
    else:
        require(marker=="entry.json")
    return [dict(id=key,title=entry["title"],sources=len(entry["names"]),
                 orders=policy["orders"],remaining=remaining,assigned=assigned)]


@stable_read
def _state(shelf, project, book, topic, *, engineering=False):
    require(text_scope.local(project["engineer"], project["reviewer"]) is (not engineering))
    # The caller has just inspected this entry, sometimes under the shelf
    # scan lock. Do not recursively open the same project and read every file.
    data = shelf.root/project["id"]/"project"
    if engineering and not os.path.lexists(data/"work"):
        require(project["remaining"]==project["orders"])
        return data,None,False
    work = readable_work(data)
    _, _, destination = _destination(work)
    key = personal_intake.request_key(book.binding, topic, destination)
    with _reader(work/"goals/.requests.sqlite3") as db:
        found = development_intake.lookup(db, key)
    return data, destination, found is not None


@stable_read
def _terms(data, project):
    org = data/"organization"
    key = parse(read(org/"organization.json", 128))
    with _reader(org/"members"/checksum(key.encode())/"registry.sqlite3") as db:
        return work_site.current_terms(db, project["engineer"], project["reviewer"])


def _source_scope(key,engineer,reviewer,orders,files,text_plan):
    scope = [key,engineer,reviewer,orders,{f["path"]:f["sha256"] for f in files}]
    if text_plan is None:
        return ["engineering/v1",*scope]
    # An unopened text project has no destination yet. Bind its unmodified
    # files too, including ones where the phrase does not occur.
    return ["first-text/v1",*scope,text_plan]


def _installed(seal,engineering):
    if engineering:
        require(isinstance(seal,ProjectSeal) and seal.intact(),"请核对原安装包。")
    else:
        text_programs._seal(seal)


def _previous(data, project):
    if data is None:
        require(project["remaining"]==project["orders"])
        return ()
    return tuple(sorted(checked_orders(data,project).items()))


def prepare(current, action, body):
    require(current.personal and current.info.get("commission") is True and current.authorize())
    seal = current.continuations.seal
    require(action in PREVIEWS or action in SUBMISSIONS)
    engineering = action.startswith(ENGINEERING)
    require(not engineering or current.info.get("delegate") is True)
    _installed(seal,engineering)
    operation = action.rsplit("/",1)[-1]
    choosing = operation=="projects"
    opening = operation in ("open","create")
    creating = operation in ("prepare","create")
    keys = {"session","topicId","revision"}
    if not choosing:
        keys.add("form" if creating else "id")
    if opening:
        keys.add("preview")
    if creating and (opening or not engineering):
        keys.add("contents")
    receive = engineering and opening and type(body) is dict and body.get("receive") is True
    if receive:
        keys.add("receive")
    require(type(body) is dict and set(body) == keys and body["session"] == current.session
            and type(body["topicId"]) is str and re.fullmatch("d-[a-f0-9]{24}", body["topicId"])
            and type(body["revision"]) is int and body["revision"] > 0
            and all(type(body[k]) is str and HEX.fullmatch(body[k]) for k in keys & {"id","preview"}))
    book = current.host.deliberations
    topic = body["topicId"]
    shelf = current.shelf
    version = book.revision_hint
    with book._db() as db:
        try:
            note, head = book._read(db, topic)
        except KeyError:
            raise Refusal("PRIVATE_NOTE_UNAVAILABLE") from None
    if not personal_intake._eligible(note):
        raise Refusal("PRIVATE_NOTE_UNAVAILABLE")
    require(note["revision"] == body["revision"])
    text = note["text"]
    if not engineering:
        text_scope.parse_rule(text)

    def present():
        require(current.authorize() and book.authorize() is True and book.revision_hint is version)
        if opening:
            _installed(seal,engineering)
            if creating and not engineering:
                text_programs.binding(current.desktop.profile,current.desktop.owner,project)

    if choosing:
        def visit(item):
            _, _, assigned = _state(shelf, item, book, topic)
            return [dict(id=item["id"],title=item["title"],sources=len(item["files"]),
                         orders=item["orders"],remaining=item["remaining"],assigned=assigned)]
        if engineering:
            result = shelf.registrations(lambda *args:_choice(book,topic,*args))
        else:
            result = shelf.scan(visit, select=_local_registration)
        present()
        return result

    if creating:
        project = shelf.preview(body["form"])
        require(text_scope.local(project["engineer"],project["reviewer"]) is (not engineering))
        data = destination = None
    else:
        project = shelf.inspect(body["id"], select=_ordinary if engineering else _local_registration)
        require(project is not None)
        data,destination,assigned = _state(shelf,project,book,topic,engineering=engineering)
        require(not assigned and project["remaining"]>0)
    first = destination is None
    roles = {} if first else _terms(data,project)
    text_plan = None
    if not engineering:
        if creating:
            # The first preview is computed in memory. Only a confirmed
            # create below may publish the project and its reference copy.
            originals = _copies(project["files"],body["contents"])
        else:
            inventory = {item["path"]:item["sha256"] for item in project["files"]}
            originals = work_site.materials(data/"samples",inventory,sealed=True)
        text_plan = text_scope.plan(text,originals).preview()
    plan = text_plan
    if engineering or first:
        plan = _source_scope(project["id"],project["engineer"],project["reviewer"],
                             project["orders"],project["files"],text_plan)
    pin = _scope(book,topic,head,destination,seal.digest,roles,project["remaining"],plan)
    # The shelf preview already binds this desktop, the complete inventory,
    # public roles, original project reference, and current balance.
    token = digest([project["preview"],pin])
    previous = receipt = grant = None
    if engineering and (not opening or receive):
        try:
            previous = _previous(None if first else data,project)
            grant = current.continuations.journal.current(project["id"])
            receipt = digest(["commission-receipt/v1",token,dict(previous),grant_stamp(grant)])
        except (OSError, ValueError, sqlite3.Error):
            # Failure to enumerate the exact batch must never turn into consent.
            if receive:
                raise
    present()
    if opening:
        require(body["preview"] == (receipt if receive else token))
        if creating:
            data=shelf.create(body["form"],project["preview"],body["contents"],before_publish=present)
        return data,project,Selection(topic,pin,engineering,first,previous,grant)
    extra = {} if engineering else dict(textPlan=text_plan)
    if engineering or creating:
        extra["creating"] = creating
    if receipt is not None:
        extra["receivePreview"] = receipt
    return dict(project=dict(project,preview=token),topicId=topic,revision=note["revision"],
                text=text,**extra)


def submit(current, prior):
    """Rebuild the consent from the live project inside the original intake transaction."""
    selected = prior.commission
    host = current.host
    intake = host.workbench.personal_intake
    seal = host.workbench.trial
    require(isinstance(selected,Selection) and current.authorize() and not current.personal
            and intake.data == prior.data and current.continuations.booked == prior.plan["id"]
            and host.changes.local_text is (not selected.engineering) and not current.retiring)
    founders = team(host.changes.registry,include_terms=True,founding_only=True) if selected.first else None

    def confirm(topic,head,seats,result):
        require(topic == selected.topic and "goalId" not in result and result["remaining"]>0)
        terms = {k:(v["holder"],v["term"]) for k,v in seats.items()}
        readable_work(prior.data)
        destination = intake.destination
        if selected.engineering:
            require("textPlan" not in result and "textIssue" not in result)
        else:
            require("textPlan" in result and "textIssue" not in result
                    and host.workbench.text_service.available(host.changes))
        plan = result.get("textPlan")
        if selected.engineering or selected.first:
            config=host.changes.config
            plan=_source_scope(prior.plan["id"],config["engineer"],host.trusted_reviewer,
                               config["orders"],host.changes.base["inventory"],plan)
            if selected.first:
                # There was no registry at preview. Only a newly opened, unused
                # project may receive this approval. Intake pins its first live team.
                require(result["remaining"]==config["orders"] and seats==founders)
                destination,terms=None,{}
        actual = _scope(intake.book,topic,head,destination,seal.digest,terms,result["remaining"],plan)
        require(actual == selected.binding and current.authorize() and not current.retiring
                and current.continuations.booked == prior.plan["id"]
                and intake is host.workbench.personal_intake and seal is host.workbench.trial,
                "本次交办的依据已变化。")
        _installed(seal,selected.engineering)

    def collect(order, recheck):
        # The original request has committed. Keep the source locked through
        # the journal commit and allow only that order or its existing alias.
        orders = dict(selected.previous)
        gid = order["goal"]
        ref = digest(["mandate",order])
        require(orders.setdefault(gid,ref) == ref)
        relay = current.continuations
        batch = relay._snapshot()
        expected = dict(prior.plan, remaining=prior.plan["orders"]-len(orders), preview=batch.plan["preview"])
        require(batch.relay and batch.data == prior.data and batch.orders == orders
                and batch.plan == expected)

        def verify():
            require(relay._snapshot().binding == batch.binding)
            recheck()

        relay.journal.issue(batch,seal.digest,confirm=verify,replacing=selected.replacing)

    receiving = selected.previous is not None
    if receiving:
        require(selected.engineering and current.info.get("relayWork") is True
                and _previous(prior.data,prior.plan) == selected.previous
                and grant_stamp(current.continuations.journal.current(prior.plan["id"])) == selected.replacing)
    approved = intake.handoff(selected.topic,confirm,engineering=selected.engineering,
                              after_commit=collect if receiving else None)
    return approved["id"]
