"""An independent reviewer's finite, local delivery of a frozen set of trials.

This process has no ProjectHost, command runner, inference backend or decision
interface. A trial in the inbox is only material for a future, separate review.
"""
from contextlib import contextmanager
from itertools import combinations
import fcntl
import os
import re
import sqlite3
from time import monotonic, sleep

from batch2_protocol import Refusal
from stage_e import engineering, work_order
from stage_e.decision_costs import _reader
from stage_e.request_identity import acquire_command
from stage_e.work_inbox import sync, transfer_id, transfer_ref, wait_stamp, write_copy
from stage_e.work_site import HEX, Site, apart, command, materials
from .project_review import _test_copy
from .review_sources import checksum, directory, encode, parse, read, require
from .review_trial import _out, publish_once


_BLOCKING = work_order.REVIEW_NOTICES + (".decision",".evidence")
_INVALID = (OSError,ValueError,KeyError,TypeError,AttributeError,IndexError,RecursionError,Refusal,sqlite3.Error)


def _snapshot(data,goal,limit):
    """The batch cannot expand, even if a new goal or a second round arrives."""
    root=directory(data/"work"/"goals")
    with _reader(root/".requests.sqlite3") as db:
        items=db.execute("SELECT goal,mandate FROM development_orders ORDER BY rowid").fetchall()
        require(len(items)<=limit)
        if goal is not None:
            items=[pair for pair in items if pair[0]==goal]
            require(len(items)==1,"请指定该工程已登记的工单。")
        frozen=[]
        for gid,ref in items:
            require(re.fullmatch("g-[a-f0-9]{10}",gid) and HEX.fullmatch(ref))
            number=2 if os.path.lexists(root/gid/"order-2.json") else 1
            frozen.append((gid,ref,number))
    return frozen


@contextmanager
def _locked_inbox(inbox):
    fd=os.open(directory(inbox,private=True),os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW)
    try:
        acquire_command(fd,fcntl.LOCK_EX,wait=2)
        require(os.path.samestat(os.fstat(fd),inbox.stat()))
        yield
    finally:
        os.close(fd)


def _binding(inbox,trial):
    return encode(dict(inbox=checksum(os.fsencode(inbox)),trial=trial))


def _check_inbox(operator,inbox):
    # The local binding is private. No path, file name or installation secret
    # from the reviewer is included in the receipt consumed by the workbench.
    with _locked_inbox(inbox):
        for child in inbox.iterdir():
            ref=transfer_ref(child)
            require(HEX.fullmatch(ref),"首次收件需要独立的空目录。")
            directory(child,private=True)
            bound=operator.home/ref/"inbox.json"
            require(read(bound,512)==_binding(inbox,ref),"请核对原收件目录。")
            require(child.name==ref or not os.path.lexists(inbox/ref))


def _open(site,number,ref):
    if site.latest()!=number or not work_order.awaiting_trial(site.folder,number):
        return False
    queue=site.private/"trial-requests"
    return (parse(read(site.folder/f"trial-{number}.json",128))==ref
            and not any(os.path.lexists(queue/(ref+ext)) for ext in _BLOCKING))


def _deliver(site,operator,originals,inbox,number,ref):
    raw,files,_=_test_copy(site,originals)
    require(checksum(raw)==ref)
    target=inbox/ref
    archive=_out(operator,ref)
    binding=archive/"inbox.json"
    prepared=archive/"prepared.json"
    local=archive/"received.json"
    queue=directory(site.private/"trial-requests",private=True)
    sent=queue/(ref+work_order.RECEIPT_SUFFIX)
    trial=archive/"trial.json"
    bound=_binding(inbox,ref)
    previous=work_order.received(queue,site.mandate,number,ref,site.reviewer)
    if not os.path.lexists(binding):
        # A manual inspect has no delivery authorization. Never attach our
        # receipt to an old or otherwise unowned working tree.
        require(not previous and not any(os.path.lexists(p) for p in (target,local,trial,prepared)),
                "已有人工试件或不完整的收件记录。请核对原记录。")
        operator.check(site)
        publish_once(binding,bound)
        sync(operator.home)
    require(read(binding,512)==bound,"该试件已绑定另一收件目录。")
    if previous or os.path.lexists(local):
        require(read(trial,work_order.LIMIT)==raw and os.path.lexists(local))

    def current():
        directory(inbox,private=True)
        require(read(binding,512)==bound and _open(site,number,ref))
        require(read(queue/(ref+".json"),work_order.LIMIT)==raw)
        operator.check(site)

    def before_copy():
        # These are independent trees, including every unchanged source.
        materials(originals,site.sources)
        materials(site.source,site.sources,sealed=True)
        current()

    def prepare():
        before_copy()
        publish_once(prepared,transfer_id(target))
        current()

    if os.path.lexists(prepared):
        require(read(prepared,512)==transfer_id(target))
    if not os.path.lexists(target):
        require(not os.path.lexists(trial) and not previous and not os.path.lexists(local),
                "领过的副本已缺失，不会重新写入。")
        write_copy(target,files,prepared=prepared,before_publish=prepare)
    require(read(prepared,512)==transfer_id(target))
    require(materials(directory(target,private=True))==files,"请核对原先领取的试件。")
    sync(inbox)
    current()
    publish_once(trial,raw)
    record=work_order.receiving(site.mandate,number,ref,site.reviewer)
    signed=operator.attest(site,record,local,sent)
    publish_once(local,encode(signed))
    require(read(trial,work_order.LIMIT)==raw and site.trial(number)[1]==raw)
    require(materials(directory(target,private=True))==files and read(prepared,512)==transfer_id(target))
    before_copy()
    publish_once(sent,encode(signed))
    return dict(status="existing" if previous else "received",trial=ref)


def _check(data,operator,originals,inbox,item):
    gid,mandate,number=item
    with command(data,gid,exclusive=True,wait=1.5):
        accepted=os.path.lexists(data/"work"/"goals"/gid/"acceptance.json")
        site=Site(data,gid,accepted=accepted)
        operator.check(site)
        require(site.mref==mandate,"工单委托变更，请重新核对。")
        if (accepted or not work_order.awaiting_trial(site.folder,number) or site.latest()!=number
                or site.owner_decision() is not None):
            return dict(status="skipped")
        path=site.folder/f"trial-{number}.json"
        if not os.path.lexists(path):
            return dict(status="waiting")
        ref=parse(read(path,128))
        require(type(ref) is str and HEX.fullmatch(ref))
        if not _open(site,number,ref):
            return dict(status="skipped")
        with _locked_inbox(inbox):
            return _deliver(site,operator,originals,inbox,number,ref)


def receive(data,operator,originals,inbox,*,goal,wait):
    """Take one snapshot, optionally wait for it, never submit or execute."""
    require(type(wait) is int and 0<=wait<=3600,"等候秒数须在 0 到 3600 之间。")
    require(operator.role=="reviewer" and not os.path.lexists(operator.home/"STOP"),
            "独审身份不可用。")
    for a,b in combinations((data,operator.home,originals,inbox),2):
        apart(a,b)
    config=engineering.settings(data,None,None,None,None)
    require(config["reviewer"]==operator.person,"请用本工程实际受托的独审身份接收。")
    batch=_snapshot(data,goal,config["orders"])
    require(materials(originals)==materials(data/"samples",sealed=True),"独审原件不符。")
    _check_inbox(operator,inbox)
    pending=list(batch)
    rows,quiet={},{}
    deadline=monotonic()+wait
    while pending:
        for item in pending.copy():
            gid,_,number=item
            try:
                now=monotonic()
                stamp=wait_stamp(data,operator.home,gid)
                if gid in quiet and now<deadline:
                    prior,until=quiet[gid]
                    if prior==stamp and now<until:
                        continue
                result=_check(data,operator,originals,inbox,item)
                quiet[gid]=(stamp,now+15)
            except BlockingIOError:
                quiet.pop(gid,None)
                result=dict(status="waiting")
            except _INVALID:
                result=dict(status="attention",message="请核对任期、原件、受托身份和原收件目录。")
            rows[gid]=dict(goal=gid,round=number,**result)
            if result["status"]!="waiting":
                pending.remove(item)
        remaining=deadline-monotonic()
        if not pending or remaining<=0:
            break
        sleep(min(remaining,1.0))
    return dict(orders=[rows[g] for g,_,_ in batch])
