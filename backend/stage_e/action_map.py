"""Bounded action → state → UI and keyboard source hints, never edit authority."""
from collections import defaultdict, deque
from hashlib import sha256
import json
from pathlib import Path
import posixpath
import re
import subprocess
import unicodedata

from . import ts_preflight as tool
from .source_map import _cost


def _parse(files):
    if type(files) is not dict or not 1 <= len(files) <= 99:
        return {}
    inputs, total = {}, 0
    for path, text in files.items():
        inputs.update(tool._inputs({path: text}))
        total += len(text.encode())
        if total > 4 * 1024 * 1024:
            return {}
    paths = sorted(inputs)
    node = tool._node()
    extension = tool._HELPER.with_name("action_map.cjs")
    if not paths or not node or any(not p.is_file() or p.is_symlink() for p in (tool._HELPER, extension)):
        return {}
    payload = json.dumps([inputs[p] for p in paths], ensure_ascii=False).encode()
    memo = tool._parses.get()
    stamp = tool._credentials(extension) if memo is not None else None
    key = (stamp, "--actions", tuple(paths), sha256(payload).digest()) if stamp else None
    if key and key in memo:
        raw = memo[key]
    else:
        raw = subprocess.run([str(Path(node).resolve()), "--max-old-space-size=512", "--no-addons",
                              str(tool._HELPER), "--actions"], input=payload, stdout=subprocess.PIPE,
                             stderr=subprocess.DEVNULL, check=True, env={"LANG": "C.UTF-8"},
                             cwd=tool._HELPER.parent, timeout=20).stdout
    if len(raw) > 8 * 1024 * 1024:
        return {}
    parsed = dict(zip(paths, json.loads(raw), strict=True))
    if key and len(memo)<4 and len(raw)<=512*1024 and stamp==tool._credentials(extension):
        memo[key] = raw
    return parsed


def _row(scope, kind, at, evidence):
    return dict(path=scope[0], component=scope[1], kind=kind, first=at["first"], last=at["last"],
                evidence=" ".join(evidence.split())[:200])


def _edges(units, owners):
    # Resolve imports only against unambiguous names in the supplied text map.
    modules, imports, edges = defaultdict(set), {}, defaultdict(list)
    for path in units:
        stem = posixpath.splitext(path)[0]
        modules[stem].add(path)
        if stem.endswith("/index"):
            modules[posixpath.dirname(stem)].add(path)
    exports = {(p, "default" if c["default"] else n): (p, n)
               for (p, n), c in owners.items() if c["exported"]}
    for path, unit in units.items():
        for local, spec, original in unit["imports"]:
            if not spec.startswith(("./", "../")):
                continue
            dest = posixpath.normpath(posixpath.join(posixpath.dirname(path), spec))
            matches = {dest} if dest in units else modules[re.sub(r"\.jsx?$", "", dest)]
            if len(matches) == 1:
                imports[path, local] = exports.get((next(iter(matches)), original))

    # Bound cross products even on highly repetitive generated code.
    remaining = 32768
    for scope, c in owners.items():
        def resolve(name):
            key = scope[0], name
            return imports.get(key, key)

        for b in c["bindings"]:
            child = resolve(b["child"])
            props = owners.get(child, {}).get("props", [])
            remaining -= len(props)
            if remaining < 0:
                raise ValueError("too many component bindings")
            for prop, local in props:
                if (prop and prop != b["prop"]) or not local:
                    continue
                dest = local if prop else local + "." + b["prop"]
                for ref, arg in ([(b["target"], None)] if b["target"] else b["calls"]):
                    row = _row(scope, "prop", b, f'{b["child"]}.{b["prop"]} ← {ref}')
                    edges[child, dest].append((scope, ref, arg, row))
        for b in c["links"]:
            name = b["local"]
            if not name:
                continue
            if "hook" in b:
                hook = resolve(b["hook"])
                outputs = owners.get(hook, {}).get("returns", [])
                remaining -= len(outputs)
                if remaining < 0:
                    raise ValueError("too many hook bindings")
                for member, ref in outputs:
                    if b.get("slot", member) == member:
                        dest = name if "slot" in b else name + "." + member
                        row = _row(scope, "hook", b, f'{dest} ← {b["hook"]}().{member}')
                        edges[scope, dest].append((hook, ref, None, row))
            else:
                row = _row(scope, "prop", b, f'{name} ← {b["target"]}')
                edges[scope, name].append((scope, b["target"], None, row))
        for h in c["handlers"]:
            for ref, arg in h["calls"] or [("", None)]:
                row = _row(scope, "handler", h, h["local"] + " → " + _call(ref, arg))
                edges[scope, h["local"]].append((scope, ref, arg, row))
    return edges


def _call(name, arg):
    return name if arg is None else f"{name}({json.dumps(arg, ensure_ascii=False)})"


def _trace(edges, scope, ref, arg=None):
    todo, seen = deque([(scope, ref, arg, ())]), set()
    while todo and len(seen) < 48:
        scope, ref, arg, trail = todo.popleft()
        if (scope, ref, arg) in seen:
            continue
        seen.add((scope, ref, arg))
        yield scope, ref, arg, trail
        if len(trail) >= 8:
            continue
        prefix = ref
        while prefix:
            links = edges.get((scope, prefix))
            if links:
                for dest, name, value, row in links[:8]:
                    todo.append((dest, name + ref[len(prefix):], arg if value is None else value, (*trail, row)))
                break
            prefix = prefix.rpartition(".")[0]


def _norm(s):
    return "".join(unicodedata.normalize("NFKC", s).casefold().split())


def _score(clue, labels):
    # Prefer a full visible caption. Support a partial literal when it is distinctive.
    best = 0
    for label in labels:
        s = _norm(label)
        if s == clue:
            return 1000
        if len(s) > 1 and s in clue:
            best = max(best, 500 + len(s))
        elif len(clue) >= 2 and clue in s:
            best = max(best, 250 - len(s))
        else:
            parts = re.findall(r"[a-z0-9]{3,}|[\u3400-\u9fff]{2,}", label.casefold())
            best = max(best, sum(len(p) for p in parts if p in clue))
    return best


def _candidates(units, clue):
    owners = {(path, c["name"]): c for path, u in units.items() for c in u["owners"]}
    actions = [(_score(clue, a["labels"]), scope, a) for scope, c in owners.items() for a in c["actions"]]
    actions.sort(key=lambda t: -t[0])
    if not actions or not actions[0][0]:
        return
    edges = _edges(units, owners)
    states, regions, keys = {}, defaultdict(list), defaultdict(list)
    for scope, c in owners.items():
        for s in c["states"]:
            states[scope, s["setter"]] = s
        for r in c["regions"]:
            row = _row(scope, "region", r, r["state"] + " === " + json.dumps(r["when"], ensure_ascii=False))
            for dst, name, _, via in _trace(edges, scope, r["state"]):
                regions[dst, name].append((r["when"], row, via))
        for k in c["keys"]:
            for name, arg in k["calls"]:
                row = _row(scope, "key", k, " ".join([k["event"], *k["keys"], "→", _call(name, arg)]))
                for dst, sym, _, via in _trace(edges, scope, name, arg):
                    keys[dst, sym].append((row, via))

    for score, scope, a in actions[:4]:
        if score != actions[0][0]:
            break
        events = [event + " → " + ", ".join(_call(n, v) for n, v in calls) for event, calls in a["events"]]
        yield _row(scope, "action", a, " · ".join([a["tag"], *a["labels"], *events]))
        found, related, extra = [], [], []
        # Keep secondary event names as evidence. Follow their bodies only
        # when there is no explicit main activation to follow.
        primary = [e for e in a["events"] if e[0] == "onClick" and e[1]]
        for _, calls in primary or a["events"]:
            for name, arg in calls:
                for dst, sym, val, via in _trace(edges, scope, name, arg):
                    extra.extend(via)
                    state = states.get((dst, sym))
                    if not state:
                        continue
                    hits = keys[dst, sym][:4]
                    hits += [(r, trail) for when, r, trail in regions[dst, state["state"]]
                             if when == val or val is None and type(when) is bool][:6]
                    if hits:
                        related.extend(via)
                        for row, trail in hits:
                            found.append(row)
                            related.extend(trail)
                    extra.append(_row(dst, "state", state, sym + " → " + state["state"]))
        yield from found
        yield from related
        yield from extra


def _pack(files, rows, budget):
    indices = {path: i for i, path in enumerate(sorted(files), 1)}
    lines, included, kept, snippets, kinds = {}, set(), [], [], set()
    for row in rows:
        path = row["path"]
        if path not in lines:
            lines[path] = re.split(r"\r\n?|[\n\u2028\u2029]", files[path])
        start, end = row["first"], row["last"]
        if not 1 <= start <= end <= min(start + 29, len(lines[path])):
            continue
        signature = (path, row["kind"], start, end)
        if signature in kinds:
            continue
        kinds.add(signature)
        add = [(path, n) for n in range(start, end + 1) if (path, n) not in included]
        if not add:
            kept.append(row)
            if len(kept) >= 32:
                break
            continue
        text = "\n".join(f"{indices[p]}:{n}|{lines[p][n-1]}" for p, n in add)
        if budget is not None:
            cost = _cost(text) + bool(snippets)
            if cost > budget:
                if not kept:
                    break
                continue
            budget -= cost
        snippets.append(text)
        kept.append(row)
        included.update(add)
        if len(kept) >= 32:
            break
    return kept, "\n".join(snippets)


def render(files: dict[str, str], rows: list[dict]) -> str:
    """Only original source lines, prefixed with 1-based sorted file index and line."""
    return _pack(files, rows, None)[1]


def match(files, wish, caption=None, *, strict=False):
    """Require a unique, literal action for authoring. Partial hints are for browsing only."""
    try:
        units = _parse(files)
        hits = []
        for u in units.values():
            for owner in u["owners"]:
                for a in owner["actions"]:
                    labels = [s for s in a["labels"] if s and s in wish and
                              (s == caption if caption else len(s) >= 4)]
                    if labels:
                        hits.append(max(labels, key=len))
        if not hits:
            return None
        if len(hits) != 1:
            return "", []
        clue = _norm(hits[0])
        if strict:
            # A prompt budget can hide another action, handler or region.
            # Check cardinality on the full graph before creating any excerpts.
            if any(unit.get("invalid") for unit in units.values()):
                return "", []
            count = sum(any(_norm(v)==clue for v in a["labels"])
                        for u in units.values() for c in u["owners"] for a in c["actions"])
            if count != 1:
                return "", []
            candidates = list(_candidates(units,clue))
            rows, _ = _pack(files,candidates,1650)
            bindings = [r for r in candidates if r["kind"] in ("action","key","region","state")]
            if (any(r not in rows for r in bindings)
                    or sum(r["kind"]=="key" for r in bindings)>1
                    or sum(r["kind"]=="region" for r in bindings)>1):
                return "", []
        else:
            rows, _ = _pack(files, _candidates(units, clue), 1650)
        if not rows or rows[0]["kind"] != "action":
            return "", []
        return hits[0], rows
    except (OSError, ValueError, KeyError, TypeError, IndexError, AttributeError, RuntimeError, subprocess.SubprocessError):
        return None


def locate(files: dict[str, str], clue: str, *, budget: int = 1900) -> list[dict]:
    """Return candidate inclusive spans. Budget approximates the cost of render()."""
    if type(clue) is not str or len(clue) > 4096 or not clue.strip() or type(budget) is not int or budget <= 0:
        return []
    try:
        return _pack(files, _candidates(_parse(files), _norm(clue)), budget)[0]
    except (OSError, ValueError, KeyError, TypeError, IndexError, AttributeError, RuntimeError, subprocess.SubprocessError):
        return []
