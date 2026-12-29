"""Bounded, single-line syntax slots for the surface editor, protocol 36."""
from collections import defaultdict
import re
import subprocess

from . import ts_preflight
from .local_author import _STR, _array, _items, _object, _require, _string
from .source_map import _cost


_LABELS = {
    "text": "改文字", "guard": "替换条件", "or": "放宽条件，仅填新增的或条件",
    "and": "收紧条件，仅填新增的且条件", "expr": "改花括号内表达式",
    "init": "改初始化表达式", "call": "改语句表达式，不带分号",
    "attr": "替换一个属性，含属性名", "add": "给标签新增一个属性",
    "before": "在此之前插入一个 JSX 子项", "after": "在此之后插入一个 JSX 子项",
}
_TASK = ("按设计选择 slot，code 只写这一处需要的新内容，单行。不要写行号、整行源码、解释或 Markdown。"
         "宿主保留周围的原代码、标点及换行。条件只填判断式，新增属性写成 名字={值}，"
         "插入子项写完整标签或 {表达式}。复用当前作用域已有名称，不增加未要求的行为。")


def read(files):
    """Read source-relative offsets only. Never forward a filename to Node."""
    try:
        paths, rows = ts_preflight.inventory(files, "--edit-spans")
        _require(paths == sorted(files) and len(rows) <= 32768)
        lines = [files[p].split("\n") for p in paths]
        result = defaultdict(dict)
        for row in rows:
            _require(type(row) is list and len(row) == 7)
            i, n, start, end, kind, low, high = row
            _require(all(type(v) is int for v in (i,n,start,end,low,high)) and
                     0 <= i < len(paths) and 1 <= n <= len(lines[i]))
            _require(type(kind) is str and (kind in _LABELS or kind == "child") and kind not in ("or","and"))
            _require(0 <= start <= end <= len(lines[i][n-1].removesuffix("\r")) and
                     (start == end) == (kind in ("add","before","after")))
            _require((n <= low <= high <= len(lines[i])) if kind == "guard" else low == high == 0)
            result[paths[i],n].setdefault((kind,start,end), []).append((low,high))
        return result
    except (ValueError, TypeError, OSError, subprocess.SubprocessError):
        raise ValueError("无法核对可编辑的语法位置。") from None


def guards(files, scene, spans):
    """Supply only predicates whose actual branch encloses the selected JSX."""
    path = scene["path"]
    lines = files[path].split("\n")
    found = []
    for n in range(scene["first"]-1, max(0, scene["first"]-81), -1):
        row = spans.get((path,n), {})
        if any(kind == "guard" and any(a <= scene["first"] and scene["last"] <= b for a,b in ranges)
               for (kind,_,_),ranges in row.items()) and len(lines[n-1]) <= 520:
            found.append(dict(path=path, component=scene["component"], first=n, last=n, kind="外层条件"))
            if len(found) == 4:
                break
    return reversed(found)


def menu(locations, paths, anchors, visible, spans, budget):
    """Offer a closed menu only on the unique, visible lines picked by design."""
    slots, descriptions = {}, []
    for tag in locations:
        i,n = anchors[tag]
        source = visible[i,n].rstrip("\r\n")
        options = []
        for kind,start,end in spans.get((paths[i],n), {}):
            if kind == "child":
                continue
            label = source[start:end] or (source[:start][-18:] if kind != "before" else source[start:start+18])
            if len(label)>34:
                label = label[:30]+"…"
            for op in (("guard","or","and") if kind == "guard" else (kind,)):
                options.append((op,start,end,label))
        _require(options, "选中行缺少可修改的语法位置。")
        for op,start,end,label in options:
            key = f"S{len(slots)+1}"
            description = f"{key} {tag} {_LABELS[op]}「{label}」\n"
            budget -= _cost(description)
            _require(budget >= 0, "选中行的可改位置太多。")
            descriptions.append(description)
            slots[key] = tag,op,start,end
    schema = _object(edits=dict(_array(_object(slot=dict(type="string",enum=list(slots)), code=_STR),4),minItems=1))
    return slots, schema, _TASK, "\n可改位置\n"+"".join(descriptions)


def assemble(reply, slots, paths, anchors, visible):
    """Rebuild full original lines for the existing exact-anchor edit gate."""
    changes = defaultdict(list)
    for item in _items(reply, "edits", 4):
        _require(type(item) is dict and set(item) == {"slot","code"})
        key = _string(item["slot"], 16)
        _require(key in slots, "没有这个语法位置。")
        tag, op, start, end = slots[key]
        source = visible[anchors[tag]]
        old = source[start:end]
        code = _string(item["code"], 4096)
        _require(not re.search(r"[\r\n\u2028\u2029\ufeff]|```",code), "只允许单行代码。")
        code = code.strip()
        _require(code != old.strip(), "不要照抄原有内容。")
        if op in ("or", "and"):
            join = "||" if op == "or" else "&&"
            code = f"(({old}) {join} ({code}))"
            op = "guard"
        elif op == "guard":
            code = f"({code})"
        elif op == "add":
            code = " "+code
            op = "attr"
        elif op in ("before","after"):
            _require(not source[:start].rstrip().endswith(code) and not source[end:].lstrip().startswith(code),
                     "插入时不要复写已有子项。")
            op = "child"
        elif op == "text" and code.startswith(("{","<")):
            op = "child"
        changes[tag].append((start,end,op,code))
    answer, checks = [], []
    for tag, edits in changes.items():
        i,n = anchors[tag]
        source = visible[i,n].rstrip("\r\n")
        cursor = 0
        line = ""
        for start,end,kind,code in sorted(edits):
            _require(start >= cursor and start >= 0, "修改范围重叠。")
            line += source[cursor:start]
            checks.append((paths[i],n,kind,len(line)+int(code.startswith(" ")),len(line)+len(code)))
            line += code
            cursor = end
        _require(len({a for a,_,_,_ in edits}) == len(edits), "不能重复填写同一位置。")
        answer.append(dict(line=tag,action="replace",code=line+source[cursor:]))
    return dict(edits=answer), checks


def verify(revised, checks):
    """Even syntactically valid code may escape a slot or add another sibling."""
    after = read(revised)
    for path,n,kind,a,b in checks:
        _require((kind,a,b) in after.get((path,n), {}), "新内容超出了所选语法位置，请只填一个完整片段。")
