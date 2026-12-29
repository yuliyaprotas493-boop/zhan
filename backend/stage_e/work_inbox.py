"""Crash-resumable local handoff. The caller holds the private inbox lock."""
import os
from pathlib import Path
import re
from shutil import rmtree
import stat
from tempfile import mkdtemp

from verification.review_sources import directory, encode, read, require
from .work_site import HEX, fresh, materials


def transfer_ref(child):
    # Only a name hint. The caller must prove a prior binding to this exact inbox.
    match=re.fullmatch(r"receiving-([a-f0-9]{64})-[a-z0-9_]+",child.name)
    return match[1] if match else child.name


def sync(folder):
    fd=os.open(folder,os.O_DIRECTORY|os.O_RDONLY|os.O_NOFOLLOW)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def transfer_id(destination):
    """A rename keeps the directory identity. Moving it away cannot grant a new copy."""
    matches=[p for p in destination.parent.iterdir() if transfer_ref(p)==destination.name]
    require(len(matches)==1,"找不到原来备好的副本，请核对收件目录。")
    info=directory(matches[0],private=True).stat()
    return encode([destination.name,info.st_dev,info.st_ino])


def _stage(path,raw):
    # This is exclusively the unpublished, bound staging directory. A process
    # can die mid-write. Resume a verified prefix, without any loose temp files.
    flags=os.O_APPEND|os.O_WRONLY|os.O_NOFOLLOW|os.O_NONBLOCK
    if not os.path.lexists(path):
        flags|=os.O_EXCL|os.O_CREAT
    fd=os.open(path,flags,0o600)
    try:
        st=os.fstat(fd)
        require(stat.S_ISREG(st.st_mode) and st.st_nlink==1 and st.st_uid==os.getuid()
                and not st.st_mode & 0o077 and read(path,len(raw))==raw[:st.st_size]
                and os.path.samestat(st,path.lstat()),"上次传输的部分内容已改变。")
        view=memoryview(raw)[st.st_size:]
        while view:
            written=os.write(fd,view)
            require(written>0)
            view=view[written:]
        os.fsync(fd)
    finally:
        os.close(fd)


def write_copy(destination,files,*,prepared,before_publish):
    """Complete a bound transfer, never replace a prior file or final directory."""
    from .local_project import _rename_new

    destination=fresh(destination)
    inbox=directory(destination.parent,private=True)
    ref=destination.name
    require(HEX.fullmatch(ref))
    partial=[p for p in inbox.iterdir() if transfer_ref(p)==ref]
    require(len(partial)<=1,"收件目录内有多次未完成的传输，请先核对。")
    staging=partial[0] if partial else Path(mkdtemp(dir=inbox,prefix=f"receiving-{ref}-"))
    folder=directory(staging,private=True)
    created=folder.stat()
    try:
        if not os.path.lexists(prepared):
            for name,raw in files.items():
                parent=folder
                path=Path(name)
                for part in path.parts[:-1]:
                    parent=parent/part
                    parent.mkdir(mode=0o700,exist_ok=True)
                    directory(parent,private=True)
                _stage(parent/path.name,raw)
        require(materials(folder)==files)
        for _,_,_,fd in os.fwalk(folder,topdown=False):
            os.fsync(fd)
        sync(inbox)
        before_publish()
        _rename_new(folder,destination)
        sync(inbox)
    finally:
        # After preparation this is the sole durable object which can complete
        # the transfer, even when a normal exception unwinds the caller.
        if (not partial and not os.path.lexists(prepared) and os.path.lexists(folder)
                and os.path.samestat(created,folder.lstat())):
            rmtree(folder)


def wait_stamp(data,home,goal):
    """Wake hint only. No observation here can authorize writing any material."""
    work=data/"work"
    result=[]
    for folder in (home,work,work/"goals"/goal):
        st=folder.lstat()
        result.append((st.st_dev,st.st_ino,st.st_ctime_ns,st.st_mtime_ns))
    return result
