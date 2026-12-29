"""Project receipts visible from a personal idea, without mounting a project.

There is no second record of a transfer. A row must follow the exact personal
request (including a confirmed retry) through the existing project journal.
The only reference passed to a project window is its own existing goal id.
"""
from contextlib import contextmanager
import os
from types import SimpleNamespace

from batch2_protocol import Refusal, digest
from verification.review_sources import HEX, checksum, directory, parse, read, require
from . import development_intake, owner_return, personal_intake, text_scope, work_site
from .decision_costs import _reader, stable_read
from .project_acceptance import _binding
from .project_continuation import _GOAL, batch_binding, observe_order
from .project_shelf import _INVALID, readable_work
from .request_identity import request_digest


@contextmanager
def visible(book):
    version=book.revision_hint
    with book._db() as db:
        topics={}
        for (topic,) in db.execute("SELECT id FROM topics ORDER BY updated DESC,id"):
            note,head=book._read(db,topic)
            if personal_intake._eligible(note):
                topics[topic]=(note["revision"],note["text"],head)
    yield topics
    require(version is book.revision_hint and book.authorize() is True,
            "个人想法已变化，请重新核对。")


def _outcome(db,root,mandate,seal):
    goal=mandate["goal"]
    folder=root/goal
    phase,meta=observe_order(folder)
    decision=owner_return._decision(db,root,goal)
    if phase!="returned":
        require(not decision)
        return phase
    require(meta["goalId"]==goal and meta["text"]==mandate["body"]["text"].strip()
            and meta["generation"]==1 and meta["kernelPlan"]["objective"]==meta["text"])
    if seal is not None and not seal.matches(parse(read(folder/"verification-report.json",4*1024*1024))):
        return "attention"
    # The registered shelf accepts only live, non-rehearsal projects.
    binding=_binding(None,meta)
    if decision:
        require(decision[1]["binding"]==binding)
        return "sentBack"
    if os.path.lexists(folder/"acceptance.json"):
        receipt=parse(read(folder/"acceptance.json"))
        require(receipt["binding"]==binding)
        return "accepted" if receipt["pending"] is False else "attention"
    return "returned"


def _continuing(snapshot,view,ref,orders):
    owner,seal,grants,active=snapshot
    grant=grants.get(view["id"])
    if grant is None:
        return "recorded"
    if (grant.binding!=batch_binding(owner,grant.package,view,ref,orders)
            or grant.orders!=len(orders) or grant.title!=view["title"]):
        return "recorded"  # A previous batch says nothing about the new one.
    phase=grant.view(active)["phase"]
    if phase=="returned" or phase in ("working","queued") and (not seal or seal.digest!=grant.package):
        return "attention"
    return phase


def _destination(work):
    ref=parse(read(work/"order.json",128))
    plan=work_site.record(work,"plan",ref)
    scope={k:plan[k] for k in ("org_id","project_id","project_root_digest")}
    return ref,scope,digest([scope,ref,plan["development"]])


@stable_read
def _relevant(data,marker,binding,topics):
    """Negative filter only. Never load unrelated source or reference copies."""
    if marker=="entry.json" and not os.path.lexists(data/"work"):
        return False
    work=readable_work(data)
    root=directory(work/"goals")
    with _reader(root/".requests.sqlite3") as db:
        prefix=development_intake.PERSONAL_REQUEST+"*"
        if not db.execute("""SELECT 1 FROM requests WHERE request GLOB ?1
                UNION ALL SELECT 1 FROM development_retries WHERE request GLOB ?1 LIMIT 1""",
                (prefix,)).fetchone():
            return False
        ref,_,destination=_destination(work)
        require(marker in ("entry.json",f"started-{ref}.json"))
        return any(development_intake.lookup(db,personal_intake.request_key(binding,topic,destination))
                   for topic in topics)


@stable_read
def _links(book,topics,data,view,snapshot=None,*,progress=False):
    if view["remaining"]==view["orders"] or not topics:
        return []
    work=readable_work(data)
    root=directory(work/"goals")
    ref,scope,destination=_destination(work)
    local=SimpleNamespace(local_text=text_scope.local(view["engineer"],view["reviewer"]))
    rows=[]
    with _reader(root/".requests.sqlite3") as db:
        matched=[]
        for topic,(revision,text,head) in topics.items():
            key=personal_intake.request_key(book.binding,topic,destination)
            found=development_intake.lookup(db,key)
            if found:
                matched.append((key,found,topic,revision,text,head))
        if not matched:
            return []
        orders=dict(db.execute("SELECT goal,mandate FROM development_orders LIMIT 65"))
        require(len(orders)+view["remaining"]==view["orders"])
        phase=_continuing(snapshot,view,ref,orders) if snapshot else None
        verified={}
        for key,(claim,goal),topic,revision,text,head in matched:
            require(type(goal) is str and _GOAL.fullmatch(goal) and goal in orders)
            mref=orders[goal]
            if goal not in verified:
                folder=directory(root/goal)
                require(parse(read(folder/"mandate.json",128))==mref)
                mandate=work_site.checked_mandate(work,ref,goal,mref)
                work_site.check_registration(db,root,goal,mref,mandate,view["orders"])
                status=_outcome(db,root,mandate,snapshot[1] if snapshot else None)
                if status=="pending":
                    registry=data/"organization/members"/checksum(scope["org_id"].encode())/"registry.sqlite3"
                    with _reader(registry) as members:
                        work_site.check_terms(members,mandate["team"],view["engineer"],view["reviewer"])
                    status=phase
                step=None
                # Stopping background collection never erases a signed handoff.
                if progress and status in ("recorded","queued","working","stopped") and not local.local_text:
                    try:
                        with work_site.command(data,goal):
                            site=work_site.Site(data,goal)
                            require(site.mref==mref and site.ref==ref and site.mandate==mandate)
                            step=site.pending_progress()
                            site.current()
                    except BlockingIOError:
                        # This one writer is transient. Other verified orders in
                        # the same project remain useful. No link for this goal.
                        rows.append((goal,None))
                        continue
                verified[goal]=(mandate,status,step)
            mandate,status,step=verified[goal]
            original=development_intake.effective_text(local,mandate)
            require(claim==request_digest(dict(mandate["body"],requestId=key,text=original)))
            # The preview already includes the current server nonce and desktop
            # session. A new note head, assignment, project or ledger invalidates it.
            link=digest(["idea-follow-up/v1",view["preview"],head,key,goal,mref])
            row=dict(topicId=topic,revision=revision,id=view["id"],title=view["title"],
                     changed=text!=original,link=link,phase=status)
            if step is not None:
                row["progress"]=step
            rows.append((goal,row))
    readable_work(data)
    return rows


def listing(current,*,progress=False):
    book=current.host.deliberations
    shelf=current.shelf
    controller=current.continuations
    with visible(book) as topics:
        if not topics:
            return dict(items=[],blocked=0)
        with controller.lock:
            grants={item.id:item for item in controller.journal.entries()}
            snapshot=(current.desktop.owner,controller.seal,grants,controller.active)
        busy=set()
        def visit(view):
            data=shelf.root/view["id"]/"project"
            rows=_links(book,topics,data,view,snapshot,progress=progress)
            if any(row is None for _,row in rows):
                busy.add(view["id"])
            return [row for _,row in rows if row is not None]
        result=shelf.scan(visit,select=lambda data,marker:_relevant(data,marker,book.binding,topics))
        result["blocked"]+=len(busy)
        return result


def resolve(book,data,view,link):
    """Resolve once before retirement, then again before opening any project queue."""
    require(type(link) is str and HEX.fullmatch(link))
    try:
        with visible(book) as topics:
            goals=[g for g,row in _links(book,topics,data,view) if row["link"]==link]
            require(len(goals)==1)
            return goals[0]
    except Refusal:
        raise
    except _INVALID:
        # The normal shelf can reopen a committed, unpublished order for
        # recovery. A shortcut cannot locate it without the original mandate.
        raise ValueError("想法或工程已变化，请重新核对原单。") from None
