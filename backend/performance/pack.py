"""One immutable in-memory snapshot per trusted static workspace generation.

Use only in a private parent on a local POSIX filesystem. No mutable cross-run
cache. A host pin is mandatory. Both real trees are complete before publication.
"""
from dataclasses import dataclass
import hashlib
import json
import os
from pathlib import Path
import shutil
import stat
import struct
import subprocess

from performance.workspace_pair import _stamp, _write

LIMIT = 32 << 20


@dataclass(frozen=True)
class Pack:
    meta: tuple
    contents: tuple
    key: str


def _key(meta, contents):
    h = hashlib.sha256(b"zhan-pack-v1\0")
    h.update(json.dumps(meta,ensure_ascii=True,separators=(",",":")).encode())
    for blob in contents:
        h.update(hashlib.sha256(blob).digest())
    return h.hexdigest()


def capture(source, ignore):
    """Only host-created Pack objects are admissible. No deserialization."""
    source = Path(source)
    meta, blobs, ids = [], [], {}
    used = 0

    def visit(path):
        nonlocal used
        s = path.lstat()
        directory = stat.S_ISDIR(s.st_mode)
        if not directory and not stat.S_ISREG(s.st_mode):
            raise ValueError("unsupported member")
        attrs = tuple((key,os.getxattr(path,key,follow_symlinks=False).hex())
                      for key in sorted(os.listxattr(path,follow_symlinks=False)))
        rel = str(path.relative_to(source))
        used += len(os.fsencode(rel))+len(repr(attrs))+128
        if used > LIMIT or len(meta)>=8192 or s.st_size > LIMIT:
            raise ValueError("workspace exceeds pack limit")
        index = None
        if not directory:
            data = path.read_bytes()
            if len(data)!=s.st_size:
                raise OSError("incomplete read")
            digest = hashlib.sha256(data).digest()
            if digest not in ids:
                used += len(data)
                if used>LIMIT:
                    raise ValueError("blob limit")
                ids[digest] = len(blobs)
                blobs.append(data)
            index = ids[digest]
            if data != blobs[index]:
                raise ValueError("blob mismatch")
        meta.append((rel,index,stat.S_IMODE(s.st_mode),s.st_atime_ns,s.st_mtime_ns,attrs))
        if directory:
            names = sorted(os.listdir(path))
            skip = ignore(str(path),names)
            for name in names:
                if name not in skip:
                    visit(path/name)
        if _stamp(s)!=_stamp(path.lstat()):
            raise RuntimeError("source changed")

    if not stat.S_ISDIR(source.lstat().st_mode):
        raise ValueError("source root")
    visit(source)
    meta, blobs = tuple(meta), tuple(blobs)
    return Pack(meta,blobs,_key(meta,blobs))


def materialize(pack, pin, left, right, *, native=None):
    """Do not publish until this returns. Never unpack client-provided data."""
    roots = [Path(left),Path(right)]
    if pin!=pack.key or _key(pack.meta,pack.contents)!=pin:
        raise ValueError("generation mismatch")
    if (roots[0].parent.resolve(strict=True)!=roots[1].parent.resolve(strict=True)
            or roots[0].name==roots[1].name or not pack.meta or pack.meta[0][:2]!=(".",None)):
        raise ValueError("invalid roots")
    made = []
    frames = bytearray()
    try:
        for root in roots:
            root.mkdir(mode=0o700)
            made.append(root)
        logical = 0
        for rel,index,*_ in pack.meta[1:]:
            name = Path(rel)
            if not name.parts or name.is_absolute() or ".." in name.parts:
                raise ValueError("invalid relative path")
            if index is None:
                for root in roots:
                    (root/name).mkdir(mode=0o700)
                continue
            data = pack.contents[index]
            logical += len(data)
            if logical>LIMIT:
                raise ValueError("expanded payload too large")
            if native:
                key = os.fsencode(rel)
                frames.extend(struct.pack("<II",len(key),len(data)))
                frames.extend(key)
                frames.extend(data)
            else:
                for root in roots:
                    fd = os.open(root/name,os.O_CREAT|os.O_EXCL|os.O_WRONLY,0o600)
                    try:
                        _write(fd,data)
                    finally:
                        os.close(fd)
        if native:
            if not Path(native).is_absolute():
                raise ValueError("trusted executable required")
            subprocess.run([native,*roots],input=bytes(frames)+bytes(8),check=True,timeout=60)
        for rel,index,mode,atime,mtime,attrs in reversed(pack.meta):
            for root in roots:
                p = root/rel
                if index is not None and p.stat().st_size!=len(pack.contents[index]):
                    raise OSError("partial materialization")
                for key,value in attrs:
                    os.setxattr(p,key,bytes.fromhex(value))
                p.chmod(mode)
                os.utime(p,ns=(atime,mtime))
        return logical*2
    except BaseException:
        for root in reversed(made):
            root.chmod(0o700)
            for path,dirs,_ in os.walk(root):
                for name in dirs:
                    (Path(path)/name).chmod(0o700)
            shutil.rmtree(root)
        raise
