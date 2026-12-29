"""Place the caret when a particular edit control first appears.

An opener and the editor it mounts must come from the same verified syntax
tree. No click handler or existing state update is replaced. Keep the ref
stable across renders, including composition and a mid-text correction.
"""
import re

from .button_author import _choice, _SKIP
from .guided_author import _validate
from .line_author import _apply, _ask, _chinese
from .local_author import _STR, _array, _items, _object, _require


_FOCUS = "打开后立即可以打字或选择文字"
_HERE = "只在目标输入框首次出现时处理"
_POSITIONS = {
    "接在现有文字后面": "field.value.length, field.value.length",
    "插在现有文字开头": "0, 0",
    "选中现有文字以便替换": "0, field.value.length",
    "只让输入框获得焦点": None,
}


def _anchors(row, files):
    path = row["path"]
    raw = files[path]
    tag, mode, component = row["tag"], row["mode"], row["component"]
    _require(tag in ("textarea", "input"))
    _require(re.fullmatch(r'[$A-Za-z_][$\w]* === "[\w.-]+"', mode))
    _require(re.fullmatch(r'[$A-Z][\w$]*', component))
    _require(path.endswith((".tsx",".jsx",".js")))
    # Insert in module scope so React sees the same ref on every keystroke.
    declaration = re.compile(r"^(?:export (?:default )?)?(?:function|const) "+re.escape(component)+r"(?![\w$])")
    lines = raw.split("\n")
    heads = [n for n,line in enumerate(lines,1) if declaration.match(line)]
    n, start = row["line"], row["column"]-1
    _require(len(heads)==1 and heads[0]<n<=len(lines) and start>=0)
    original = lines[n-1]
    _require(re.match("<"+tag+r"\s",original[start:]+"\n") is not None)
    values = {k:lines[k-1]+("\n" if k<len(lines) else "") for k in (n,heads[0])}
    _require(all(value and raw.count(value)==1 for value in values.values()))
    return heads[0], n, start+1+len(tag), values


def _place(row, files, where, anchors):
    path, mode = row["path"], row["mode"]
    head,number,pos,values = anchors
    source = files[path]
    method = next((name for i in range(8) if
                   (name := "focusOnOpen"+(str(i) if i else "")) not in source), None)
    _require(method and where in _POSITIONS)
    annotation = ""
    if path.endswith(".tsx"):
        annotation = ": "+("HTMLTextAreaElement" if row["tag"]=="textarea" else "HTMLInputElement")+" | null"
    body = (f"function {method}(field{annotation}) {{\n"
            "  if (!field) return;\n  field.focus();\n")
    if _POSITIONS[where]:
        body += "  field.setSelectionRange("+_POSITIONS[where]+");\n"
    body += "}"
    raw = values[number]
    revised = raw[:pos]+f" ref={{{mode} ? {method} : undefined}}"+raw[pos:]
    paths = dict(enumerate(sorted(files),1))
    i = next(j for j,name in paths.items() if name==path)
    changes = dict(edits=[dict(line="header",action="before",code=body),
                          dict(line="control",action="replace",code=revised)])
    return _apply(changes,files,paths,{"header":(i,head),"control":(i,number)},
                  {(i,n):value for n,value in values.items()})


_KEEP = "保留原文并加入新字"
_REPLACE = "明确要求全选以替换原文"
_UNSPECIFIED = "只要求直接输入，位置不限"
_OUTCOMES = {
    "甲乙": (_KEEP, "接在现有文字后面"),
    "乙甲": (_KEEP, "插在现有文字开头"),
    "乙": (_REPLACE, "选中现有文字以便替换"),
    "位置不限": (_UNSPECIFIED, "只让输入框获得焦点"),
}


def _observe(infer,wish,brief,evidence,design,criteria):
    """Translate an observable result into a range, never an unlicensed replacement."""
    rule = design["preserve"]
    _require(rule in (_KEEP,_REPLACE,_UNSPECIFIED))
    clue = design["quote"]
    _require(type(clue) is str and clue.strip() and clue in wish, "没有找到位置要求的原话。")
    sample = ("输入框原来只有一个字「甲」。打开后立刻键入一个字「乙」，没有再移动光标。"
              "按用户希望的结果，输入框现在完整的文字是什么？只回答最后的文字。"
              "如果用户只要能直接输入而没说位置，选位置不限。")
    reply = _ask(infer,sample,brief+evidence+"核对要求\n"+"\n".join(criteria),
                 _object(edits=_choice(*_OUTCOMES,_SKIP)),64)
    value = reply["edits"]
    _require(type(value) is str and value in _OUTCOMES)
    keep, where = _OUTCOMES[value]
    _require(rule==keep,"模拟输入结果与原文保留要求冲突，已停止修改。")
    return where


def plan(wish,files,infer,feedback,row,previous,*,observe=False):
    label = row["label"]
    _require(label and label in wish)
    anchors = _anchors(row,files)
    brief = f"用户原话 {wish}\n打开动作 {label}\n" + (f"退回意见 {feedback}\n" if feedback else "")
    intent = _ask(infer, "判断按下这个按钮后用户希望发生的事。只讨论开始输入、光标或选择文字的行为。"
                  "若用户要改保存、显示信息或改变文本内容，选其他需求。understanding 用一句简短中文保留原意。",
                  brief, _object(operation=_choice(_FOCUS,"其他需求",_SKIP),understanding=_STR), 144)
    _require(intent["operation"] == _FOCUS,"未确认用户希望调整编辑起点。")
    goal = _chinese(intent["understanding"],256)
    position = dict(path=row["path"],line=row["line"],tag=row["tag"],component=row["component"])
    evidence = (f"打开的编辑器 {row['component']}，模式 {row['mode']}，输入元素 {row['tag']}，"
                f"输入提示 {'、'.join(row['fieldHints'])}，绑定值 {row['binding']}。\n")
    if row["seed"]=="original":
        evidence += "此时输入框已有原文。\n"
    task = ("确定用户说的输入时机是否就是这次打开编辑器。只在出现时处理一次，保留原有文本和校验。"
            "rationale 写设计依据。acceptance 写两条短的可观察结果，不重复用户没有提出的要求。")
    fields = dict(locations=_choice(_HERE,_SKIP),rationale=_STR,acceptance=dict(_array(_STR,3),minItems=1))
    if observe:
        task += ("quote 逐字摘录原话中的输入要求。preserve 根据用户目的，判断打字后原文是否必须保留。"
                 "要在已有内容中插入文字时须保留原文。除非明确要求替换，不允许覆盖。")
        fields.update(quote=_STR,preserve=_choice(_KEEP,_REPLACE,_UNSPECIFIED,_SKIP))
    design = _ask(infer,task,brief+evidence,_object(**fields),288 if observe else 256)
    _require(design["locations"]==_HERE,"无法确认修改时机。")
    rationale = _chinese(design["rationale"],360)
    criteria = [_chinese(v,240) for v in _items(design,"acceptance",3)]
    _require(len(criteria)==len(set(criteria)))
    if observe:
        where = _observe(infer,wish,brief,evidence,design,criteria)
    else:
        reply = _ask(infer,"根据原话选光标初始位置。选中文字后打字会把选中内容覆盖，"
                     "只有明确要覆盖时才全选。打开一次后允许正常移动光标。不能确定就放弃。",
                     brief+evidence+"设计依据 "+rationale,
                     _object(edits=_choice(*_POSITIONS,_SKIP)),96)
        where = reply["edits"]
    _require(type(where) is str and where in _POSITIONS)
    edits = _place(row,files,where,anchors)
    _require(previous is None or previous["edits"]!=edits,"与退回版没有差异。")
    status = _validate(edits,files)
    _require(status=="clean","未完成编辑入口的语法核对。")
    return dict(selection=dict(subject=label,editor=position,understanding=goal),understanding=goal,
                rationale=rationale,acceptance=criteria,edits=edits,preflight=status)
