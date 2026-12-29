"""Infer a finite editor for a discriminated union from sibling views.

A path, method, discriminator or status must already occur in visible source.
Ambiguous or unsupported structure leaves the regular editor available.
"""
from itertools import combinations
import re

from .line_author import _ask
from .local_author import _object, _require, _string

_NAME = r"[a-zA-Z_$][\w$]*"
_WORD = r"[a-zA-Z0-9_.-]{1,50}"
_ROW = re.compile(rf"\.\.\.({_NAME})\.map\(\(?({_NAME})\)?\s*=>\s*\(\{{([^{{}}]+)\}}\)\),?")
_CALL = re.compile(rf'({_NAME})\.({_NAME})\(\{{\s*({_NAME}):\s*"({_WORD})",\s*({_NAME}):\s*({_NAME})\.({_NAME})'
                   rf'\s*\}}\);\s*\1\.({_NAME})\("({_WORD})"\);')
_TASK = ("实现设计中要补上的数据行，保留既有各类结果。对照参考页面中用户能看到的内容和分类，"
         "edits 只选择原代码支持的字段和表达式。label 为用户能记得的正文对应字段，"
         "include 选择应匹配的全部有效状态组合，排除不可继续的历史项，注意暂时停用与永久停用的区别。"
         "section 选择原功能所属页面，open 选择可沿用的详情操作。没有依据就选择放弃。")
_DECLINE = "放弃"


def _columns(text):
    match = _ROW.fullmatch(text.strip())
    if not match:
        return
    fields = {}
    for part in match[3].split(","):
        key, sep, value = part.strip().partition(":")
        if not (sep and re.fullmatch(_NAME,key) and key not in fields):
            return
        literal = re.fullmatch(rf'"({_WORD})" as const',value.strip())
        field = re.fullmatch(re.escape(match[2])+rf"\.({_NAME})",value.strip())
        if not (literal or field):
            return
        fields[key] = ("str",literal[1]) if literal else ("field",field[1])
    return fields


def blueprint(tags, anchors, visible):
    add, _, click = tags
    source, n = anchors[add]
    page, line = anchors[click]
    others = {i for i,_ in visible}-{source,page}
    if len(others)!=1:
        return
    siblings = [_columns(visible.get((source,j),"")) for j in range(n-10,n+1)]
    columns = siblings[-1]
    if not columns or len(columns)!=4:
        return
    ref = "\n".join(s.strip() for (i,_),s in sorted(visible.items()) if i in others)
    targets = _CALL.findall(ref)
    if len(targets)!=1:
        return
    model, method, discriminator, kind, key, alias, identity, navigate, mode = targets[0]
    if (columns.get(discriminator,("",))[0]!="str" or columns.get(key,("",))[0]!="field"
            or len({key,discriminator})<2):
        return
    labels = [k for k,v in columns.items() if k!=key and v[0]=="field"]
    groups = [k for k,v in columns.items() if k!=discriminator and v[0]=="str"]
    if len(groups)!=1 or len(labels)!=1:
        return
    group, label = groups[0], labels[0]
    siblings = [s for s in siblings if s and {k:v[0] for k,v in s.items()}=={k:v[0] for k,v in columns.items()}]
    if any(s[discriminator][1]==kind for s in siblings):
        return
    prefix = re.escape(model)
    inputs = re.findall(rf"const \{{([^{{}}]+)\}}\s*=\s*{prefix}\.({_NAME});",ref)
    guards = re.findall(rf"if\s*\(!{prefix}\.({_NAME})\)\s*return null;",ref)
    before = "".join(visible.get((page,j),"") for j in range(line-10,line))
    names = re.findall(rf"{prefix}\.{_NAME}\.map\(\(?({_NAME})\)?\s*=>",before)
    if len(inputs)!=1 or len(guards)!=1 or len(names)!=1:
        return
    guard, item = guards[0], names[0]
    props, owner = inputs[0]
    declaration = re.compile(rf"\bconst {re.escape(owner)}\s*=.*\b{re.escape(guard)}\b")
    if not any(declaration.search(s) for (i,_),s in visible.items() if i==source):
        return
    fields = [s.strip() for s in props.split(",")]
    collections = [s for s in fields if re.fullmatch(_NAME,s) and s+".filter(" in ref]
    if len(collections)!=1:
        return
    rows = collections[0]
    var = re.escape(alias)
    captions = re.findall(rf">\{{{var}\.({_NAME})\}}<",ref)
    conditions = re.findall(rf'{re.escape(rows)}\.filter\(\(?{var}\)?\s*=>\s*{var}\.({_NAME})\s*===\s*"({_WORD})"',ref)
    if not captions or not 1 <= len(conditions) <= 4 or len({k for k,v in conditions})!=1:
        return
    values = list(dict.fromkeys(v for k,v in conditions))
    subsets = [" + ".join(states) for length in range(1,len(values)+1) for states in combinations(values,length)]
    action = f'{model}.{method}({{{discriminator}: "{kind}", {key}: {item}.{key}}}); {model}.{navigate}("{mode}");'
    options = dict(label=list(dict.fromkeys(captions)),include=subsets,
                   section=list(dict.fromkeys(s[group][1] for s in siblings)),open=[action])
    return dict(options=options,reference=ref,collection=owner+"."+rows,guard=guard,status=conditions[0][0],
                alias=alias,identity=identity,key=key,label=label,group=group,item=item,kind=kind,discriminator=discriminator)


def assemble(form, edit):
    options = form["options"]
    _require(type(edit) is dict and edit.keys()==options.keys())
    for key, choices in options.items():
        _require(_string(edit[key],512) in choices,"不能确定当前列表的字段或打开方式。")
    var = form["alias"]
    status = " || ".join(f'{var}.{form["status"]} === "{s}"' for s in edit["include"].split(" + "))
    condition = f'{form["item"]}.{form["discriminator"]} === "{form["kind"]}"'
    source, guard = form["collection"], form["guard"]
    fields = (f'{form["discriminator"]}: "{form["kind"]}" as const, {form["key"]}: {var}.{form["identity"]}, '
              f'{form["label"]}: {var}.{edit["label"]}, {form["group"]}: "{edit["section"]}" as const')
    return dict(rows=f"...({guard} ? {source}.filter({var} => {status}) : []).map({var} => ({{ {fields} }})),",
                dependencies=f"{guard}, {source}", open=f'if ({condition}) {{ {edit["open"]} return; }}')


def compose(infer, brief, form, scope=None):
    options = dict(form["options"])
    if scope:
        options["refresh"] = ["1500","2000","3000"]
        brief += scope["prompt"]
    source = brief+"\n现有数据与打开方法\n"+form["reference"]+"\n可供选择的代码\n"
    source += "\n".join(k+" 候选 "+" / ".join(v) for k,v in options.items())
    schema = _object(**{k:dict(type="string",enum=[*v,_DECLINE]) for k,v in options.items()})
    reply = _ask(infer,_TASK,source,_object(edits=schema),320)
    selection = dict(reply["edits"])
    if not scope:
        return dict(edits=assemble(form,selection))
    from .collection_refresh import render
    effects = render(scope,selection.pop("refresh"))
    return dict(edits=assemble(form,selection),effects=effects)
