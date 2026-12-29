"""Find existing input paths in an authorized source copy, without executing its code."""
from collections import Counter
from dataclasses import dataclass
from io import StringIO
from pathlib import PurePosixPath
import re

from .source_map import _cost

_FORM = re.compile(r"<(input|textarea|select)\b([\s\S]{0,1200}?)(?:/>|</(?:select|textarea)>)", re.I)
_VALUE = re.compile(r"\bvalue\s*=\s*\{(?:[\w$]+\.)*([\w$]+)\}")
_LABEL = re.compile(r'\b(?:placeholder|aria-label|title)\s*=\s*(?:"([^"]{1,128})"|\{[^}"]{0,100}"([^"]{1,128})")')
_NAME = re.compile(r"\b(?:const|let|var)\s+\[?([$\w]+)")
_TOKEN = re.compile(r"[A-Za-z_$][\w$]*")
_EXTENSIONS = {".html", ".jsx", ".tsx", ".vue", ".svelte", ".js", ".ts"}


@dataclass(frozen=True)
class Control:
    file: int
    first: int
    last: int
    label: str
    binding: str


def controls(paths, files):
    """Only describe visible controls. The parent enforces the source allowlist."""
    result = []
    for i, path in paths.items():
        if PurePosixPath(path).suffix.lower() not in _EXTENSIONS:
            continue
        code = files[path][:65536]
        for m in _FORM.finditer(code):
            tag, attrs = m.groups()
            typ = re.search(r"""\btype\s*=\s*["'](\w+)["']""", attrs)
            if typ and typ[1].lower() in {"password", "hidden", "submit", "file"}:
                continue
            title = next((a or b for a, b in _LABEL.findall(attrs)), "")
            val = _VALUE.search(attrs)
            if not (title or val):
                continue
            kind = typ[1] if typ else tag
            label = " ".join(title.split())[:54] or (val[1] if val else "")
            result.append(Control(i, code.count("\n", 0, m.start()) + 1,
                                  code.count("\n", 0, m.end()) + 1, f"{kind} {label}", val[1] if val else ""))
            if len(result) >= 60:
                return result
    return result


def menu(rows):
    return "".join(f"{i}. {r.label}\n" for i, r in enumerate(rows, 1))


def _words(text):
    return set(re.findall(r"(?=([一-鿿]{2}))", text)) | {s for s in _TOKEN.findall(text) if len(s) > 3}


def _value_flow(lines, binding):
    """Follow lexical uses to derived values across module boundaries, in a bounded window."""
    if not binding:
        return {}
    frequency = Counter(w for s in lines.values() if len(s) <= 500 for w in set(_TOKEN.findall(s)))
    uses = {binding: 0}
    origins = {}
    for _ in range(3):
        added = {}
        for pos, line in lines.items():
            if len(line) > 500:
                continue
            words = set(_TOKEN.findall(line))
            if not uses.keys() & words:
                continue
            origins.setdefault(pos, min(uses[k] for k in words & uses.keys()))
            i, n = pos
            for start in range(n, max(0, n-4), -1):
                decl = _NAME.search(lines.get((i,start), ""))
                if decl:
                    if decl[1] not in uses and 3 < len(decl[1]) and frequency[decl[1]] <= 12:
                        added[decl[1]] = 1+origins[pos]
                    break
        if not added:
            break
        uses.update(added)
    return origins


def context(paths, files, control, goal, budget):
    """Use nearby source, value readers, derived data and text shared with the goal."""
    lines = {(i, n): line for i, path in paths.items() if PurePosixPath(path).suffix.lower() in _EXTENSIONS
             for n, line in enumerate(StringIO(files[path][:65536], newline="\n"), 1)}
    flow = _value_flow(lines, control.binding)
    cue = _words(goal)
    hits = Counter({p: len(cue & _words(line)) for p, line in lines.items() if len(line) <= 300})
    priorities = {}
    def include(i, n, span, weight):
        for delta in range(-span, span + 1):
            key = (i, n+delta)
            line = lines.get(key)
            if line is None or len(line) > 520:
                continue
            rank = (weight + abs(delta), len(line))
            if key not in priorities or priorities[key] > rank:
                priorities[key] = rank

    for (i, n), depth in flow.items():
        # Keep a whole control handler or derived value intact. Inline listeners
        # and dependency arrays often occur after the first lexical occurrence.
        line = lines[i, n]
        if (i == control.file and ".map(" in line) or (i != control.file and "useMemo(" in line and depth < 3):
            for at in range(n-2, n+15):
                include(i, at, 0, 1)
        if depth <= 1 and ("=" in line or "if (" in line):
            include(i, n, 1, 0 if i == control.file else 3)
            if i == control.file and control.binding in line:
                include(i, n, 0, -2)
    for n in range(control.first,control.last+1):
        include(control.file, n, 7, -2)
    for (i,n), depth in flow.items():
        include(i, n, 7, (2 if i == control.file else 6) + depth)
    counts = Counter(i for (i,n), score in hits.items() if score and i != control.file)
    for (i,n), score in hits.most_common(20):
        if score:
            include(i, n, 3, max(2, (4 if i == control.file else 8)-score))
    if counts and len(flow) < 24:
        # Related UI may already know how to open this kind of record.
        i = counts.most_common(1)[0][0]
        for (j, n), score in hits.items():
            if i != j or not score:
                continue
            for k in range(max(1, n-6), n+19):
                line = lines.get((i,k), "")
                if ("onClick=" in line or ".map(" in line or "const {" in line):
                    for a in range(k, k+(9 if "onClick=" in line else 2)):
                        include(i, a, 0, 2)
    # Include a nearby collection definition and its guard when it is read by a computation.
    for (i,n), rank in list(priorities.items()):
        if rank[0] <= 4 and re.search(r"\b(?:filter|map)\(", lines[i,n]):
            for a in range(n-8,n+2):
                if (i,a) in lines and re.search(r"\b(?:filter|map)\(", lines[i,a]):
                    include(i, a, 0, 2)
    props = set()
    for key, rank in priorities.items():
        if rank[0] <= 2 and "const {" in lines[key]:
            props.update(re.findall(r"=\s*\w+\.(\w+)\s*;", lines[key]))
    if props:
        for (i,n), line in lines.items():
            decl = _NAME.search(line)
            if decl and decl[1] in props:
                include(i, n, 0, 1)
    relevant = {control.file}
    chosen = {}
    for key in sorted(priorities, key=lambda p: (priorities[p], p)):
        i, n = key
        line = lines[key]
        if i not in relevant and len(relevant) >= 6:
            continue
        cost = _cost(f"{i}:{n}|" + line.rstrip("\r\n") + "\n")
        if i not in relevant:
            cost += _cost(f"{i} {paths[i]}\n")
        if cost <= budget:
            chosen[key] = line
            budget -= cost
            relevant.add(i)
    return {i:paths[i] for i in sorted(relevant)}, chosen
