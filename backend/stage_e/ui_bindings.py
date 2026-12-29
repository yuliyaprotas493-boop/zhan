"""Typed JSX affordances. Compiler bindings supply all code, the model picks an outcome."""
from collections import Counter
import re
import subprocess
from unicodedata import normalize

from . import scene_match, ts_preflight
from .local_author import _edits, _require


_KEYS = {"ctrl": "Ctrl", "control": "Ctrl", "alt": "Alt", "option": "Alt", "shift": "Shift",
         "cmd": "Meta", "command": "Meta", "meta": "Meta", "⌘": "Meta"}
_MOD = r"(?<![a-z])(" + "|".join(_KEYS) + r")(?![a-z])"
_CHORD = re.compile(_MOD+r"\s*(?:\+|加|和|配合|与|-)?\s*(?:回车|换行键|(?:enter|return)(?![a-z0-9_]))")
_SURFACES = {
    "summary": r"看[到见]|看清|一眼|直接看|列出|展示|显示|旁边|省得点|一目了然|inline|show|display|alongside",
    "disclosure": r"折叠|展开|收起|收拢|合上|缩起|收放|折起|collapse|expand|fold|disclosure",
}


def _modes(wish):
    text = normalize("NFKC", wish).casefold()
    modes = {k: "" for k,pattern in _SURFACES.items() if re.search(pattern, text)}
    chord = _CHORD.search(text)
    if chord and len(re.findall(_MOD, text)) == 1:
        modes["shortcut"] = _KEYS[chord[1]] + "+Enter"
    return modes


def _direct_modes(wish):
    text = normalize("NFKC",wish).casefold()
    modes = {}
    if re.search(r"复制|拷贝|剪贴板|剪切板|\b(?:copy|clipboard)\b",text):
        modes["copy"] = ""
    if (re.search(r"方向键|左右键|左右箭头|箭头键|arrow(?:left|right| keys?)|←|→",text) and
            re.search(r"选择|选中|移动|挑|来回|切换|回车|选项|enter|select|move",text)):
        modes["roving"] = ""
    return modes


def _inventory(files, direct=False):
    paths, rows = ts_preflight.inventory(files, "--direct-bindings" if direct else "--ui-bindings")
    result = []
    for item in rows:
        _require(type(item) is dict)
        keys = {"index", "label", "first", "component", "kind", "edits"}
        kind = item["kind"]
        _require(kind in (("copy","roving") if direct else (*_SURFACES, "shortcut")) and
                 set(item) == (keys | {"key"} if kind == "shortcut" else keys))
        if kind == "shortcut":
            _require(item["key"] in {key+"+Enter" for key in _KEYS.values()})
        i, first, label = item["index"], item["first"], item["label"]
        _require(type(i) is int and 0 <= i < len(paths))
        _require(type(first) is int and 1 <= first <= files[paths[i]].count("\n")+1)
        _require(type(label) is str and label.isprintable() and 1 <= len(label.strip()) <= 80)
        _require(re.fullmatch(r"[A-Z][\w$]*", item["component"]))
        _require(type(item["edits"]) is list and 1 <= len(item["edits"]) <= 4)
        result.append(dict(item, path=paths[i]))
    return result


def _outcome(row):
    label = "「"+row["label"]+"」"
    if row["kind"] == "copy":
        return ("加一个按钮，只复制当前"+label+"原文到剪贴板",
                "只在用户点击时复制页面里已有的这一段文字，不拼接标签、建议或其他内容。",
                ["粘贴出的内容与页面里当前这段原文逐字一致。","切换其他记录后复制的是新内容，未自动发送。"])
    if row["kind"] == "roving":
        return ("在"+label+"里用左右方向键选择，按回车进入所选项",
                "方向键只移动按钮焦点。回车沿用原有按钮操作，不会在浏览选项时执行。",
                ["连续按左右键能来回选中不同按钮，页面保持不变。","回车只触发所选的按钮，原来的鼠标操作仍可用。"])
    if row["kind"] == "disclosure":
        return ("让"+label+"这一组能收起和展开，初始展开",
                "复用分组内的标题和项目，只让这个分组可收起。",
                ["收起后只有该组内容隐藏，其他组可以继续操作。", "再次展开，内容次序与原来一致。"])
    if row["kind"] == "shortcut":
        chord = row["key"]
        return ("在输入框按"+chord+"等同点"+label,
                "复用同一表单里这个按钮的实际点击，保留原先的可用条件。",
                [chord+"只触发一次，效果与点击相同。", "普通回车、输入法组词和原来的按钮仍可用。"])
    return ("在"+label+"各条标题旁直接显示展开时已有的摘要",
            "复用原有展开内容和过滤条件，不额外读取记录。",
            ["无需打开详情，各条记录就能看到自己的摘要。", "原来的展开和打开方式仍可用，其他分组不变。"])


def _targets(wish, rows):
    exact = scene_match.match(wish, rows)
    if exact:
        return exact
    # A user may omit a word in the middle of a long navigation title.
    # Require both ends in order and never break a tie by source order.
    text = scene_match._norm(wish)
    candidates = set()
    for i,row in enumerate(rows):
        label = scene_match._norm(row["label"])
        if row["kind"] != "roving" or not re.fullmatch(r"[\u3400-\u9fff]{5,14}",label):
            continue
        for at in range(2,len(label)-2):
            for gap in range(1,min(4,len(label)-at-2)+1):
                alias = label[:at]+label[at+gap:]
                if len(alias)*2 >= len(label) and alias in text and scene_match.match(wish,[dict(label=alias)]):
                    candidates.add(i)
    _require(len(candidates)<=1,"简称可指向多组按钮，无法确认要改哪一组。")
    return sorted(candidates)


def options(wish, files, *, direct=False):
    modes = _modes(wish)
    extra = _direct_modes(wish) if direct else {}
    modes.update(extra)
    if not modes or not any(name.lower().endswith((".tsx",".jsx",".js")) for name in files):
        return {}
    try:
        catalogs = ([False] if len(modes)>len(extra) else []) + ([True] if extra else [])
        rows = [r for flag in catalogs for r in _inventory(files, flag)
                if r["kind"] in modes and r.get("key","") == modes[r["kind"]]]
    except (ValueError, KeyError, TypeError, AttributeError, OSError, RuntimeError, subprocess.SubprocessError):
        return {}
    # Account for every same-named target before ranking or reducing the context.
    def identity(r):
        return r["kind"], scene_match._norm(r["label"])
    counts = Counter(map(identity, rows))
    result = {}
    for index in _targets(wish, rows):
        row = rows[index]
        _require(counts[identity(row)] == 1, "同名操作不止一处，不能确认要改哪一处。")
        result[_outcome(row)[0]] = row
    return result


def criteria(row):
    return _outcome(row)[1:]


def compose(files, row):
    # Never accept a path, patch or handler supplied in a model response.
    direct = row["kind"] in ("copy","roving")
    _require(sum(candidate == row for candidate in _inventory(files,direct)) == 1, "无法重新核对这处界面绑定。")
    return bound_edits(files,row)


def bound_edits(files, row, limit=3000):
    """The caller has just re-derived this row from the exact authorized inputs."""
    source = files[row["path"]]
    seen, edits = set(), []
    for change in row["edits"]:
        _require(set(change)=={"old","new"} and all(type(s) is str and 1<=len(s)<=limit for s in change.values()))
        start = source.find(change["old"])
        _require(start >= 0 and start == source.rfind(change["old"]))
        line = source.count("\n", 0, start)+1
        seen.update((1,n) for n in range(line,line+change["old"].count("\n")+1))
        edits.append(dict(change,file=1))
    return _edits({"edits":edits}, {1:row["path"]}, seen, files)
