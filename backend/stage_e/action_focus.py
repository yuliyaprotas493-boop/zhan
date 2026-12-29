"""Bind an existing keyboard dismissal to its actual opener, per mounted instance.

Only use explicit hook-state / setter / conditional-render edges from action_map.
A missing or ambiguous edge is not permission to install a global listener.
"""
import re

from .line_author import _apply
from .local_author import _require

_ID = r"[A-Za-z_$][\w$]*"
_VALUE = r"""["']([\w.-]+)["']"""


def _one(items):
    rows = list(items)
    _require(len(rows) == 1, "无法唯一确定打开和关闭操作。")
    return rows[0]


def _source(files, row):
    lines = files[row["path"]].split("\n")
    return {i: lines[i-1].removesuffix("\r") for i in range(row["first"], row["last"]+1)}


def _binding(files, rows):
    action = _one(r for r in rows if r["kind"] == "action")
    key = _one(r for r in rows if r["kind"] == "key")
    target = action["path"]
    hook = key["path"]
    trigger = _source(files, action)
    body = "\n".join(trigger.values())
    _require(target.endswith((".jsx", ".tsx", ".js")) and re.match(r"\s*<button[\s>]", body)
             and not re.search(r"\bref\s*=|\{\s*\.\.\.", body))
    line, click = _one((i, s) for i, s in trigger.items()
                       if re.fullmatch(r"\s*onClick=\{\(\) => \{ [^{}]{1,360} \}\}\s*", s))
    keys = _source(files, key)
    hotkey = _one(m[1] for v in keys.values()
                  if (m := re.fullmatch(r"\s*if \("+_ID+r"\.key !== "+_VALUE+r"\) return;?\s*", v)))
    states = []
    for row in rows:
        if row["kind"] != "state" or row["path"] != hook or row["component"] != key["component"]:
            continue
        setter, state = row["evidence"].split(" → ")
        if not all(re.fullmatch(_ID, name) for name in (setter, state)):
            continue
        ref = r"((?:"+_ID+r"\.)?)"+re.escape(setter)
        call = re.search(r"(?<![\w$.])"+ref+r"\("+_VALUE+r"\);", click)
        if not call:
            continue
        prefix, opened = call.groups()
        closed_at = [(i, m[1]) for i, s in keys.items()
                     if (m := re.fullmatch(r"\s*"+re.escape(setter)+r"\("+_VALUE+r"\);\s*",s))]
        if len(closed_at) != 1 or opened == closed_at[0][1]:
            continue
        if not any(r["kind"] == "region" and r["path"] == target
                   and r["evidence"] == f'{prefix}{state} === "{opened}"' for r in rows):
            continue
        states.append((row, state, prefix, opened, *closed_at[0]))
    row, state, prefix, opened, dismiss, closed = _one(states)
    origin = files[hook]
    imports = _one(re.findall(r"""(?m)^import\s*\{([^{}]*)\}\s*from\s*["']react["']""", origin))
    _require({"useRef", "useEffect"}.issubset({word.strip() for word in imports.split(",")}))
    _require(row["first"] == row["last"] and row["first"] < key["first"] < dismiss)
    result = None
    if prefix:
        _require(any(r["kind"]=="hook" for r in rows) and key["component"].startswith("use"))
        result = _one(i for i, s in enumerate(origin.split("\n"),1)
                      if i > key["last"] and re.fullmatch(r"\s*return \{\s*", s))
    else:
        _require(target == hook and action["component"] == row["component"])
    return dict(target=target, hook=hook, line=line, click=click, state=state, prefix=prefix, opened=opened,
                closed=closed, hotkey=hotkey, anchor=row["first"], dismiss=dismiss, result=result)


def binding(files, rows):
    try:
        return _binding(files, rows)
    except (ValueError, KeyError, TypeError, IndexError):
        return None


def compose(files, b):
    hook, target = b["hook"], b["target"]
    state, opened, closed = b["state"], b["opened"], b["closed"]
    name = next((n for k in range(8) if (n := "openerFocus"+(str(k) if k else "")) not in files[hook]
                 and n not in files[target]), None)
    _require(name)
    cast = " as HTMLButtonElement | null" if hook.endswith((".ts", ".tsx")) else ""
    ref = b["prefix"]+name+".current"
    click = b["click"].replace("() => { ", "() => { "+ref+".opened = true; ", 1)
    indent = click[:len(click) - len(click.lstrip())]
    trigger = indent+"ref={button => { "+ref+".button = button; }}\n"+click
    paths = dict(enumerate(sorted(files),1))
    anchors, visible, changes = {}, {}, []
    def change(path, number, action, code):
        i = next(i for i, p in paths.items() if p == path)
        lines = files[path].split("\n")
        tag = f"{i}:{number}"
        anchors[tag] = (i, number)
        visible[i,number] = lines[number-1]+("\n" if number<len(lines) else "")
        changes.append(dict(line=tag, action=action, code=code))
    change(target, b["line"], "replace", trigger)
    hook_indent = re.match(r"\s*", files[hook].split("\n")[b["anchor"]-1])[0]
    code = [
        "const "+name+" = useRef({ button: null"+cast+", opened: false, restore: false });",
        "useEffect(() => {",
        f'  if ({state} === "{opened}") return;',
        f'  const origin = {name}.current;',
        f'  if ({state} === "{closed}" && origin.restore) origin.button?.focus({{ preventScroll: true }});',
        "  origin.opened = false;",
        "  origin.restore = false;",
        f"}}, [{state}]);",
    ]
    change(hook, b["anchor"], "after", "\n".join(hook_indent+s for s in code))
    change(hook, b["dismiss"], "before",
           f'{name}.current.restore = {state} === "{opened}" && {name}.current.opened;')
    if b["result"]:
        change(hook, b["result"], "after", hook_indent+"  "+name+",")
    return _apply(dict(edits=changes), files, paths, anchors, visible)
