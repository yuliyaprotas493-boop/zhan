"""Show an editor the existing interaction, its constraints and the path its data follows."""
from collections import Counter
from io import StringIO
from pathlib import PurePosixPath
import re

from .interaction_map import _EXTENSIONS, _value_flow, _words
from .source_map import _cost


def menu(rows, paths, files):
    labels = []
    for index, r in enumerate(rows, 1):
        lines = files[paths[r.file]][:65536].split("\n")
        region = " ".join(lines[max(r.first-3,0):r.last])
        name = re.findall(r'(?:htmlFor|name|id)\s*=\s*"([\w.-]+)"', region)
        captions = re.findall(r'>([^<>{}]{2,34})</label>', region)
        limits = []
        if r.binding:
            for line in lines:
                if len(line) < 520 and re.search(r"\b"+re.escape(r.binding)+r"\b",line):
                    limits += re.findall(r"\.length\s*[<>=!]+\s*\d+",line)
        details = dict.fromkeys([PurePosixPath(paths[r.file]).stem, *name, *captions, r.label,
                                 r.binding, *limits[:2]])
        labels.append(f"{index}. " + " ".join(x for x in details if x)[:160] + "\n")
    return "".join(labels)


def related(paths, files, row, subject):
    """Keep existing checks and complete consumers. Other views are read-only examples."""
    lines = {(i,n):s for i,path in paths.items() if PurePosixPath(path).suffix.lower() in _EXTENSIONS
             for n,s in enumerate(StringIO(files[path][:65536],newline="\n"),1) if len(s) <= 520}
    flow = _value_flow(lines, row.binding)
    weighted = {}

    def include(i,first,last,priority):
        for n in range(max(first,1),last+1):
            key = i,n
            if key in lines and lines[key].strip():
                weighted[key] = min(priority,weighted.get(key,100))

    include(row.file,row.first-1,row.last,0)
    include(row.file,row.first-3,row.last+2,6)
    editable = {row.file}
    for (i,n),level in flow.items():
        line = lines[i,n]
        if i == row.file:
            include(i,n,n,0 if level == 0 else 4)
            if level == 0 and ".length" in line:
                include(i,n-1,n+2,1)
        if "useMemo(" in line or ".map(" in line:
            # A derived array and the UI that consumes it are a single user operation.
            if i != row.file and "useMemo(" not in line:
                continue
            editable.add(i)
            include(i,n-1,n,0)
            for end in range(n+1,n+18):
                value = lines.get((i,end),"")
                include(i,end,end,0)
                if re.match(r"^\s*}\s*,\s*\[|^\s*</button>|^\s*\)\s*\)\s*[;}]?", value):
                    break
        if level == 0 and i != row.file and not line.lstrip().startswith("const ["):
            include(i,n,n,5)

    # Find examples already handling the requested object, with its label, identity,
    # collection filter and event handler. These examples grant no new edit scope.
    words = _words(subject)
    hits = Counter()
    examples = {}
    for (i,n),line in lines.items():
        if i in editable or not words or not words & _words(line):
            continue
        hits[i] += 1
        for at in range(n-8,n+17):
            if "onClick=" in lines.get((i,at),"") and any(
                    ".map(" in lines.get((i,j),"") for j in range(at-5,at+1)):
                examples.setdefault(i,set()).add(at)
    if examples:
        i = max(examples,key=lambda j:(hits[j],-j))
        for at in sorted(examples[i])[:2]:
            include(i,at-2,at+8,1)
            for n in range(at-25,at):
                if re.search(r"const \{|\.filter\(|if \(!|\.map\(",lines.get((i,n),"")):
                    include(i,n,n,2)
    for (i,n) in list(weighted):
        if i in editable and "useMemo(" in lines[i,n]:
            for k in range(n-10,n):
                if re.search(r"\.(?:filter|map)\(", lines.get((i,k),"")):
                    include(i,k,k,1)
    names = {m[1] for k in weighted if k[0] not in editable and weighted[k]<=2
             if (m:=re.search(r"const \{[^}]+\}\s*=\s*\w+\.(\w+)",lines[k]))}
    if names:
        for (i,n),line in lines.items():
            if i in editable and any(re.search(r"\bconst "+re.escape(name)+r"\s*=",line) for name in names):
                include(i,n,n,0)
    return lines,weighted,editable


def pack(paths, files, lines, weighted, editable, budget):
    # Fully visible, unique lines can be addressed without retyping source. Never
    # make a partial final line of a truncated source into a valid anchor.
    labels = {}
    chosen = {}
    anchors = {}
    for key in sorted(weighted, key=lambda k:(weighted[k],k)):
        i,n = key
        path = paths[i]
        value = lines[key]
        if not value.strip() or len(value) > 520:
            continue
        pos = files[path].find(value)
        can_edit = (i in editable and pos>=0 and pos==files[path].rfind(value)
                    and (pos==0 or files[path][pos-1]=="\n")
                    and (value.endswith("\n") or pos+len(value)==len(files[path])))
        tag = f"{i}:{n}"
        category = "可修改" if i in editable else "参考"
        header = f"{category} {i} {PurePosixPath(path).name}\n"
        text = (tag if can_edit else "-") + "|" + value.rstrip("\r\n") + "\n"
        cost = _cost(text + (header if i not in labels else ""))
        if cost <= budget:
            budget -= cost
            labels[i] = header
            chosen[key] = text
            if can_edit:
                anchors[tag] = key
    parts = []
    for i in sorted(labels,key=lambda j:(j in editable,j)):
        parts.append(labels[i])
        parts += [chosen[k] for k in sorted(chosen) if k[0]==i]
    return "".join(parts), anchors, {k:lines[k] for k in chosen}
