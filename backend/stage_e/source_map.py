"""Compact hints for local file selection. No file access or inferred authority."""
from collections import Counter
from itertools import islice
import posixpath
import re


_MODULE = re.compile(r"""(?:\bfrom|\bimport(?:\s*\()?|\brequire\s*\()\s*["'](\.{1,2}/[^"'\s]+)["']""")
_PY_MODULE = re.compile(r"^[ \t]*from\s+\.(\w+)\s+import\b", re.M)
_DECL = re.compile(
    r"^[ \t]*(?:(export(?: default)?)\s+)?(?:pub\s+)?(?:async\s+)?"
    r"(?:function|class|def|fn|struct|interface|type|enum|const|let|var)\s+\[?([\w$]{2,48})\b", re.M)
_BINDING = re.compile(r"\bvalue\s*=\s*\{\s*(?:[\w$]+\.)*([\w$]{2,48})\s*\}")
_PROMPT = re.compile(r"""\bplaceholder\s*=\s*["']([^"'<>\r\n]{1,80})["']""")
_LABEL = re.compile(r"""\b(?:aria-label|title|alt)\s*=\s*["']([^"'<>\r\n]{1,80})["']""")
_CAPTION = re.compile(r">([^<>{}\r\n]{1,60})</(?:h[1-6]|label|summary|button|option|legend|title)>")
_WIDGET = re.compile(r"(?<![\w$])<([A-Z][\w$]{1,47})(?=[\s/>])")
_STYLE = re.compile(r"\.([a-zA-Z][\w-]{2,36})\b")
_DOC = re.compile(r"^#{1,3} +(.{1,50})$", re.M)


def _names(paths):
    # Keep the shortest distinct suffix of each path, including enough parent
    # directories to distinguish generic or repeated module names.
    parts = {i: path.split("/") for i, path in paths.items()}
    names = {i: p[-1] for i, p in parts.items()}
    for depth in range(2, max(map(len, parts.values())) + 1):
        counts = Counter(names.values())
        if len(counts) == len(names):
            break
        names = {i: "/".join(parts[i][-depth:]) if counts[name] > 1 else name for i, name in names.items()}
    return names


def _links(path, source, lookup):
    refs = [*_MODULE.findall(source), *(name + ".py" for name in _PY_MODULE.findall(source))]
    found = []
    for ref in refs:
        key = posixpath.normpath(posixpath.join(posixpath.dirname(path), ref))
        target = lookup.get(key) or lookup.get(key + "/index")
        if target and target not in found:
            found.append(target)
            if len(found) == 8:
                break
    return "→" + ",".join(map(str, found)) if found else ""


def _caption(label):
    text = " ".join(label.split())
    return "〈" + (text if len(text) <= 16 else text[:15] + "…") + "〉" if text else ""


def _entities(path, text, controls):
    ext = posixpath.splitext(path)[1].lower()
    if ext in (".css", ".scss", ".less"):
        yield from islice(dict.fromkeys(_STYLE.findall(text)), 4)
        return
    if ext in (".md", ".mdx"):
        yield from map(_caption, islice(_DOC.findall(text), 2))
        return
    declarations = _DECL.findall(text)
    yield from map(_caption, _PROMPT.findall(text))
    yield from _BINDING.findall(text)
    yield from (name for _, name in declarations if name in controls)
    yield from (name for public, name in declarations if public)
    yield from map(_caption, _LABEL.findall(text))
    if ext in (".tsx", ".jsx", ".js", ".vue", ".svelte", ".html"):
        yield from _WIDGET.findall(text)
    yield from map(_caption, _CAPTION.findall(text))
    yield from (name for _, name in declarations)


def _cost(text):
    """Conservative packing heuristic, not a substitute for host token accounting."""
    return len(re.findall(r"[a-zA-Z]{1,4}|[0-9]{1,3}|[ \t]{1,6}|[\s\S]", text)) + sum(
        ord(c) > 0xffff for c in text)


def compact_map(paths: dict[int, str], files: dict[str, str], budget: int) -> str:
    """Return every approved file once, adding observed hints while space remains."""
    if not paths:
        return ""
    paths = dict(sorted(paths.items()))
    names = _names(paths)
    left = -1
    for width in (240, 48, 24, 12, 6, 3):
        labels = {i: name if len(name) <= width else name[:width//2] + "…" + name[-(width//2):]
                  for i, name in names.items()}
        # Identical truncated names are misleading. Keep a distinguishing
        # part of the original name, even if that costs a few more units.
        for label, copies in Counter(labels.values()).items():
            if copies < 2:
                continue
            duplicates = {i: names[i] for i in labels if labels[i] == label}
            # Remove the common prefix *and* suffix, leaving the actual
            # distinguishing text even when identical names end in deep paths.
            start = len(posixpath.commonprefix(list(duplicates.values())))
            end = len(posixpath.commonprefix([p[start:][::-1] for p in duplicates.values()]))
            for i, name in duplicates.items():
                part = name[start:len(name)-end]
                labels[i] = "…" + part + "…" if part else name
        if len(set(labels.values())) != len(labels):
            continue
        rows = {i: f"{i} " + name for i, name in labels.items()}
        left = budget - sum(_cost(row + "\n") for row in rows.values())
        if left >= 0:
            break
    if left < 0:
        raise ValueError("材料目录过长，无法列出所有文件。")

    lookup = {p: i for i, p in paths.items()}
    stems = Counter(posixpath.splitext(p)[0] for p in paths.values())
    for i, path in paths.items():
        stem = posixpath.splitext(path)[0]
        if stems[stem] == 1:
            lookup.setdefault(stem, i)
    sources = {i: files[p][:65536] for i, p in paths.items()}
    controls = {name for text in sources.values() for name in _BINDING.findall(text)}
    candidates = {}
    for i, path in paths.items():
        source = sources[i]
        items = dict.fromkeys([_links(path, source, lookup), *islice(_entities(path, source, controls), 80)])
        items.pop(posixpath.splitext(posixpath.basename(path))[0], None)
        candidates[i] = iter(k for k in items if k)

    # Give each module a turn before spending more on a large file. A repeated
    # identifier can show a connection once, but must not crowd out other names.
    seen = Counter()
    while candidates and left >= 2:
        for i in list(candidates):
            for token in candidates[i]:
                limit = 1 if len(token) > 12 and token not in controls else 2
                if seen[token] >= limit and not token.startswith("→"):
                    continue
                cost = _cost(" " + token)
                if cost <= left:
                    rows[i] += " " + token
                    left -= cost
                    seen[token] += 1
                    break
            else:
                del candidates[i]
    return "".join(s + "\n" for s in rows.values())


def _linked(files, scene, target):
    """Follow at most one prop edge from the chosen UI or its opened region."""
    from . import action_map
    origin = scene["path"], scene["component"]
    regions = [r for r in scene["related"] if r["kind"] == "region"]
    if target == origin or any(target == (r["path"], r["component"]) for r in regions):
        return True
    units = action_map._parse(files)
    owners = {(p, c["name"]): c for p, u in units.items() for c in u["owners"]}
    for (child, _), links in action_map._edges(units, owners).items():
        if child != target:
            continue
        for parent, _, _, row in links:
            if row["kind"] != "prop" or parent == child:
                continue
            if parent == origin or any(parent == (r["path"], r["component"])
                                       and r["first"] <= row["first"] <= r["last"] for r in regions):
                return True
    return False


def connect(files, scene, wish):
    """Append one other explicitly named control or caption, never replace the anchor."""
    import subprocess
    from . import action_map, scene_match, ts_preflight, ui_context
    try:
        if type(wish) is not str or not 1 <= len(wish) <= 4096 or scene["label"] not in wish:
            return scene
        paths, groups = ts_preflight.inventory(files, "--ui-context")
        hits, counts = [], Counter()
        for group in groups:
            path = paths[group["index"]]
            for fact in group["facts"]:
                for label in fact.get("labels", ()):
                    counts[action_map._norm(label)] += 1
                    if 2 <= len(label) <= 48 and label in wish:
                        hits.append(dict(path=path, component=group["component"], label=label,
                                         first=fact["first"], last=fact["last"],
                                         kind="text" if fact["kind"] == "element" else "field",
                                         refs=[group["facts"][j] for j in fact["refs"]]))
                        if len(hits) > 64:
                            return scene
        matched = [hits[i] for i in scene_match.match(wish, hits)]
        if len(matched) != 2 or any(counts[action_map._norm(r["label"])] != 1 for r in matched):
            return scene
        if scene["label"] not in (matched[0]["label"], matched[1]["label"]):
            return scene
        other = matched[1] if matched[0]["label"] == scene["label"] else matched[0]
        if not _linked(files, scene, (other["path"], other["component"])):
            return scene
        original = ui_context.expand(files, scene)
        if not original:
            return scene
        rows = ui_context.expand(files, other)
        if not rows:
            return scene
        # Existing rows always win the final window budget. Do not show an
        # unrelated sibling just because it is close to the second caption.
        known = {(r["path"], r["first"], r["last"]) for r in (*original, *scene["related"])}
        refs = {(r["first"], r["last"]) for r in other["refs"]}
        extra = [rows[0], *(r for r in rows[1:] if (r["first"], r["last"]) in refs or r["kind"] == "list")]
        extra = [r for r in extra if (r["path"], r["first"], r["last"]) not in known]
        if not extra or extra[0] != rows[0]:
            return scene
        added, _ = action_map._pack(files, extra[:3], 360)
        return dict(scene, related=[*scene["related"], *added]) if added else scene
    except (AttributeError, TypeError, ValueError, IndexError, KeyError, OSError, RuntimeError, subprocess.SubprocessError):
        return scene
