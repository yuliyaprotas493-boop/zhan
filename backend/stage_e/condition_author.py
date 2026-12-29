"""Constrained editing for an existing numeric JSX conditional, with both outcomes visible."""
from html import escape
import re

from .line_author import _ask
from .local_author import _object, _require, _STR, _string

MODE = "沿用同一数值判断，为成立和不成立分别显示计算结果"
_PATH = r"[A-Za-z_$][\w$]*(?:\.[A-Za-z_$][\w$]*)*"
_GUARD = re.compile(
    rf"{{\s*(?P<value>(?:\[\.\.\.{_PATH}\]|{_PATH})\.length)\s*(?P<op>>=?|<=?)\s*(?P<limit>\d{{1,10}})"
    r"\s*&&\s*<(?P<tag>p|span|small|output)(?P<props>(?:\s+[\w-]+=(?:\"[^\"<>]*\"|'[^'<>]*'))*)>"
    r"(?P<body>[^<>{}]{1,180})</(?P=tag)>\s*}")
_SPEC = ("你在给已有条件写两个分支。请分别决定显示哪一个计算式、前面的短提示 prefix、后面的单位 suffix。"
         "met 为原条件成立，other 为原条件不成立。核对等号所在的分支。先按原话判断各分支需要的量，"
         "如需差值，注意区分两个减法方向并确保数量非负。prefix 和 suffix 只写屏幕上直接出现的文字，"
         "不要写代码、数字或占位符。value 选择实际计算式。")


def parse(text, binding):
    match = _GUARD.fullmatch(text.strip())
    if match and binding in re.findall(r"[\w$]+",match["value"]):
        return match.groupdict()
    return None


def formulas(rule):
    x, limit = rule["value"],rule["limit"]
    return [f"{x} - {limit}",f"{limit} - {x}", x, limit, f"Math.abs({x} - {limit})"]


def render(rule, data):
    def branch(value, attrs):
        _require(type(value) is dict and set(value)=={"prefix","value","suffix"})
        before = _string(value["prefix"],64).strip()
        after = _string(value["suffix"],16,empty=True).strip()
        _require(not re.search(r"[\d{}<>\r\n]", before+after), "提示请只给出文字。")
        expr = _string(value["value"],256)
        _require(expr in formulas(rule))
        tag = rule["tag"]
        return f"<{tag}{attrs}>{escape(before)} {{{expr}}} {escape(after)}</{tag}>"

    _require(type(data) is dict and set(data)=={"met","other"})
    test = f'{rule["value"]} {rule["op"]} {rule["limit"]}'
    return ("{"+test+" ? "+branch(data["met"],rule["props"])+" : "+
            branch(data["other"],' role="status"')+"}")


def compose(infer, brief, tag, row, binding):
    rule = parse(row,binding)
    _require(rule)
    choices = formulas(rule)
    source = brief+"\n原有行 "+row+"\n可选计算式\n"+"\n".join(choices)
    side = _object(prefix=_STR,value=dict(type="string",enum=choices),suffix=_STR)
    reply = _ask(infer,_SPEC,source,_object(edits=_object(met=side,other=side)),320)
    return dict(edits=[dict(line=tag,action="replace",code=render(rule,reply["edits"]))])


# New protocol only. Older proposals replay the exact prompt and expressions above.
_MEASURE = ("先对照用户原话，分别判断两个分支需要让人读到什么数。met 是原条件成立，other 是原条件不成立，"
            "相等时差量为零。问相距多少就选差量，方向由条件确定。若两边都问相对界限的数量，两边都选差量。"
            "只有明确要看累计多少才选当前总量。不要拿当前总量或界限本身代替差量。"
            "返工若只指出一边有问题，另一边保留已认可的含义和用词。原话和反馈优先于设计建议。"
            "每边先用用户的词写简短 label，让人分得清两种状态，再选匹配的 measure。"
            "unit 填原计量单位，没有就留空。百分比自动带百分号。只写界面文字，不写数字、算式、代码或占位符。")
_MORE, _LESS = "高于界限的差量", "低于界限的差量"
_PERCENT = "当前总量占界限的百分比"
_INVERSE = {">": "<=", ">=": "<", "<": ">=", "<=": ">"}


def _measures(rule, op):
    x, bound = rule["value"], rule["limit"]
    above = op.startswith(">")
    choices = {_MORE if above else _LESS: f"{x} - {bound}" if above else f"{bound} - {x}",
               "当前总量": x, "界限本身": bound}
    if bound != "0":
        choices[_PERCENT] = f"{x} * 100 / {bound}"
    return choices


def _measured(rule, data):
    _require(type(data) is dict and set(data) == {"met", "other"})
    tag = rule["tag"]

    def branch(side, op, props):
        _require(type(side) is dict and set(side) == {"label", "measure", "unit"})
        label = _string(side["label"], 32).strip()
        unit = _string(side["unit"], 12, empty=True).strip()
        _require(not re.search(r"[\d{}<>\x00-\x1f\x7f-\x9f\u2028-\u202e\u2066-\u2069]", label + unit))
        kind = _string(side["measure"], 32)
        choices = _measures(rule, op)
        _require(kind in choices)
        if kind == _PERCENT:
            _require(unit in ("", "%", "％"))
            unit = "%"
        else:
            _require(not re.search("[%％]", label + unit))
        suffix = " " + escape(unit) if unit else ""
        return f"<{tag}{props}>{escape(label)} {{{choices[kind]}}}{suffix}</{tag}>"

    op = rule["op"]
    met = branch(data["met"], op, rule["props"])
    other = branch(data["other"], _INVERSE[op], ' role="status"')
    return f'{{{rule["value"]} {op} {rule["limit"]} ? {met} : {other}}}'


def compose_measure(infer, brief, tag, row, binding):
    """Select meanings in one call, deriving every expression from the original guard."""
    rule = parse(row, binding)
    _require(rule and re.fullmatch(r"0|[1-9][0-9]*", rule["limit"]))
    _require(not re.search(r"\s(?:on\w+|dangerouslySetInnerHTML|ref|children)=", rule["props"], re.I))
    source = brief + "\n原有行 " + row + "\n"
    sides = {}
    for name, op in (("met", rule["op"]), ("other", _INVERSE[rule["op"]])):
        choices = list(_measures(rule, op))
        source += f'{name} 当前量 {op} 界限 {rule["limit"]}，可选 ' + "、".join(choices) + "\n"
        sides[name] = _object(label=_STR, measure=dict(type="string", enum=choices), unit=_STR)
    answer = _ask(infer, _MEASURE, source, _object(edits=_object(**sides)), 256)
    code = _measured(rule, answer["edits"])
    return dict(edits=[dict(line=tag, action="replace", code=code)])


def _legend(rule,op):
    """Short Chinese labels describe a quantity, never the truth value of its guard."""
    upper = rule["op"].startswith(">")
    names = {_MORE:"超出" if upper else "高出下限", _LESS:"剩余" if upper else "还差",
             "当前总量":"当前总量", "界限本身":"上限" if upper else "下限", _PERCENT:"占比"}
    return {names[k]:k for k in _measures(rule,op)}


def compose_quantity(infer, brief, tag, row, binding):
    """The engineer selects a quantity and unit. Label and arithmetic share one definition."""
    rule = parse(row,binding)
    _require(rule and re.fullmatch(r"0|[1-9][0-9]*",rule["limit"]))
    _require(not re.search(r"\s(?:on\w+|dangerouslySetInnerHTML|ref|children)=",rule["props"],re.I))
    source = brief+"\n原有行 "+row+"\n"
    specs, legends = {}, {}
    for name, op in (("met",rule["op"]), ("other",_INVERSE[rule["op"]])):
        legend = legends[name] = _legend(rule,op)
        expr = _measures(rule,op)
        source += f'{name} 当前量 {op} {rule["limit"]}，选择一项\n'
        source += "\n".join(f"{label} = {expr[key]}" for label,key in legend.items())+"\n"
        specs[name] = _object(quantity=dict(type="string",enum=list(legend)),unit=_STR)
    task = ("直接按照用户原话为两种情况各选择一个要显示的数值 quantity。"
            "用户询问与边界相差多少时，应当显示差值；询问累计数量时才显示当前总量。"
            "met 是条件成立，other 是条件不成立。界面用选择的数量名称解释数字。"
            "unit 只写单位，没有单位和百分比都留空。")
    answer = _ask(infer,task,source,_object(edits=_object(**specs)),224)["edits"]
    _require(type(answer) is dict and answer.keys()==specs.keys())
    data = {}
    for name,side in answer.items():
        _require(type(side) is dict and set(side)=={"quantity","unit"})
        label = _string(side["quantity"],32)
        _require(label in legends[name])
        data[name] = dict(label=label,unit=side["unit"],measure=legends[name][label])
    return dict(edits=[dict(line=tag,action="replace",code=_measured(rule,data))])
