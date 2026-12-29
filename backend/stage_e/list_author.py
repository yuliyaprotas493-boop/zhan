"""Add a local filter or count to one visible list. No persistence or additional data access."""
from html import escape
import re

from .button_author import _choice, _SKIP
from .guided_author import _validate
from .interaction_map import _words
from .line_author import _apply, _ask, _chinese
from .local_author import _STR, _object, _array, _items, _require, _string, RepeatedBehavior
from .list_structure import targets


_FILTER = "在列表上新增搜索框筛选条目"
_COUNT = "显示列表内一共有几项"
ACTIONS = (_FILTER,_COUNT)
_MATCH = {"包含这几个字":"includes","以输入内容开头":"startsWith","与输入完全相同":None}


def _evidence(wish, rows):
    """Anchor a name in the request and in visible copy, not in a component identifier."""
    def cues(row):
        return set().union(*(_words(t) for t in row["labels"]+row["hints"]))
    phrases = _words(wish)
    hits = [r for r in rows if phrases & cues(r)]
    _require(len(hits)==1,"没有从标题和页面文字中找到唯一的列表。")
    return hits[0]


def _text(value):
    value = _string(value,48).strip()
    _require(value and value.isprintable() and not any(c in value for c in "<>{}"))
    return escape(value)


def _names(source):
    for index in range(12):
        suffix = str(index) if index else ""
        names = [name+suffix for name in ("listSearch", "setListSearch", "listNeedle")]
        if all(name not in source for name in names):
            return names
    raise ValueError("缺少可用的局部名称。")


def _render(row, files, action, params):
    path = row["path"]
    raw = files[path]
    lines = raw.split("\n")
    h, n = row["hookLine"], row["line"]
    start, source, guard = row["column"]-1, row["source"], row["guard"]
    _require(1<=h<=row["returnLine"]<n<=len(lines) and start>=0)
    _require(lines[n-1][:start].strip()=="" and lines[n-1][start:].startswith("{"+source+".map("))
    grouped = row["kind"]=="grouped"
    label = _text(params["label"])
    condition = guard+" && " if guard else ""
    declarations = ""
    if action == _FILTER:
        mode = params["match"]
        _require(mode in _MATCH)
        query, setter, needle = _names(raw)
        value = query+".trim().toLowerCase()"
        if guard:
            value = guard+" ? "+value+' : ""'
        declarations = (f'const [{query}, {setter}] = {row["hook"]}("");\n'
                        +re.match(r"\s*",lines[h-1])[0]+f"const {needle} = {value};")
        widget = (f'<input type="search" aria-label="{label}" placeholder="{label}" autoComplete="off"'
                  f' value={{{query}}} onChange={{event => {setter}(event.currentTarget.value)}}'
                  ' style={{width: "100%", minWidth: 0, boxSizing: "border-box", minHeight: 44,'
                  ' padding: "6px 12px", borderRadius: 10, font: "inherit"}} />')
        field = "item."+row["field"]
        test = field+".toLowerCase()"+("."+_MATCH[mode]+"("+needle+")" if _MATCH[mode] else " === "+needle)
        predicate = f'item => typeof {field} === "string" && {test}'
        if grouped:
            suffix = " as const" if path.endswith(".tsx") else ""
            subset = f"{source}.map(([key, values]) => [key, values.filter({predicate})]{suffix})"
        else:
            subset = f"{source}.filter({predicate})"
        container = f"({needle} ? {subset} : {source})"
    else:
        _require(action==_COUNT)
        total = (source+".reduce((sum, pair) => sum + pair[1].length, 0)" if grouped else source+".length")
        widget = f'<output aria-label="{label}">{label} {{{total}}}</output>'
        container = source
    insert = "{"+condition+widget+"}" if condition else widget
    original = lines[n-1].removesuffix("\r")
    body = original[:start]+insert+"\n"+original[:start+1]+container+original[start+1+len(source):]
    paths = dict(enumerate(sorted(files),1))
    i = next(k for k,name in paths.items() if name==path)
    anchors = {"rows":(i,n)}
    edits = [dict(line="rows",action="replace",code=body)]
    if declarations:
        edits.insert(0,dict(line="init",action="before",code=declarations))
        anchors["init"] = (i,h)
    visible = {(i,k):lines[k-1]+("\n" if k<len(lines) else "") for _,k in anchors.values()}
    return _apply(dict(edits=edits),files,paths,anchors,visible)


def _changed(previous,identity,effect):
    # This widget can only change how an existing, displayed field is counted
    # or compared. A different label cannot fix a rejected operation.
    if previous is not None:
        prior = previous["selection"]
        if prior.get("collection")==identity and prior.get("effect")==effect:
            raise RepeatedBehavior("列表位置和操作仍与退回版一致。")


def plan(wish,files,infer,feedback,selected,previous,rows=None,*,compare_effect=False):
    row = _evidence(wish,targets(files) if rows is None else rows)
    action = selected["operation"]
    _require(action in ACTIONS)
    label = "、".join((row["hints"]+row["labels"])[:8])[:240]
    brief = (f"用户原话 {wish}\n希望做的事 {action}\n页面可见文字 {label}\n"
             + (f"退回意见 {feedback}\n" if feedback else ""))
    scope = "仅根据条目本身显示的文字筛选，清空恢复" if action==_FILTER else "只显示这份列表的条目总数"
    design = _ask(infer,"只核对用户需要的行为与当前列表是否一致。列表只提供可见文字，无权访问隐藏详情。"
                  "不能更改记录、保存搜索或发出网络请求。若需要这些功能或改动其他页面，选择依据不足。"
                  "rationale 用原话和页面文字说明匹配依据。acceptance 短句写正向效果和要保持的行为。",
                  brief+"唯一支持的范围 "+scope,
                  _object(locations=_choice(scope,_SKIP),rationale=_STR,acceptance=dict(_array(_STR,3),minItems=1)),288)
    _require(design["locations"]==scope,"原话与可改动的列表范围不一致。")
    goal = _chinese(selected["understanding"],256)
    why = _chinese(design["rationale"],360)
    tests = [_chinese(t,240) for t in _items(design,"acceptance",3)]
    _require(tests and len(set(tests))==len(tests))
    fields = dict(label=_STR)
    if action==_FILTER:
        fields["match"]=_choice(*_MATCH,_SKIP)
    reply = _ask(infer,"label 是列表上方单个控件要显示的简短中文标签，不写代码或数字。"
                 "搜索时除非原话明确要匹配开头或整条，否则允许文字出现在标题中间。"
                 "清空后必须如初。",brief+"应看到的结果\n"+"\n".join(tests),
                 _object(edits=_object(**fields)),128)
    params = reply["edits"]
    _require(type(params) is dict and params.keys()==fields.keys())
    identity = {k:row[k] for k in ("path","line","component","field")}
    selection = dict(subject=selected["subject"],collection=identity,understanding=goal)
    if compare_effect:
        effect = dict(action=action,match=params.get("match"))
        _changed(previous,identity,effect)
        selection["effect"] = effect
    changes = _render(row,files,action,params)
    _require(previous is None or previous["edits"]!=changes,"与退回版没有差异。")
    status = _validate(changes,files)
    _require(status=="clean","无法核对列表的修改。")
    return dict(selection=selection,
                understanding=goal,rationale=why,acceptance=tests,edits=changes,preflight=status)
