"""Offer local text operations only when the field, change event and owning form agree."""
from dataclasses import dataclass
import json
import re

from .interaction_map import _FORM
from .local_author import _object, _require, _string
from .line_author import _ask

MODE = "新增只改当前输入值、不提交表单的操作按钮"
_ID = r"[A-Za-z_$][\w$]*"
_REF = _ID + r"(?:\." + _ID + r")*"


def _prop(code,name):
    m = re.findall(rf"(?<![\w-]){name}\s*=\s*\{{\s*({_REF})\s*\}}",code)
    return m[0] if len(m)==1 else ""


@dataclass(frozen=True)
class Field:
    location: str
    value: str
    setter: str
    lock: str
    focus: str
    expressions: tuple[str,...]
    before: str = ""


def field(row,paths,files,anchors,*,strict=True):
    """A small source-verifiable subset of controlled inputs. Fall back for unfamiliar code."""
    if row.label.partition(" ")[0].lower() not in ("textarea","text","input"):
        return None
    tag = next((t for t,k in anchors.items() if k==(row.file,row.last)), None)
    if not tag or not row.binding:
        return None
    source = files[paths[row.file]][:65536]
    lines = source.split("\n")
    code = "\n".join(lines[row.first-1:row.last]).strip()
    match = _FORM.fullmatch(code)
    if not match or "..." in code or not code.endswith("/>"):
        return None
    before = "\n".join(lines[:row.first-1])
    after = "\n".join(lines[row.last:])
    previous = before.rsplit("<form",1)
    if (len(previous)!=2 or "</form>" in previous[1] or "</form>" not in after
            or "<form" in after.partition("</form>")[0]):
        return None
    binding = _prop(code,"value")
    if not binding or binding.split(".")[-1]!=row.binding:
        return None
    handlers = re.findall(rf"\bonChange\s*=\s*\{{\s*\(?({_ID})\)?\s*=>\s*(.*?)\s*\}}\s*/>",code,re.S)
    if len(handlers)!=1:
        return None
    event, body = handlers[0]
    calls = re.findall(rf"(?<![\w$.])({_REF})\(\s*{re.escape(event)}\.(?:currentTarget|target)\.value\s*\)",body)
    if len(calls)!=1:
        return None
    setter, = calls
    if (setter.split(".")[-1] != "set"+row.binding[0].upper()+row.binding[1:]
            or setter.rpartition(".")[0] != binding.rpartition(".")[0]):
        return None
    lock = _prop(code,"disabled")
    focus = _prop(code,"ref")
    if "readOnly" in code or "disabled" in code and not lock or "ref=" in code and not focus:
        return None
    # Only reuse a literal reset when the same component already writes it.
    prefix = re.split(r"\bfunction\s+\w+\s*\(", previous[0])[-1]
    initial = ""
    if strict:
        # A conditional, normalized or multi-step input handler may enforce
        # rules. Do not synthesize a second route around it.
        boundaries = re.split(r"\b(?:function\s+\w+\s*\(|(?:const|let)\s+[A-Z]\w*\s*=(?:\s*async)?\s*(?:\([^()]*\)|\w+)\s*=>)",previous[0])
        prefix = boundaries[-1]
        edit = body.strip().strip(";").strip()
        if edit.startswith("{") and edit.endswith("}"):
            edit = edit[1:-1].strip().rstrip(";").strip()
        parts = [s.strip() for s in edit.split(";")]
        plain = rf"{re.escape(setter)}\(\s*{re.escape(event)}\.(?:currentTarget|target)\.value\s*\)"
        if not re.fullmatch(plain,parts[-1]) or len(parts)>2:
            return None
        if len(parts)==2:
            reset = re.fullmatch(r"""(set[A-Z]\w*)\(\s*(["'])\2\s*\)""",parts[0])
            if not reset or reset[1]==setter or not re.search(
                    rf"""\bconst\s+\[\s*\w+\s*,\s*{reset[1]}\s*\]\s*=\s*useState\(\s*(["'])\1\s*\)""",prefix):
                return None
            initial = parts[0]+"; "
        if focus and not re.fullmatch(_ID,focus):
            return None
    values = [binding+"."+method+"()" for method in ("trim","trimStart","trimEnd","toUpperCase","toLowerCase")]
    if re.search(rf"(?<![\w$.]){re.escape(setter)}\(\s*([\"'])\1\s*\)",prefix):
        values.append('""')
    return Field(tag,binding,setter,lock,focus,tuple(values),initial)


def effects(form):
    """Describe a fixed, non-personal example. No source or generated JS is executed."""
    transformations = {
        "trim":"去除首尾空白", "trimStart":"去除开头空白", "trimEnd":"去除末尾空白",
        "toUpperCase":"转换为大写", "toLowerCase":"转换为小写",
    }
    return {("清空全部文字" if value=='""' else transformations[value.split(".")[-1][:-2]]):value
            for value in form.expressions}


def compose(infer,brief,form,*,by_effect=False):
    """The author selects an expression and label. The renderer cannot submit, navigate or save."""
    choices = effects(form) if by_effect else {v:v for v in form.expressions}
    options = [*choices, "无合适的表达式"]
    schema = _object(edits=_object(value=dict(type="string",enum=options),label=dict(type="string")))
    task = ("你负责在输入框旁放一个本地操作按钮。只影响还在填写的文字，不提交，不跳转。"
            "value 选择满足原话的真实表达式。注意去掉空白与改变整段内容的区别。"
            "label 写让人一看就懂结果的简短中文动词，最多八个字，不要解释。")
    context = brief+"\n当前值 "+form.value+"\n可写入的表达式\n"+"\n".join(form.expressions)
    if by_effect:
        task = ("选一项符合原话的界面动作作为 value，label 是准确概括该动作的中文按钮名，最多八个字。"
                "检查点击后是否还保留正文。不要把示例值写进按钮。")
        sample = "  Hello 二\nAb  "
        funcs = {"trim":str.strip,"trimStart":str.lstrip,"trimEnd":str.rstrip,
                 "toUpperCase":str.upper,"toLowerCase":str.lower}
        context = brief+"\n输入示例 "+json.dumps(sample,ensure_ascii=False)+"\n按下不同按钮后的实际内容\n"
        for name,value in choices.items():
            result = "" if value=='""' else funcs[value.split(".")[-1][:-2]](sample)
            context += name+" → "+json.dumps(result,ensure_ascii=False)+"\n"
    response = _ask(infer,task,context,schema,144)
    edit = response["edits"]
    _require(type(edit) is dict and set(edit)=={"value","label"})
    expression = _string(edit["value"],128)
    label = _string(edit["label"],12).strip()
    _require(expression in choices and re.fullmatch(r"[\u3400-\u9fff]{1,8}",label))
    expression = choices[expression]
    disabled = " || ".join(x for x in (form.lock, "!"+form.value) if x)
    handler = form.before+form.setter+"("+expression+");"
    if form.focus:
        handler += " "+form.focus+".current?.focus();"
    code = ('<button type="button" disabled={'+disabled+'} onClick={() => { '
            +handler+" }}>" +label+"</button>")
    return dict(edits=[dict(line=form.location,action="after",code=code)])
