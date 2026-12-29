"""Verify a single group of buttons against existing React state, without rendering."""
from collections import Counter
import re
import subprocess

from . import action_map, ts_preflight as tool


def _parse(files):
    paths, units = tool.inventory(files, "--choice-state")
    return dict(zip(paths,units,strict=True))


def _resolve(edges, scope, ref):
    # The navigation graph can offer several possible consumers. For an edit
    # accept only a single chain of plain prop aliases and hook return values.
    for _ in range(9):
        prefix = ref
        while prefix and (scope,prefix) not in edges:
            prefix = prefix.rpartition(".")[0]
        if not prefix:
            return scope,ref
        links = edges[scope,prefix]
        if len(links) != 1:
            return None
        scope, target, arg, row = links[0]
        if not target or arg is not None or row["kind"] not in {"prop","hook"}:
            return None
        ref = target + ref[len(prefix):]
    return None


def _edit(source, row):
    if re.search(r"[\v\f\x1c-\x1e\x85]", source):
        return
    lines = source.splitlines(keepends=True)
    first, last, column = row["first"],row["last"],row["column"]
    if (not all(type(n) is int and n > 0 for n in (first,last,column))
            or not first <= last <= min(first+24,len(lines))):
        return
    old = "".join(lines[first-1:last])
    at = column - 1
    if (not old or len(old) > 4096 or source.count(old) != 1
            or not re.match(r"<button\s",old[at:]) or not old.startswith("<button", at)):
        return
    pos = at + len("<button")
    new = old[:pos] + " aria-pressed={" + row["expression"] + "}" + old[pos:]
    return dict(path=row["path"],old=old,new=new)


def inventory(files):
    """Return supported, unambiguous groups. All coordinates are one-based."""
    if type(files) is not dict or not 1 <= len(files) <= 99:
        return []
    try:
        files = files.copy()
        units = _parse(files)
        owners = {(p,c["name"]): c for p,u in units.items() for c in u["owners"]}
        for c in owners.values():
            # Inline calls through a prop are not simple forwarding.
            for b in c["bindings"]:
                if b["calls"]:
                    b["target"] = ""
                    b["calls"] = []
        edges = action_map._edges(units, owners)
        pairs = {((p,fn),state,setter) for p,u in units.items() for fn,state,setter in u["hooks"]}
        names = Counter(label for u in units.values() for label in u["titles"])
        if sum(names.values()) > 64:
            return []
        result = []
        ident = r"[a-zA-Z_$][a-zA-Z0-9_$]*"
        ref = ident + r"(?:\."+ident+r"){0,5}"
        for path,u in units.items():
            for g in u["groups"]:
                scope = path,g["component"]
                if (scope not in owners or names[g["label"]] != 1 or not re.fullmatch(ident,g["component"])
                        or not re.fullmatch(ref+" === "+ref,g["expression"])
                        or not all(type(s) is str and s.isprintable() and 1 <= len(s) <= 100
                                   for s in (g["label"],*g["options"]))):
                    continue
                read = _resolve(edges,scope,g["state"])
                write = _resolve(edges,scope,g["setter"])
                if not read or not write or read[0] != write[0] or (read[0],read[1],write[1]) not in pairs:
                    continue
                row = dict(path=path, **{k:g[k] for k in (
                    "component","label","options","expression","first","last","column")})
                if _edit(files[path],row):
                    result.append(row)
        return result if len(result) <= 32 else []
    except (OSError, ValueError, TypeError, AttributeError, IndexError, KeyError, RuntimeError, subprocess.SubprocessError):
        return []


def compose(files, row):
    """Re-derive the edit exclusively from current supplied source."""
    if type(files) is dict and type(row) is dict:
        files = files.copy()
        for candidate in inventory(files):
            if candidate == row:
                return [_edit(files[candidate["path"]],candidate)]
    raise ValueError("无法核实这组选项的标题、选中判据和更新动作。")
