"""Make an existing, gesture-only return action discoverable near an editable field."""
from hashlib import sha256
import re
import subprocess

from . import ts_preflight as tool
from .local_author import _require


def inventory(files):
    try:
        _require(type(files) is dict)
        files = files.copy()
        paths,rows = tool.inventory(files, "--back-link")
        result = []
        for r in rows:
            _require(set(r)=={"index","component","handler","label","first","trigger","line","declaration"})
            index = r.pop("index")
            _require(type(index) is int and 0<=index<len(paths))
            path = paths[index]
            source = files[path]
            _require(all(type(r[k]) is int for k in ("line","first","declaration","trigger")))
            _require(all(re.fullmatch(r"[a-zA-Z_$][\w$]*",r[k]) for k in ("component","handler")))
            _require(0<len(r["label"])<=100 and r["label"].isprintable())
            lines = source.splitlines(keepends=True)
            if (re.search(r"[\v\f\x1c-\x1e\x85\u2028\u2029]|\r(?!\n)",source)
                    or not 1<=r["declaration"]<r["first"]<=r["trigger"]<r["line"]<=len(lines)):
                continue
            anchor = lines[r["line"]-1]
            if (len(anchor)>1024 or not re.match(r"^[ \t]*<textarea(?:\s|>)",anchor) or
                    source.count(anchor)!=1 or source.find(anchor)!=source.rfind(anchor)):
                continue
            result.append(dict(**r,path=path,anchor=anchor,digest=sha256(source.encode()).hexdigest()))
        return result
    except (OSError, ValueError, KeyError, TypeError, IndexError, AttributeError, RuntimeError, subprocess.SubprocessError):
        return []


def compose(files,row):
    matches = [r for r in inventory(files) if r==row]
    _require(len(matches)==1,"不能确认原有的退出动作。")
    site, = matches
    old = site["anchor"]
    indent = old[:len(old)-len(old.lstrip())]
    end = "\r\n" if old.endswith("\r\n") else "\n"
    style = ('style={{ minWidth:44, minHeight:44, flexShrink:0, padding:0, background:"transparent", '
             'color:"inherit", border:0, font:"inherit", cursor:"pointer" }}')
    extra = ('<button type="button" aria-label="返回上一页" onClick={'+site["handler"]+'} '
             +style+'>返回</button>')
    return [dict(path=site["path"],old=old,new=indent+extra+end+old)]
