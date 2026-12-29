"""Rank navigational hints from supplied JSX. Never grant edits from a score.

Use compiler facts for actions, callbacks, state and component edges. Supplement
them with narrow visible-text patterns inside known function owners. Related
spans are evidence to inspect, not proof that the path runs at runtime.
"""
from collections import Counter, defaultdict
import re
import subprocess

from . import action_map as actions, interaction_map as fields


_NAME = r"[a-zA-Z_$][\w$]*"
_OWNER = re.compile(r"^\s*(?:export\s+)?(?:default\s+)?(?:async\s+)?(?:function|const)\s+(" + _NAME + r")\b")
_TITLE = re.compile(r"<(h[1-6]|summary|legend|label|p|span|strong|small)\b[^<>]{0,220}>"
                    r"([^<>]{1,120})</\1>")
_LITERAL = re.compile(r"""(["'])([^"'\n\\]{1,120})\1""")
_HIDDEN = re.compile(r"""\s(?:hidden\b|aria-hidden\s*=\s*(?:"true"|\{true\})|inert\b)""")
_SPLIT = re.compile(r"\r\n?|[\n\u2028\u2029]")
_MAP = re.compile(r"\b([\w$]+)\.map\s*\(")
# Broad UI affordances only. A cue cannot introduce a candidate on its own.
_EDIT = re.compile(r"输入|填写|写|打字|编辑|文本框|清空|type\b|typing|edit\b|clear\b", re.I)
_LIST = re.compile(r"列表|筛选|排序|每条|每行|list\b|filter\b|sort\b", re.I)


def _tokens(text):
    text = text.casefold()
    return set(re.findall(r"(?=([\u3400-\u9fff]{2}))", text)) | set(re.findall(r"[a-z0-9]{3,}", text))


def _spans(lines, owner):
    names = {c["name"] for c in owner}
    starts = [(n, m[1]) for n, line in enumerate(lines, 1)
              if len(line) <= 1000 and (m := _OWNER.match(line)) and m[1] in names]
    counts = Counter(name for _, name in starts)
    return {name: (first, starts[i+1][0]-1 if i+1 < len(starts) else len(lines))
            for i, (first, name) in enumerate(starts) if counts[name] == 1}


def _visible(lines):
    """Exclude commented examples, strings and hidden subtrees from lexical hints."""
    block = template = False
    hidden = None
    for n, line in enumerate(lines, 1):
        if len(line) > 1000:
            continue
        if template or line.count("`") % 2:
            template ^= bool(line.count("`") % 2)
            continue
        if block or "/*" in line:
            block = "*/" not in line
            continue
        if line.lstrip().startswith("//"):
            continue
        if hidden:
            if "</" + hidden + ">" in line:
                hidden = None
            continue
        if _HIDDEN.search(line):
            match = re.search(r"<([\w$]+)\b[^<>]*\s(?:hidden|inert|aria-hidden)", line)
            if match and "/>" not in line and "</"+match[1]+">" not in line:
                hidden = match[1]
            continue
        # A quoted example of JSX in a literal is not a JSX render site.
        if ("//" in line and "<" in line.split("//",1)[1]
                or any("<" in m[2] for m in _LITERAL.finditer(line))
                or re.search(r"`[^`]*<[A-Za-z]",line)):
            continue
        yield n


def _supplement(scope, c, lines, span, visible, controls):
    lo, hi = span

    def hint(kind, first, last, label, ref=""):
        return dict(scope=scope, kind=kind, first=first, last=last, label=label, ref=ref)

    for field in controls:
        if lo <= field.first <= field.last <= hi and field.first in visible and field.last-field.first < 14:
            name = field.label.partition(" ")[2]
            if name and name != field.binding:
                yield hint("field", field.first, field.last, name, field.binding)

    # Only resolve a local label dictionary if it is actually read as a heading.
    captions = {}
    for n in range(lo, hi+1):
        if n not in visible:
            continue
        for m in _TITLE.finditer(lines[n-1]):
            text = m[2].strip()
            if "{" not in text and "}" not in text:
                yield hint("text", n, n, text)
            elif m[1] != "p" and re.fullmatch(r"\{" + _NAME + r"\}", text):
                captions[text[1:-1]] = n
    for name, at in list(captions.items())[:12]:
        pat = re.compile(r"\s*const\s+"+re.escape(name)+r"\s*=\s*\{")
        for n in range(lo, at):
            if n not in visible or not pat.match(lines[n-1]):
                continue
            block = "\n".join(lines[n-1:min(n+5, at-1)])
            m = re.match(r"[^{}]*\{([^{}]+)\}\["+_NAME+r"\]", block)
            if m:
                for item in _LITERAL.finditer(m[1]):
                    if m[1][:item.start()].rstrip().endswith(":"):
                        yield hint("text", n, n + m[0].count("\n"), item[2], name)

    # Verify that a local factory forwards its first two arguments to the
    # visible button caption and click handler, then look for rendered calls.
    for handler in c["handlers"][:48]:
        body = " ".join(lines[handler["first"]-1:handler["last"]])
        if len(body) > 2000:
            continue
        sig = re.match(r"\s*const\s+"+re.escape(handler["local"])+r"\s*=\s*\(("+_NAME+r")[^,]*,\s*("+_NAME+r")",body)
        if not sig or _HIDDEN.search(body) or not re.search(
                r"<button\b[^<>]*onClick=\{"+re.escape(sig[2])+r"\}[^<>]*>\{"+re.escape(sig[1])+r"\}</button>", body):
            continue
        pattern = re.compile(r"(?:\{|&&|[?:])\s*"+re.escape(handler["local"])+r"""\(\s*["']([^"'\\]{1,100})["'],\s*\(\)\s*=>\s*("""
                             +_NAME+r")\(")
        for n in range(lo, hi+1):
            if n in visible:
                for m in pattern.finditer(lines[n-1]):
                    yield hint("entry", n, n, m[1], m[2])


def _evidence(label, overlap, wish):
    # Join adjacent matched bigrams so a human can check the source phrase.
    parts = []
    for token in re.findall(r"[\u3400-\u9fff]+|[a-z0-9]+", label.casefold()):
        if token in overlap:
            parts.append(token)
        else:
            start = None
            for i in range(len(token)):
                if token[i:i+2] in overlap:
                    if start is None:
                        start = i
                elif start is not None:
                    phrase = token[start:i+1]
                    if phrase in wish:
                        parts.append(phrase)
                    else:
                        parts.extend(token[j:j+2] for j in range(start,i))
                    start = None
    return " · ".join(dict.fromkeys(parts))


def _rank(candidates, wish, maps):
    words, norm = _tokens(wish), actions._norm(wish)
    counts = Counter()
    for candidate in candidates:
        counts.update(_tokens(candidate["label"]))
    ranked = []
    for item in candidates:
        label, kind, scope = item["label"], item["kind"], item["scope"]
        overlap = words & _tokens(label)
        if not overlap:
            continue
        full = actions._norm(label) in norm
        if not full and len(overlap) == 1 and (counts[next(iter(overlap))] > 6 or len(label) > 32):
            continue
        value = sum(1+2/counts[w] for w in sorted(overlap))
        if full:
            value += 7+min(len(label), 10)
        if kind == "field" and _EDIT.search(wish) and not _LIST.search(wish):
            value += 4
        if _LIST.search(wish) and maps[scope]:
            value += 5
        ranked.append((value, item, _evidence(label, overlap, wish)))
    return sorted(ranked, key=lambda row: (-row[0], row[1]["scope"], row[1]["first"], row[1]["label"]))


def _locate(files, wish, limit):
    units = actions._parse(files)
    owners = {(p, c["name"]):c for p, unit in units.items() for c in unit["owners"]}
    paths = dict(enumerate(units, 1))
    controls = defaultdict(list)
    for f in fields.controls(paths, files):
        path = paths[f.file]
        if not re.search(r"\r(?!\n)|[\u2028\u2029]", files[path][:65536]):
            controls[path].append(f)
    lines = {p:_SPLIT.split(files[p]) for p in units}
    spans, maps, candidates = {}, defaultdict(list), []
    for path, unit in units.items():
        source = lines[path]
        visible = set(_visible(source))
        controls[path] = [f for f in controls[path] if f.first in visible and f.last in visible]
        bounds = _spans(source, unit["owners"])
        for c in unit["owners"]:
            scope = path,c["name"]
            for a in c["actions"]:
                for label in a["labels"]:
                    candidates.append(dict(scope=scope, kind="action", first=a["first"], last=a["last"],
                                           label=label, ref=""))
            if c["name"] in bounds:
                lo, hi = spans[scope] = bounds[c["name"]]
                candidates.extend(_supplement(scope,c,source,(lo,hi),visible,controls[path]))
                maps[scope] = [n for n in range(lo,hi+1) if n in visible and _MAP.search(source[n-1])
                               and re.search(r"=>[^<]*<(?!option\b)[a-zA-Z]",source[n-1])]
    if len(candidates) > 4096:
        return []
    ranked = _rank(candidates, wish, maps)
    if not ranked:
        return []
    edges = actions._edges(units, owners)
    results, seen = [], set()
    for score, item, evidence in ranked:
        scope, kind, label = item["scope"],item["kind"],item["label"]
        if score < ranked[0][0] * .27 or len(results) >= limit:
            break
        # Do not turn repeated labels into an apparently unique match.
        if (scope,kind) in seen and (scope,kind,label) not in seen:
            continue
        seen.update(((scope,kind),(scope,kind,label)))
        related = _related(item, wish, units, owners, edges, spans, maps, lines, controls)
        results.append(dict(**actions._row(scope,kind,item,evidence), label=label, related=related))
    return results


def locate(files: dict[str,str], wish: str, *, limit=5) -> list[dict]:
    """Return up to five scene hints and bounded related ranges, all 1-based."""
    if (type(files) is not dict or not 1 <= len(files) <= 99 or type(wish) is not str
            or any(type(s) is not str or len(s) > 4 * 1024 * 1024 for s in files.values())
            or not 1 <= len(wish) <= 4096 or type(limit) is not int or not 1 <= limit <= 5):
        return []
    try:
        return _locate(files.copy(),wish,limit)
    except (OSError, ValueError, KeyError, TypeError, IndexError, AttributeError, RuntimeError, subprocess.SubprocessError):
        return []


def _related(item, wish, units, owners, edges, spans, maps, lines, controls):
    scope = item["scope"]
    related = []
    seen = {(scope[0],item["first"],item["last"])}

    def add(dst, kind, at, evidence):
        key = dst[0], at["first"], at["last"]
        if key not in seen and len(related) < 6 and 1 <= key[1] <= key[2] <= min(len(lines[dst[0]]),key[1]+29):
            seen.add(key)
            related.append(actions._row(dst,kind,at,evidence))

    def region(dst, kind, n, end, evidence):
        add(dst,kind,dict(first=n,last=min(end,len(lines[dst[0]]))),evidence)

    def nearby(dst):
        if dst not in spans:
            return
        lo, hi = spans[dst]
        for a in owners[dst]["actions"]:
            if any(s in wish for s in a["labels"]):
                add(dst,"action",a," · ".join(a["labels"]))
        fields_here = [f for f in controls[dst[0]] if lo <= f.first <= f.last <= hi]
        anchor = item["first"] if dst == scope else lo
        for f in sorted(fields_here,key=lambda f: (not f.label.startswith("textarea "),abs(f.first-anchor)))[:1]:
            region(dst,"field",f.first,f.last,f.label)
            for s in owners[dst]["states"]:
                if f.binding == s["state"]:
                    add(dst,"state",s,s["state"])
        for n in range(lo,hi+1):
            line = lines[dst[0]][n-1]
            if re.search(r"<button\b[^<>]*type=['\"]submit|<form\b[^<>]*onSubmit",line):
                region(dst,"form",n,min(n+1,hi),"submit")
                if "disabled" in line:
                    names = set(re.findall(_NAME,line.split("disabled",1)[1].split("}",1)[0]))
                    for k in range(n-1,lo-1,-1):
                        m = _OWNER.match(lines[dst[0]][k-1])
                        if m and m[1] in names:
                            end = next((j for j in range(k,min(k+10,n)) if ";" in lines[dst[0]][j-1]),k)
                            region(dst,"guard",k,end,m[1])
                            break
            if len(related) == 6:
                break

    if _LIST.search(wish):
        for n in sorted(maps[scope], key=lambda n: abs(n-item["first"]))[:2]:
            region(scope,"list",n,min(n+9,spans[scope][1]),_MAP.search(lines[scope[0]][n-1])[1])

    if item["kind"] == "action":
        # Reuse precise action → state → keyboard and region resolution only
        # when this is the unique best match in the compiler inventory.
        route = list(actions._candidates(units,actions._norm(item["label"])))
        starts = [r for r in route if r["kind"] == "action"]
        if len(starts) == 1 and (starts[0]["path"],starts[0]["first"]) == (scope[0],item["first"]):
            for r in route[1:]:
                add((r["path"],r["component"]),r["kind"],r,r["evidence"])

    ref = item["ref"]
    if ref:
        for dst, name, _, trail in actions._trace(edges,scope,ref):
            for s in owners.get(dst,{}).get("states",[]):
                if name not in (s["setter"],s["state"]):
                    continue
                for r in trail:
                    add((r["path"],r["component"]),r["kind"],r,r["evidence"])
                add(dst,"state",s,s["state"])
                for b in owners[dst]["bindings"]:
                    if b["target"] == s["state"]:
                        add(dst,"prop",b,b["child"]+"."+b["prop"])
                        nearby((dst[0],b["child"]))
    if item["kind"] in {"field","text"}:
        nearby(scope)
    return related
