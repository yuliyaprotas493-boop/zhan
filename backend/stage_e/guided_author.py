"""Source-shaped changes. A model still writes every new expression, branch and field mapping."""
import re

from .edit_context import pack, related
from . import condition_author as condition
from . import collection_author as collection
from .intent_route import route
from .interaction_map import controls
from .line_author import _ask, _apply, _chinese, _EDIT, plan as generic
from .local_author import _STR, _array, _object, _items, _require, _string
from .source_map import _cost
from .ts_preflight import check_cached

_SINGLE = "修改绑定值附近已有的动态提示"
_JOIN = "给现有列表增加数据来源并支持打开详情"
_FREE = "自行选择行号修改"
_SKIP = "没有足够依据"
_DESIGN = ("你负责技术设计。按用户要看到的实际效果选 locations，优先复用已有逻辑。"
           "rationale 用中文说明要如何改，引用具体标识符、已有数据和边界，不重复源码。"
           "acceptance 用中文写两条可在页面核实的结果，不加入原话以外的要求。")
_INLINE = ("你只负责重写一条 JSX 行。直接输出实现全部效果的完整 JSX 元素作为 edits 的值。"
           "复用现有绑定和计算表达式，随状态自动更新。保留原有计量方法、单位、临界值和约束。"
           "用户举例只是测试输入，禁止针对示例值特判。不要写变量声明、函数、行号或 Markdown。"
           "必须能和前后行直接拼合，中文提示要说清数量和含义。")
_UNION = ("你要改动一个 TypeScript 列表和它的点击行为。用户所需的数据和打开方式见其他视图。"
          "edits 只填三段真实代码，禁止改动原有分支、使用 any、创造未声明的变量或接口。"
          "rows 是和现有数组末项结构、类型完全一致的一条新的展开项，从 ... 开始，以逗号结束。"
          "从已有对象取标识、标题，排除已不可见的记录，注意 TypeScript 字面量类型和数据来源是否可用。"
          "dependencies 只填这次新用到的外部变量名或属性（逗号隔开），不要方括号。"
          "open 是插在现有点击逻辑之前的一条完整 if 语句，判断新类型并沿用可见的详情打开方法，"
          "只在新分支中 return。注意组件和状态文件之间的变量前缀区别。")
_LINK = ("根据真实代码解释如何实现用户原话。参考页仅提供范例，目标页要保留原功能并补上缺口。"
         "找出当前入口没有显示的数据或状态，优先选择与代码配对的修改方式。"
         "rationale 只说明具体数据来源、字段和已有行为。用中文写两项可在页面验证的 acceptance。")
_BRIDGE = ("逐项对照参考代码。新行的类型取自详情目标，标题取自参考按钮显示的字段。"
           "来源用当前列表所在文件中的实际变量和属性，在来源不可访问时使用空数组。"
           "只列出仍有效的记录，包含暂存，排除已失效内容。所有新增依赖都须列出。"
           "点击逻辑只用当前按钮能访问的变量，引用当前结果的标识，按参考调用打开原对象。")


def _sites(row, anchors, visible):
    """Locate replaceable UI expressions and a split collection/consumer pipeline."""
    labels = {key:tag for tag,key in anchors.items()}
    hint, lists, handlers = [], [], []
    for (i,n),s in sorted(visible.items()):
        if i == row.file and row.binding and row.binding in s and (i,n) in labels:
            if re.search(r"<(?:p|small|span|output|div)\b.*</\w+>",s) and "onClick" not in s:
                hint.append(labels[i,n])
        if ".map(" in s and "..." in s and s.strip().startswith("...") and (i,n) in labels:
            if "map(" not in visible.get((i,n+1),""):
                for end in range(n+1,n+7):
                    if (i,end) in labels and re.match(r"\s*},\s*\[.+\]\);",visible[i,end]):
                        lists.append((labels[i,n],labels[i,end]))
                        break
        if (i == row.file and (i,n) in labels and "onClick=" in s and s.strip().endswith("=> {")
                and any(".map(" in visible.get((i,m),"") for m in range(n-10,n))):
            handlers.append(labels[i,n])
    sites = {}
    if len(hint)==1:
        sites[_SINGLE] = hint
    if len(lists)==len(handlers)==1 and any(key[0] not in {row.file, anchors[lists[0][0]][0]} for key in visible):
        sites[_JOIN] = [*lists[0],handlers[0]]
    return sites


def _at(anchors,visible,tag):
    return visible[anchors[tag]].strip()


def _write(infer, brief, design, sites, code, row, anchors, visible, *, version, paths, files):
    grounded = version>=5
    mode = design["locations"]
    context = brief + "设计建议 "+design["rationale"]+"\n"
    def change(tag,action,value):
        return dict(line=tag,action=action,code=value)
    if version>=15:
        from . import bound_author as local
        if mode==local.MODE:
            form = local.field(row,paths,files,anchors,strict=version>=17)
            _require(form and sites.get(mode)==[form.location])
            return local.compose(infer,context,form,by_effect=version>=17)
    if mode == condition.MODE:
        tag, = sites[mode]
        composer = condition.compose_measure if version>=11 else condition.compose
        composer = condition.compose_quantity if version>=13 else composer
        return composer(infer,context,tag,_at(anchors,visible,tag),row.binding)
    if mode == _SINGLE:
        tag, = sites[mode]
        facts = "".join(s for (i,n),s in sorted(visible.items())
                        if i==row.file and row.binding in s and ("const " in s or "value=" in s))
        context += "现有变量和限制（不可更改）\n"+facts+"只替换下面整行\n"+_at(anchors,visible,tag)
        rule = "if 和 else 两个分支都要核对原话，返工时保留已正确的效果。" if grounded else ""
        reply = _ask(infer,_INLINE+rule,context,_object(edits=_STR),384)
        result = _string(reply["edits"],2048).strip()
        _require(row.binding in result and result.startswith(("<","{")) and result.endswith((">","}")))
        return dict(edits=[change(tag,"replace",result)])
    if mode == _JOIN:
        add, deps, click = sites[mode]
        context += code + f"rows 插到 {add} 后，dependencies 加入 {deps} 的数组，open 插到 {click} 后。\n"
        rule = _UNION + (_BRIDGE if grounded else "")
        form = collection.blueprint(sites[mode],anchors,visible) if version>=8 else None
        if form:
            from .collection_refresh import attach
            scope = attach(paths,files,row,sites[mode],anchors,visible,form) if version>=10 else None
            reply = collection.compose(infer,brief+"设计建议 "+design["rationale"],form,scope)
        else:
            reply = _ask(infer,rule,context,_object(edits=_object(rows=_STR,dependencies=_STR,open=_STR)),512)
        edit = reply["edits"]
        _require(type(edit) is dict and set(edit)=={"rows","dependencies","open"})
        items = _string(edit["rows"],1800).strip()
        event = _string(edit["open"],1024).strip()
        names = [v.strip() for v in _string(edit["dependencies"],240).split(",")]
        _require(items.startswith("...") and ".map(" in items and re.match(r"if\s*\(",event) and "return" in event)
        _require(names and all(re.fullmatch(r"[$a-zA-Z_]\w*(?:\.\w+)*",name) for name in names))
        current = _at(anchors,visible,deps)
        updated = current.replace("]);",", "+", ".join(dict.fromkeys(names))+"]);")
        indent = re.match(r"[ \t]*",visible[anchors[click]])[0]
        return dict(edits=[*reply.get("effects",()),change(add,"after",items.rstrip(",")+","),
                           change(deps,"replace",updated),change(click,"after",indent+"  "+event)])
    _require(mode==_FREE)
    context += code
    schema = _object(edits=dict(_array(_object(
        line=dict(type="string",enum=list(sorted(anchors))),
        action=dict(type="string",enum=["replace","before","after"]),code=_STR),6),minItems=1))
    return _ask(infer,_EDIT,context,schema,672)


def _revised(edits,files):
    revised = {}
    for item in reversed(edits):
        path = item["path"]
        source = files[path]
        start = source.index(item["old"])
        end = start+len(item["old"])
        text = revised.get(path,source)
        revised[path] = text[:start]+item["new"]+text[end:]
    return revised


def _validate(edits,files):
    assessment = check_cached(_revised(edits,files))
    _require(assessment["status"]!="invalid",assessment["feedback"])
    return assessment["status"]


def plan(wish,files,infer,feedback,*,version=3,previous=None,compare=None):
    paths = dict(enumerate(sorted(files),1))
    rows = controls(paths,files)
    extra, lists, mentions = (), None, None
    if version>=30:
        from . import list_author, surface_author
        scenes = surface_author.options(wish, files)
        if version >= 32:
            mentions = surface_author.mentions(wish, scenes)
        lists = list_author.targets(files)
        if lists:
            try:
                list_author._evidence(wish, lists)
                extra = list_author.ACTIONS
            except ValueError:
                pass
        extra = (*extra, *scenes)
    elif version>=22:
        from . import list_author
        if not rows:
            lists = list_author.targets(files)
        if rows or lists:
            extra = list_author.ACTIONS
    if not rows and not extra:
        return generic(wish,files,infer,feedback)
    grounded = version>=5
    if previous is not None and version<16:
        selected, used = previous["selection"], 1
        _require(1<=selected["entry"]<=len(rows) and selected["subject"] and selected["subject"] in wish)
    elif version>=4:
        from .intent_route import by_action
        selected, used = by_action(wish,feedback,rows,paths,files,infer,independent=version>=7,
                                   surfaces=min(max(version-14,0),2),preserve_v16=version==16,compare=compare,extra=extra,
                                   coded=version>=30, mentions=mentions)
    else:
        selected, used = route(wish,feedback,rows,paths,files,infer),1
    if version>=30 and selected.get("operation") in scenes:
        return surface_author.plan(wish, files, infer, feedback, selected, previous,
                                   scenes[selected["operation"]], connected=version>=32,
                                   spans=version>=36, paired=version>=37)
    if extra and selected.get("operation") in extra:
        return list_author.plan(wish,files,infer,feedback,selected,previous,lists,compare_effect=version>=23)
    _require(selected["entry"], "需要更明确的操作目标。")
    provenance = {}
    if compare and "comparison" in selected:
        provenance["comparison"] = selected.pop("comparison")
    row = rows[selected["entry"]-1]
    # The extracted subject can be an indirect clue. Keep the user's complete
    # wording for finding examples of the object in other components.
    subject = selected["subject"] + (" "+wish if grounded else "")
    material = related(paths,files,row,subject)
    brief = f"用户原话 {wish}\n相关入口 {row.label}\n" + (f"上次未通过 {feedback}\n" if feedback else "")
    code,anchors,visible = pack(paths,files,*material,2020-_cost(brief))
    _require(anchors)
    sites = _sites(row,anchors,visible)
    field = None
    if version>=15:
        from . import bound_author as local
        field = local.field(row,paths,files,anchors,strict=version>=17)
        if field:
            sites[local.MODE] = [field.location]
    if version>=6 and _SINGLE in sites:
        tag, = sites[_SINGLE]
        if condition.parse(_at(anchors,visible,tag),row.binding):
            # One bounded edit for this predicate. The generic editor remains
            # available for changes unrelated to the two numeric outcomes.
            if version >= 9:
                del sites[_SINGLE]
            sites = {condition.MODE:[tag],**sites}
            if not field:
                code = "输入绑定 "+row.binding+"\n"+tag+"|"+_at(anchors,visible,tag)+"\n"
                anchors = {tag:anchors[tag]}
            else:
                focus = [t for t,(i,n) in anchors.items() if i==row.file and row.first<=n<=row.last]
                code = "输入绑定 "+field.value+"\n"+"".join(t+"|"+_at(anchors,visible,t)+"\n" for t in [*focus,tag])
    titles = {k:k for k in sites}
    if version>=18 and field:
        titles[local.MODE] = "按一下改写输入内容"
        if condition.MODE in sites:
            titles[condition.MODE] = "随输入显示数量提示"
    options = "".join(f"{titles[k]} 对应 {', '.join(tags)}\n" for k,tags in sites.items())
    schema = _object(locations=dict(type="string",enum=[*titles.values(),_FREE,_SKIP]),
                     rationale=_STR,acceptance=dict(_array(_STR,3),minItems=1))
    task = _LINK if grounded else _DESIGN
    if field:
        task = _DESIGN+"修改提示只改变显示。要改变文字内容的手动操作需要单独的按钮。"
    if version>=18 and field:
        task = (_DESIGN+"先区分用户要观察什么、要改变什么。只有用户主动要求改变输入内容时，才选改写。"
                "看到信息不需要点击，也不得改变用户填写的文字。不要增加用户没有要求的操作。")
    if version>=11 and (version<14 or condition.MODE in sites):
        task += "只写两条短验收条件。不要举例或复述反馈，逐项核对用户关心的数量、含义或操作，每项不超过五十字。"
    design = _ask(infer,task,brief+code+"可用修改方式\n"+options,schema,320)
    if version>=18 and field:
        codes = {label:key for key,label in titles.items()}
        _require(design["locations"] in [*codes,_FREE,_SKIP])
        design = dict(design,locations=codes.get(design["locations"],design["locations"]))
    _require(design["locations"]!=_SKIP)
    rationale = _chinese(design["rationale"],360)
    acceptance = [_chinese(v,240) for v in _items(design,"acceptance",3)]
    _require(len(set(acceptance))==len(acceptance))
    if previous is not None:
        brief += "上版改动摘录，仅用来核对原有行为，始终从原件修改。\n"+"\n".join(
            item["new"] for item in previous["edits"])[:360]+"\n"
    for n in range(1,4-used):
        answer = None
        try:
            answer = _write(infer,brief,design,sites,code,row,anchors,visible,version=version,paths=paths,files=files)
            edits = _apply(answer,files,paths,anchors,visible)
            _require(previous is None or previous["edits"]!=edits,"与退回版没有差异。")
            status = _validate(edits,files)
        except ValueError as exc:
            # Only completed responses with a precise, local construction error
            # can reach the single extra editing call. Dispatch errors propagate.
            if n==3-used or exc.__context__ is not None or answer is None:
                raise
            brief += "上次提案无法采用，重新从原始代码修改。"+str(exc)[:240]+"\n"
            continue
        return dict(**provenance,**({"selection":selected} if version>=12 else {}),
                    understanding=selected["understanding"],rationale=rationale,acceptance=acceptance,
                    edits=edits,preflight=status)
