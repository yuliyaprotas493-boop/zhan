"""Offer verified local interactions by combining an observed control, target and effect.

The chooser sees visible outcomes only. User text, paths and model output cannot
supply executable expressions. The host re-derives the selected binding on replay.
"""
from collections import Counter
import json
import re
from unicodedata import normalize

from .interaction_map import _words
from .local_author import _require
from .ts_preflight import inventory
from .ui_bindings import bound_edits

# Vocabulary describes observable results. A match only retrieves an action family.
# All source locations in the family remain eligible until disambiguated.
_EFFECTS = {
    "scrollStart": ("scroll", "回到开头", "顶部 开头 最上 起点 页首 向上 顶端 第一条 往上 返回顶部 scroll top"),
    "scrollEnd": ("scroll", "前往末尾", "底部 末尾 最下 终点 页尾 向下 底端 最后一条 往下 scroll bottom"),
    "focus": ("field", "聚焦对应输入框，保留内容", "聚焦 焦点 光标 输入框 开始输入 点击提示 focus cursor"),
    "selectAll": ("field", "选中对应输入框的全部文字", "全选 选中 选择 全部文字 整段 选取 select all"),
    "selectExcess": ("field", "只选中超出上限的尾段", "超出 超限 过长 超过 字数 多余 太长 超长 excess overflow"),
    "keyFocus": ("key", "按 {key} 聚焦输入框", "按键 键盘 按下 按一 快捷键 输入 搜索 焦点 光标 shortcut focus"),
    "autoRows": ("height", "输入框随文本行数增减", ""),
    "appearance": ("appearance", "未手选时随系统明暗切换，手选后保留偏好", ""),
    "emptyNav": ("empty", "为空时说明并提供返回入口", ""),
}
_SLOT = "__ZHAN_TRIGGER__"
_ROWS = "__ZHAN_ROWS__"
_TRIGGER = re.compile(r'(?<![a-zA-Z0-9_+./:=-])([a-zA-Z0-9/=-])(?![a-zA-Z0-9_+./:=-])')


def _terms(text):
    return _words(normalize("NFKC", text).casefold())


def families(wish):
    cues = _terms(wish)
    families = {family for family, _, words in _EFFECTS.values() if cues & _terms(words)}
    # A single key must be stated verbatim. Never guess a key, a modifier or a chord.
    letters = set(_TRIGGER.findall(wish))
    key = None
    if (len(letters)==1 and re.search(r"按|键|shortcut|key|press",wish,re.I) and
            not re.search(r"ctrl|shift|alt|control|cmd|command|meta|[⌘⌥⇧+]",wish,re.I)):
        key = next(iter(letters)).lower()
    if key and (families & {"field","key"}):
        return {"key"},key
    families.discard("key")
    return families, key


_SPECIAL = {"appearance":"--ui-appearance", "autoRows":"--ui-textarea", "emptyNav":"--ui-empty"}


def _read(files, kind=None):
    paths, raw = inventory(files,_SPECIAL.get(kind,"--ui-program"))
    appearance = kind=="appearance"
    height = kind=="autoRows"
    if appearance:
        _require(len(raw) <= 1)
    for row in raw:
        _require(type(row) is dict and set(row)=={
            "index","kind","component","first","label","context","edits"})
        i = row["index"]
        _require(type(i) is int and 0<=i<len(paths) and row["kind"] in _EFFECTS)
        name = paths[i]
        _require(type(row["first"]) is int and 1<=row["first"]<=files[name].count("\n")+1)
        for prop, length in (("component",128), ("label",160), ("context",512)):
            value = row[prop]
            _require(type(value) is str and len(value)<=length and (prop=="context" or value.strip())
                     and not re.search(r"[\x00-\x1f\x7f-\x9f\u2028\u2029\u202a-\u202e\u2066-\u2069]",value))
        edits = row["edits"]
        _require(type(edits) is list and 1<=len(edits)<=6)
        _require(_SPECIAL.get(kind) == _SPECIAL.get(row["kind"]))
        fields = {"old","new","index"} if appearance else {"old","new"}
        _require(all(type(e) is dict and set(e)==fields and
                     all(type(e[k]) is str and 1<=len(e[k])<=4096 for k in ("old","new")) for e in edits))
        if appearance:
            _require(all(type(e["index"]) is int and 0<=e["index"]<len(paths) for e in edits))
            units = {e["index"] for e in edits}
            _require(i in units and len(units)<=3)
            row = dict(row,edits=[dict(path=paths[e["index"]],old=e["old"],new=e["new"]) for e in edits])
        _require(sum(e["new"].count(_SLOT) for e in edits)==int(row["kind"]=="keyFocus"))
        if height:
            _require(len(edits)==1 and edits[0]["new"].count(_ROWS)==1 and _ROWS not in edits[0]["old"])
        yield dict(row,path=name)


def _row_limit(wish):
    """Choose only a bounded number of visible rows, never a text limit."""
    text = normalize("NFKC", wish)
    if not re.search(r"长高|变高|高度|伸缩|增高|自适应|自动(?:展开|扩[展大]|增[长减])|随.{0,8}(?:增减|扩[大展])|auto[- ]?(?:size|grow|resize)", text, re.I):
        return None
    names = {name:i for i,name in enumerate("一二三四五六七八九十", 1)}
    names.update({"两":2,"十一":11,"十二":12})
    limits = set()
    for value in re.findall(r"([0-9零〇一二两三四五六七八九十百千万]+)\s*(?:行|lines?\b|rows?\b)", text, re.I):
        size = int(value) if re.fullmatch("[1-9][0-9]?", value) else names.get(value)
        _require(size and size <= 12, "可见行数超出可核对的范围。")
        if size > 1:
            limits.add(size)
    _require(len(limits) <= 1, "可见行数有多个上限。")
    return next(iter(limits), 6)


def _minimum(edit):
    matches = re.findall(r"rows=\{Math\.max\(([1-9]|1[01]),", edit["new"])
    _require(len(matches)==1)
    return int(matches[0])


def _appearance(wish):
    """Only offer the operating-system fallback when the owner requests it."""
    return (re.search(r"系统|电脑|设备|手机|自动|自己换|跟着", wish)
            and re.search(r"明暗|浅色|亮色|深色|暗色|白天|黑夜|夜间|主题|黑白|深浅", wish)
            and re.search(r"随|跟|自动|一起变|同步|自适应", wish))


def _empty_navigation(wish):
    return (re.search(r"空白|空的|为空|空着|空荡|没有|没东西|什么都没|没内容|空列表|空页", wish)
            and re.search(r"回到|返回|回去|回至|切回|带我回|跳回|回.{1,6}页", wish))


def options(wish,files,*,layout=False,appearance=False,navigation=False):
    groups,key = families(wish)
    limit = _row_limit(wish) if layout else None
    color = appearance and _appearance(wish)
    empty = navigation and _empty_navigation(wish)
    if not (groups or limit or color or empty) or not any(p.lower().endswith((".tsx",".jsx")) for p in files):
        return {}
    rows = [r for r in _read(files) if _EFFECTS[r["kind"]][0] in groups] if groups else []
    if limit:
        rows.extend(r for r in _read(files, "autoRows") if _minimum(r["edits"][0]) < limit)
    if color:
        rows.extend(_read(files, "appearance"))
    if empty:
        rows.extend(r for r in _read(files, "emptyNav") if r["label"] in wish
                    and r["context"].strip() and r["context"] in wish and r["label"] != r["context"])
    # Do not let a similar or repeated caption masquerade as a unique target.
    def identity(r):
        return r["kind"],normalize("NFKC",r["label"]).casefold().strip()
    counts = Counter(map(identity,rows))
    terms = _terms(wish)
    choices = {}
    for row in rows:
        family, effect, _ = _EFFECTS[row["kind"]]
        label, context = row["label"],row["context"]
        if family!="appearance" and not (terms & (_terms(label)|_terms(context)) or label in wish):
            continue
        _require(counts[identity(row)]==1, "同名控件有多处，无法确认要操作哪一个。")
        action = effect.format(key=key)
        operation = (f"点击「{label}」后{action}" if family=="field"
                     else f"在「{label}」内增加{action}按钮" if family=="scroll"
                     else f"{action}「{label}」")
        _require(operation not in choices and len(choices)<10, "符合要求的控件太多，无法确定位置。")
        if family=="height":
            operation = f"让「{label}」{effect}，最多 {limit} 行"
        elif family=="appearance":
            operation = f"让「{label}」{effect}"
        elif family=="empty":
            operation = f"在「{label}」没有内容时显示说明，点一下回到「{context}」"
        _require(operation not in choices)
        choices[operation] = dict(row,key=key if family=="key" else limit if family=="height" else None)
    return choices


def compose(files,row):
    target = {k:v for k,v in row.items() if k!="key"}
    height = row["kind"]=="autoRows"
    color = row["kind"]=="appearance"
    _require(sum(r==target for r in _read(files,row["kind"]))==1, "操作与授权原件的关联发生变化。")
    if color:
        _require(row["key"] is None)
        groups = {}
        for e in target["edits"]:
            groups.setdefault(e["path"], []).append(dict(old=e["old"],new=e["new"]))
        return [change for path in sorted(groups) for change in
                bound_edits(files,dict(path=path,edits=groups[path]),4096)]
    if row["kind"]=="keyFocus":
        key = row["key"]
        _require(isinstance(key,str) and re.fullmatch(r"[a-z0-9/=-]",key) and _SLOT not in files[row["path"]])
        target["edits"] = [dict(e,new=e["new"].replace(_SLOT,json.dumps(key))) for e in row["edits"]]
    elif height:
        limit = row["key"]
        edit, = row["edits"]
        _require(type(limit) is int and _minimum(edit) < limit <= 12 and _ROWS not in files[row["path"]])
        target["edits"] = [dict(edit,new=edit["new"].replace(_ROWS,str(limit)))]
    else:
        _require(row["key"] is None)
    return bound_edits(files, target, 4096)


def criteria(row):
    family, title, _ = _EFFECTS[row["kind"]]
    behavior = title.format(key=row["key"])
    if family=="empty":
        return ("沿用现有列表的数据和导航，只有空白时才显示说明及返回按钮。",
                [f"「{row['label']}」列表为空时能看见说明，点击入口能回到「{row['context']}」。",
                 "有内容时仍能打开原条目，返回不会创建或修改任务。"])
    if family=="appearance":
        return ("把系统明暗作为未手选时的默认值，记住用户明确选择的主题。",
                ["未选主题时，打开的页面随系统明暗变化。", "手选一种主题后，切换系统明暗或重新打开仍保留选择。"])
    if family=="height":
        return ("按输入内容计算可见行数，沿用原有输入和发送方式。",
                [f"在「{row['label']}」逐行输入时高度随行数增加，最多 {row['key']} 行。",
                 "删回一行时恢复原高度，保留原文，不自动发送。"])
    if family=="scroll":
        return ("复用当前可滚动区域，保留原有列表与导航。",
                [f"在「{row['label']}」中可以点一下{behavior}。","不切换页面，原来可以打开的条目仍能打开。"])
    if family=="key":
        return ("从现有入口定位输入框，键盘输入时保留原有字符。",
                [f"在空闲页面{behavior}「{row['label']}」，不把快捷键写入内容。",
                 "直接打字进入该输入框，编辑时按同一个键仍能正常输入。"])
    return ("沿用提示与输入框的关联，只改变光标或选区，保留用户原文。",
            [f"点击「{row['label']}」提示后{behavior}。","不删文字，不发送内容，输入框禁用时不执行操作。"])
