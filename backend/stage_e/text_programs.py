"""Installed pair of persistent local programs, with a live parent per invocation.

Owners opt in on the personal desk. Public bindings survive a restart. Each
private key is created and used by its role process, never read by the server.
All processes run as the same trusted local OS account.
"""
from contextlib import contextmanager
import fcntl
import os
from pathlib import Path
import select
import socket
import stat
import struct
import subprocess
import sys
from tempfile import TemporaryDirectory
import threading

from batch2_protocol import digest
from verification.review_sources import directory, parse, read, require
from . import text_scope as scope, work_order
from .local_project import _publish

BINARY = "backend/text-editor-rust/target/release/zhan-text-edit"
COMMAND = "--installed-text-role"
PIN = "text-programs.json"
ROLES = tuple(scope.PROGRAMS)


def location(profile):
    return profile.with_name("zhan-text-"+digest(str(profile)))


def _public(root):
    identities={}
    directory(root,private=True)
    for role in ROLES:
        home=directory(root/role,private=True)
        require(not os.path.lexists(home/"STOP"),"该程序已停用。")
        info=(home/".identity").lstat()
        require(stat.S_ISREG(info.st_mode) and info.st_nlink==1
                and info.st_uid==os.getuid() and not info.st_mode & 0o077)
        identities[role]=parse(read(home/"public.json",4096))
    work_order.separate(**identities)
    require(scope.local(**identities))
    return identities


def _record(owner,people):
    return dict(protocol=scope.SCHEMA,owner=owner,programs=people)


def binding(profile,owner,plan=None):
    """An absent or changed key is a hold, never an invitation to re-key."""
    directory(profile,private=True)
    root=location(profile)
    people=_public(root)
    record=_record(owner,people)
    require(parse(read(root/"binding.json",4096))==record
            and parse(read(profile/PIN,4096))==digest(record))
    if plan is not None:
        require(people=={k:plan[k] for k in ROLES})
    return people


def _seal(seal):
    from .continuity.trial import ProjectSeal
    require(isinstance(seal,ProjectSeal) and BINARY in seal.binaries and seal.intact(),
            "请使用完整的本机文字修订安装包。")


class Launcher:
    """One live socket per child. Stopping a workspace withdraws further signing."""
    def __init__(self,seal,profile,owner):
        _seal(seal)
        self.seal,self.profile,self.owner=seal,profile,owner
        self.lock=threading.Lock()
        self.links=set()
        self.stopped=False

    @contextmanager
    def channel(self):
        with _pair() as (parent,child):
            with self.lock:
                require(not self.stopped)
                self.links.add(parent)
            try:
                yield child
            finally:
                with self.lock:
                    self.links.discard(parent)

    def close(self):
        with self.lock:
            self.stopped=True
            for link in self.links:
                link.shutdown(socket.SHUT_RDWR)

    def invoke(self,role,operation,*,slot=None,goal=None,request_id=None):
        _seal(self.seal)
        require(role in ROLES and operation in ("enroll","check","work","links"))
        with self.channel() as child, TemporaryDirectory(dir="/tmp",prefix="zhan-role-") as scratch:
            request=work_order.encoded(dict(role=role,operation=operation,slot=slot,goal=goal,requestId=request_id,
                profile=str(self.profile),owner=self.owner,package=self.seal.digest,
                scratch=scratch,channel=child.fileno()))
            result=subprocess.run([sys.executable,"-IB",str(self.seal.root/"start.py"),COMMAND],
                input=request,pass_fds=(child.fileno(),),stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,
                cwd=scratch,env={"LC_ALL":"C.UTF-8","PATH":"/usr/bin:/bin"},timeout=120,check=False)
        require(result.returncode==0 and len(result.stdout)<=1024,"本机岗位未能完成本次工作。")
        reply=parse(result.stdout)
        require(type(reply) is dict and set(reply)=={"status"} and
                reply["status"] in ("ready","progress","wait","done","hold"))
        return reply["status"]


@contextmanager
def _pair():
    parent,child=socket.socketpair()
    with parent,child:
        yield parent,child


def enroll(seal,profile,owner,authorize):
    """Only called by the explicit, authenticated personal form action."""
    from .project_shelf import _publish_rename
    require(authorize() is True)
    directory(profile,private=True)
    engine=Launcher(seal,profile,owner)
    fd=os.open(profile,os.O_DIRECTORY|os.O_RDONLY|os.O_NOFOLLOW)
    try:
        fcntl.flock(fd,fcntl.LOCK_EX)
        require(authorize() is True)
        root=location(profile)
        if not os.path.lexists(root):
            require(not os.path.lexists(profile/PIN),"本机程序原身份缺失。请恢复原目录。")
            with TemporaryDirectory(dir=root.parent,prefix="zhan-enroll-") as tmp:
                stage=Path(tmp)/"pair"
                stage.mkdir(mode=0o700)
                for role in ROLES:
                    require(authorize() is True)
                    require(engine.invoke(role,"enroll",slot=Path(tmp).name)=="ready")
                _publish(stage/"binding.json",_record(owner,_public(stage)))
                require(authorize() is True)
                _publish_rename(stage,root)
        # A stop between the atomic rename and writing the pin may be retried.
        record=_record(owner,_public(root))
        require(record==parse(read(root/"binding.json",4096)) and authorize() is True)
        _publish(profile/PIN,digest(record))
        for role in ROLES:
            require(engine.invoke(role,"check")=="ready")
        require(authorize() is True)
        return binding(profile,owner)
    finally:
        engine.close()
        os.close(fd)


def run_child(seal):
    """This entry accepts no code, filenames, methods, verdicts or signature bytes."""
    from . import engineering
    _seal(seal)
    raw=sys.stdin.buffer.read(16385)
    require(0<len(raw)<=16384)
    job=parse(raw)
    require(type(job) is dict and set(job)=={"profile","package","owner","channel","role","requestId",
            "operation","scratch","slot","goal"} and job["package"]==seal.digest)
    role,operation=job["role"],job["operation"]
    require(role in ROLES and operation in ("enroll","check","work","links"))
    if operation=="links":
        from verification.review_sources import HEX
        require(role=="reviewer" and type(job["requestId"]) is str and HEX.fullmatch(job["requestId"]))
    else:
        require(job["requestId"] is None)
    profile=directory(Path(job["profile"]),private=True)
    scratch=directory(Path(job["scratch"]),private=True)
    require(scratch==Path.cwd() and scratch.parent==Path("/tmp") and
            scratch.name.startswith("zhan-role-") and not any(scratch.iterdir()))
    with socket.socket(fileno=job["channel"]) as link:
        pid,uid,_=struct.unpack("3i",link.getsockopt(socket.SOL_SOCKET,socket.SO_PEERCRED,12))
        def current():
            require(uid==os.getuid() and pid==os.getppid() and pid>1
                    and not select.select([link],[],[],0)[0])
            _seal(seal)
            return True
        current()
        if operation=="enroll":
            name=job["slot"]
            require(type(name) is str and name.startswith("zhan-enroll-") and Path(name).name==name
                    and job["goal"] is None and not os.path.lexists(location(profile))
                    and not os.path.lexists(profile/PIN))
            root=directory(directory(profile.parent/name,private=True)/"pair",private=True)
            person=engineering.create(root/role,role,*scope.PROGRAMS[role],service=True)
            require(engineering.Operator(root/role,role,service=True).person==person)
            current()
            return dict(status="ready")
        people=binding(profile,job["owner"])
        home=location(profile)/role
        if operation=="check":
            require(job["slot"] is job["goal"] is None)
            require(engineering.Operator(home,role,service=True).person==people[role])
            current()
            return dict(status="ready")
        from .text_worker import perform
        return dict(status=perform(job,profile,people,home,seal.root/BINARY,current,scratch))
