"""Read-only, line-bounded JSX neighbors. A match grants no edit authority."""
import re
import subprocess
from . import ts_preflight as tool


def expand(files, scene, *, limit=9):
    """Match the actual caption, owner and line range before following compiler edges."""
    try:
        if (type(limit) is not int or limit <= 0 or type(scene) is not dict or type(files) is not dict):
            return []
        path, component = scene["path"], scene["component"]
        first, last = scene["first"], scene["last"]
        label = " ".join(scene["label"].split())
        if (not label or len(label)>120 or not re.fullmatch(r"[A-Z][\w$]*",component)
                or type(first) is not int or type(last) is not int or not 1 <= first <= last < first+20):
            return []
        files = files.copy()
        text = files[path]
        if re.search(r"\r(?!\n)|[\u2028\u2029]",text):
            return []
        paths, rows = tool.inventory(files,"--ui-context")
        index = paths.index(path)
        facts, = [r["facts"] for r in rows if r["index"] == index and r["component"] == component]
        kind = {"text":"element","action":"control","field":"control"}.get(scene["kind"])
        anchor, = [i for i,f in enumerate(facts) if f["kind"] == kind and label in f.get("labels",[])
                   and f["first"] == first and (f["last"] == last or
                   scene["kind"] == "action" and last-first == 13 and f["last"] > last)]
        lines = text.rstrip("\n").split("\n")
        seen, out = set(), []

        def add(i):
            if type(i) is not int or not 0 <= i < len(facts):
                raise ValueError
            f = facts[i]
            a,b = f["first"],f["last"]
            if (type(a) is not int or type(b) is not int or not 1 <= a <= b <= min(a+19,len(lines))
                    or f["kind"] not in ("element","list","control","handler","state","declaration")
                    or type(f["evidence"]) is not str or not 0 < len(f["evidence"]) <= 120):
                raise ValueError
            if ((a,b) in seen or (a,b) == (1,len(lines)) or any(len(s)>520 for s in lines[a-1:b])
                    or sum(map(len,lines[a-1:b]))>2200):
                return
            seen.add((a,b))
            out.append(dict(path=path,component=component,kind=f["kind"],first=a,last=b,evidence=f["evidence"]))

        add(anchor)
        if not out:
            return []
        roots = [anchor, *facts[anchor]["peers"]]
        for i in roots[1:]:
            add(i)
        direct = [j for i in roots for j in facts[i]["refs"]]
        for j in direct:
            add(j)
        for j in direct:
            for k in facts[j]["refs"]:
                add(k)
        return out[:min(limit, 9)]
    except (AttributeError, TypeError, ValueError, IndexError, KeyError, OSError, RuntimeError, subprocess.SubprocessError):
        return []
