"""Native Orca channel claims. Only the channel ledger can mark work complete."""
from contextlib import contextmanager
import fcntl
import os
import stat
from tempfile import TemporaryDirectory
from time import time

from channels.channel_tasks import ChannelTasks, ChannelTaskError
from orca.task_state_machine import ChannelTaskBridge, TaskStateMachine, TaskStateError
from verification.review_sources import digest, directory, require
from .dialogue_store import Conflict, check, now
from .orca_lanes_checks import CHECKS, LINES

LEASE = 30
ERRORS = (ChannelTaskError, TaskStateError, ValueError, KeyError, TypeError, OverflowError,
          OSError, RuntimeError, AttributeError, IndexError, ArithmeticError)
_STALE = "六线任务已变动，请重新读取，核对后再继续。"
_PRIMARY, _MIRROR = "channel-tasks.json", "task-state.json"


@contextmanager
def locked(root, create=False):
    base = directory(root, private=True) / "orca-lanes"
    if create:
        base.mkdir(mode=0o700, exist_ok=True)
    if not os.path.lexists(base):
        yield None
        return
    directory(base, private=True)
    fd = os.open(base, os.O_DIRECTORY | os.O_NOFOLLOW | os.O_RDONLY)
    try:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise Conflict("另一窗口正在核对，稍后请重新读取。") from None
        require(os.path.samestat(os.fstat(fd),base.lstat()))
        yield base
    finally:
        os.close(fd)


def _bridge(path):
    return ChannelTaskBridge(ChannelTasks(path/_PRIMARY), TaskStateMachine(path/_MIRROR,lease_sec=LEASE))


def _instruction(key, pin):
    return LINES[key][1] + "　" + pin


def enqueue(base, pin, authorized):
    """Publish all six native queues together. Never repair a partial ledger by recreating it."""
    require(not os.path.lexists(base/pin))
    with TemporaryDirectory(dir=base) as temp:
        stage = directory(temp,private=True)/"new"
        stage.mkdir(mode=0o700)
        bridge = _bridge(stage)
        for key,(name,_) in LINES.items():
            bridge.channel.create_channel(name,key,instructions=pin,channel_id=key)
            task = bridge.channel.post_message(key,_instruction(key,pin))
            require(task["owner"]==key and task["state"]=="queued")
        require(bridge.import_channel_tasks()["total"]==len(LINES))
        authorized()
        stage.rename(base/pin)


def _worker(key):
    return "local-review-"+key


def _receive(task, node, key):
    received = [e for e in node["history"] if e["kind"]=="state:active"]
    require(all(e["detail"]=="claimed by "+_worker(key) for e in received)
            and len(received)==node["attempts"] and type(node["attempts"]) is int)
    row = dict(key=key,task=task["id"],revision=task["revision"],state=task["state"],attempts=len(received))
    if received:
        require(type(received[-1]["at"]) in (int,float) and 0<received[-1]["at"]<2**53/1000)
        row["receivedAt"] = int(received[-1]["at"]*1000)
    if row["state"] == "running":
        beat = node.get("heartbeat_at")
        if (node.get("worker")!=_worker(key) or node.get("state")!="active" or not node.get("lease_token")
                or node["payload"].get("channelClaimRevision")!=task["revision"] or type(beat) not in (int,float)):
            row["state"] = "interrupted"
        elif not 0<=time()-beat<=LEASE:
            row["state"] = "timeout"
    return row


def _checked(task, row, pin, data, reports):
    proof = task["result"]
    key = row["key"]
    require(type(proof) is dict and type(proof["finishedAt"]) is int
            and row["receivedAt"]<=proof["finishedAt"]<=row["receivedAt"]+LEASE*1000+1)
    report = reports.get(key) or CHECKS[key](data)
    expected = _receipt(pin,key,row["task"],row["revision"]-1,row["attempts"],
                        row["receivedAt"],proof["finishedAt"],report)
    require(digest(proof)==digest(expected))
    reports[key] = report
    row.update(report=report,finishedAt=proof["finishedAt"],receipt=digest(proof))


def _receipt(pin,key,task,claimed,attempt,received,finished,report):
    # No attachment data, user prose, review reason, arithmetic operands or lease in the receipt.
    return dict(schema="orca-lane/v1",snapshot=pin,line=key,task=task,claimRevision=claimed,attempt=attempt,
                receivedAt=received,finishedAt=finished,summary=report["summary"],reportDigest=digest(report))


def ledger(base, pin, data, reports=None):
    if reports is None:
        reports = {}
    if base is None or not os.path.lexists(base/pin):
        return None, [dict(key=k,state="new",attempts=0) for k in LINES]
    folder = directory(base/pin,private=True)
    for name in (_PRIMARY,_MIRROR,_PRIMARY+".lock",_MIRROR+".lock",_PRIMARY+".bridge.lock"):
        info = (folder/name).lstat()
        require(stat.S_ISREG(info.st_mode) and info.st_uid==os.getuid() and info.st_nlink==1
                and not info.st_mode & 0o077 and info.st_size<=4*1024*1024)
    bridge = _bridge(folder)
    channels = bridge.channel.list_channels()
    tasks = bridge.channel.list_tasks()
    mirror = {n["id"]:n for n in bridge.machine.list_tasks()}
    require(len(channels)==len(tasks)==len(mirror)==len(LINES))
    rows = []
    for i,(key,(name,_)) in enumerate(LINES.items(),1):
        channel = bridge.channel.get_channel(key)
        require(channel["name"]==name and channel["lead"]==key and channel["members"]==[key]
                and channel["instructions"]==pin)
        task = bridge.channel.get_task(f"t-{i:04d}")
        node = mirror[task["id"]]
        require(task["id"]==f"t-{i:04d}" and channel["id"]==key and
                task["channel_id"]==task["owner"]==key and task["instruction"]==_instruction(key,pin)
                and not task["parent"] and task["root"]==task["id"] and type(task["revision"]) is int
                and 0<task["revision"]<2**53 and bridge.machine.is_channel_mirror(node)
                and node["owner"]==key and node["payload"]["channel_id"]==key
                and task["state"] in ("queued","running","completed","failed","paused"))
        row = _receive(task,node,key)
        if row["state"]=="completed":
            _checked(task,row,pin,data,reports)
        else:
            require(task["result"] is None)
        rows.append(row)
    return bridge,rows


def control(bridge, rows, op, authorized):
    changed = False
    for row in rows:
        state, task = row["state"],row["task"]
        if op=="pause" and state in ("queued","running"):
            authorized()
            bridge.pause(task)
        elif op=="resume" and state in ("paused","failed","timeout","interrupted"):
            authorized()
            if state in ("timeout","interrupted"):
                # Fence a stale worker using the native transition before returning its task to the queue.
                bridge.pause(task)
            bridge.resume(task)
        else:
            continue
        changed = True
    check(changed,_STALE)


def claim(bridge, row):
    key = row["key"]
    check(row["state"]=="queued",_STALE)
    node = bridge.claim_next(_worker(key),owner=key)
    check(node is not None and node["id"]==row["task"] and node["owner"]==key
          and node["payload"]["channelClaimRevision"]==row["revision"]+1,_STALE)
    return node


def work(pin, node, data, reports):
    key = node["owner"]
    try:
        report = CHECKS[key](data)
        reports[key] = report
        return _receipt(pin,key,node["id"],node["payload"]["channelClaimRevision"],node["attempts"],
                        int(node["history"][-1]["at"]*1000),now(),report)
    except ERRORS:
        return None


def deliver(bridge, node, receipt):
    # The bridge validates the live channel revision, expiry, ancestry and the private lease again.
    if receipt is not None:
        bridge.complete(node["id"],receipt,node["lease_token"])
    else:
        bridge.fail(node["id"],"无法完成本次核对。请检查原件和本机组件。",node["lease_token"])
