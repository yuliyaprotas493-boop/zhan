"""Export sanitized events of a single enrolled manual goal from a stopped,
isolated Orca directory. No network, execution, sign-off or notifications.
Run with python3 -IB. Print only the SHA-256 to pin in the receiving launcher.
"""
import argparse
from datetime import datetime
import fcntl
from hashlib import sha256
import json
import os
from pathlib import Path
import stat
import sys
from uuid import uuid4

backend = Path(__file__).resolve().parents[1]/"backend"
sys.path[:0] = [str(backend),str(backend/"orca")]
from batch2_protocol import digest
from stage_e import orca_replay as replay
import mobile_goal as mobile


def require(ok):
    if not ok:
        raise ValueError("invalid isolated replay source")


def private(path):
    info=path.lstat()
    require(path.is_absolute() and path.resolve()==path and stat.S_ISDIR(info.st_mode)
            and info.st_uid==os.getuid() and not info.st_mode & 0o077)
    return info


def retained(store,goal):
    """Use the same bounded per-goal projection as the owner's events command."""
    latest=store.mobile_events_since(goal,None)["latest"]
    floor=max(0,latest-replay.RETAINED)
    first=store.mobile_events_since(goal,floor)
    if first["resetRequired"]:
        # A migrated journal may contain fewer than 200 available entries.
        # Discover its real beginning without touching any private table.
        low,high=floor,latest
        while low<high:
            middle=(low+high)//2
            if store.mobile_events_since(goal,middle)["resetRequired"]:
                low=middle+1
            else:
                high=middle
        floor=low
        first=store.mobile_events_since(goal,floor)
    page,current,events=first,floor,[]
    while True:
        require(not page["resetRequired"] and page["latest"]==latest and
                page["cursor"]==current+len(page["items"]) and len(page["items"])<=100)
        for e in page["items"]:
            current+=1
            require(e["seq"]==current)
            events.append(e)
        if not page["more"]:
            require(current==latest)
            return floor,latest,events
        require(page["items"] and current<latest)
        page=store.mobile_events_since(goal,current)


def _sanitize(stream,event):
    # Preserve event order and link equality, not arbitrary legacy identifier strings.
    fields={"kind","seq","state","stateFrom","stateTo","revision","attentionType","attentionState"}
    require(set(event)<=fields|{"at","taskId","attentionId"})
    item={key:event[key] for key in sorted(fields & set(event))}
    at=datetime.fromisoformat(event["at"])
    require(at.tzinfo is not None)
    item["at"]=int(at.timestamp()*1000)
    item["taskId"]=digest([stream,"task",event["taskId"]])
    if "attentionId" in event:
        item["attentionId"]=digest([stream,"issue",event["attentionId"]])
    return item


def snapshot(root,goal_id):
    info=private(root)
    path,db=root/"config.json",root/"channel-tasks.json"
    for entry in (path,db):
        st=entry.lstat()
        require(stat.S_ISREG(st.st_mode) and st.st_uid==os.getuid() and not st.st_mode & 0o022 and st.st_nlink==1)
    raw=json.loads(path.read_bytes())
    require(raw["dataDir"]==str(root) and raw["db"]==str(db))
    enrolled=next(r for r in raw["goals"] if r["id"]==goal_id)
    require(not {"delegation","approvedPlan"} & set(enrolled))
    grant=enrolled["authorizationDigest"]
    original=mobile.ChannelTasks.goal_view(db,goal_id).get_task(goal_id)["goalContract"]
    require(original.get("originKind","manual")=="manual" and
            not {"intentMaterials","intentOwner","delegationBinding"} & set(original))
    config,row,store,loaded=mobile._access(path,goal_id,grant,readonly=True,observe_only=True)
    task,goal,children=loaded
    require(goal==original)
    stream=digest(["orca-replay/v1",info.st_dev,info.st_ino,goal_id,grant])
    floor,latest,events=retained(store,goal_id)
    result=dict(schema="orca-replay/v1",stream=stream,at=replay.now(),
                expires=int(goal["contract"]["expiresAt"]*1000),latest=latest,floor=floor,
                items=[_sanitize(stream,event) for event in events],state=task["state"],revision=task["revision"],
                goal=digest([stream,"task",goal_id]),steps=[digest([stream,"task",c["id"]]) for c in children],
                open=len(mobile._inbox(store,loaded,grant)["items"]))
    mobile.confirm_read(path,config,row,store,loaded)
    recent,enrollment,copy,fresh=mobile._access(path,goal_id,grant,readonly=True,observe_only=True)
    require(recent==config and fresh==loaded and retained(copy,goal_id)==(floor,latest,events)
            and os.path.samestat(info,private(root)))
    mobile.confirm_read(path,recent,enrollment,copy,fresh)
    replay.validate(result,replay.now())
    return result


def export(root,goal_id,out,replace=None):
    private(root)
    expected=private(out)
    require(not root.is_relative_to(out) and not out.is_relative_to(root))
    result=snapshot(root,goal_id)
    raw=json.dumps(result,separators=(",",":"),allow_nan=False).encode()
    require(len(raw)<=replay.LIMIT)
    handle=os.open(out,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW)
    try:
        fcntl.flock(handle,fcntl.LOCK_EX)
        require(os.path.samestat(expected,os.fstat(handle)) and os.path.samestat(expected,private(out)))
        name=replay.NAME
        tmp=".orca-replay-"+str(uuid4())
        fd=os.open(tmp,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600,dir_fd=handle)
        try:
            with os.fdopen(fd,"wb") as file:
                file.write(raw)
                file.flush()
                os.fsync(file.fileno())
            if replace is None:
                os.link(tmp,name,src_dir_fd=handle,dst_dir_fd=handle,follow_symlinks=False)
            else:
                require(replay._hash(replace))
                previous=replay.read_snapshot(out,name,limit=replay.LIMIT,sha256=replace)
                require(previous and previous["stream"]==result["stream"]
                        and previous["latest"]<=result["latest"] and previous["at"]<=result["at"])
                prior={e["seq"]:e for e in previous["items"]}
                require(all(e["seq"] not in prior or prior[e["seq"]]==e for e in result["items"]))
                os.replace(tmp,name,src_dir_fd=handle,dst_dir_fd=handle)
        finally:
            try:
                os.unlink(tmp,dir_fd=handle)
            except FileNotFoundError:
                pass
        os.fsync(handle)
    finally:
        os.close(handle)
    return sha256(raw).hexdigest()


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--isolated-root",type=Path,required=True)
    parser.add_argument("--goal",required=True)
    parser.add_argument("--out",type=Path,required=True,help="Existing private exchange directory")
    parser.add_argument("--replace-sha256",help="Replace only the exact previous copy of this same stream")
    args=parser.parse_args()
    try:
        print(export(args.isolated_root,args.goal,args.out,args.replace_sha256))
    except Exception:
        sys.exit("无法导出事件。请核对原目标登记、授权期限、隔离来源和输出位置。更新已有副本时请提供原摘要。")
