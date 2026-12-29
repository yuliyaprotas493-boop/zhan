"""Explain a quoted submit action without changing how the form decides or submits.

Only the parser produces predicates. The proposal supplies presentation text,
never an expression, a handler, a source location, or an authorization.
"""
import json
import re

from .form_map import forms
from .guided_author import _validate
from .line_author import _apply, _ask, _chinese
from .local_author import _STR, _array, _items, _object, _require


_PAIRS = ('“”', '‘’', '「」', '『』', '«»', '""', "''")
_QUOTED = re.compile("|".join(re.escape(a) + "([^" + re.escape(a+b) + r"\n\r]{1,120})" + re.escape(b)
                              for a,b in _PAIRS))
_EXPLAIN = "解释按钮不能点击的原因"
_ALL, _FILLED, _SKIP = "解释各项限制", "只解释已有内容时的限制", "依据不足"
_REASONS = {"empty":"输入内容为空", "duplicate":"与已有内容重复", "length":"长度不合要求",
            "unchanged":"没有更改原内容"}


def caption_in(wish):
    labels = {m[m.lastindex] for m in _QUOTED.finditer(wish)}
    return labels.pop() if len(labels)==1 else None


def locate(wish, files):
    label = caption_in(wish)
    if not label:
        return None
    hits = forms(files, label)
    return hits[0] if len(hits) == 1 else None


def _choice(*names):
    return dict(type="string", enum=list(names))


def _literal(value):
    text = _chinese(value, 48)
    _require(text.isprintable() and not re.search(r"[<>{}\x60]", text), "按钮说明只能包含简短的提示文字。")
    return json.dumps(text, ensure_ascii=False)


def plan(wish, files, infer, feedback, row, previous):
    caption, path, number = row["label"], row["path"], row["line"]
    brief = (f"用户原话 {wish}\n按钮原文 {caption}\n输入提示 {'、'.join(row['fieldHints'])}\n"
             + (f"上次未通过 {feedback}\n" if feedback else ""))
    intent = _ask(infer, "用户希望了解现有按钮的不可用原因，还是要改其他功能？只判断目的。"
                  "understanding 用一句中文复述想看到的效果。不要求解释原因时，选其他需求。",
                  brief, _object(operation=_choice(_EXPLAIN, "其他需求", _SKIP), understanding=_STR), 144)
    _require(intent["operation"] == _EXPLAIN, "未确定需要解释这个按钮的限制。")
    understanding = _chinese(intent["understanding"], 256)
    selection = dict(subject=caption, button=dict(path=path, line=number), understanding=understanding)
    guards = row["guards"]
    reasons = {f"r{i}":g for i,g in enumerate(guards, 1)}
    available = [_ALL]
    if {"empty"} < {g["kind"] for g in guards}:
        available.append(_FILLED)
    source = "".join(f"{k} {_REASONS[g['kind']]}，原条件 {g['evidence']}\n" for k,g in reasons.items())
    design = _ask(infer, "只在该按钮附近解释已存在的禁用条件，不改变提交。"
                  "根据用户的问题选择解释范围。rationale 简述触发时机和依据。acceptance 写两条实际可检查的行为，"
                  "包括改为有效内容后提示如何变化。禁止编造其他约束。",
                  brief+"现有禁用条件\n"+source, _object(locations=_choice(*available, _SKIP), rationale=_STR,
                  acceptance=dict(_array(_STR,3),minItems=1)), 256)
    _require(design["locations"] in available, "没有足够依据解释按钮状态。")
    rationale = _chinese(design["rationale"], 360)
    acceptance = [_chinese(item,240) for item in _items(design,"acceptance",3)]
    _require(len(acceptance) == len(set(acceptance)))
    if design["locations"] == _FILLED:
        reasons = {k:g for k,g in reasons.items() if g["kind"] != "empty"}
    details = "".join(f"{k} {_REASONS[g['kind']]}\n" for k,g in reasons.items())
    answer = _ask(infer, "为每个编号写独立的中文行内提示。每项只解释这一条限制，并给出简短建议。"
                  "用普通人能理解的话，不写代码、编号或技术术语，每项不超过三十字。",
                  brief+"只会在对应条件成立时展示\n"+details,
                  _object(edits=_object(**dict.fromkeys(reasons,_STR))), 256)["edits"]
    _require(type(answer) is dict and answer.keys() == reasons.keys())
    code = "\n".join("{(" + g["condition"] + ') && <span role="status">{' + _literal(answer[k]) + "}</span>}"
                     for k,g in reasons.items())
    paths = dict(enumerate(sorted(files), 1))
    key = next(i for i,p in paths.items() if p == path), number
    line = files[path].split("\n")[number-1]
    _require(line.lstrip().startswith("<button"))
    if number <= files[path].count("\n"):
        line += "\n"
    tag = f"{key[0]}:{number}"
    changes = dict(edits=[dict(line=tag, action="before", code=code)])
    edits = _apply(changes, files, paths, {tag:key}, {key:line})
    _require(previous is None or previous["edits"] != edits, "与退回版没有差异。")
    status = _validate(edits, files)
    _require(status == "clean", "未完成按钮提示的语法预检。")
    return dict(selection=selection, understanding=understanding, rationale=rationale,
                acceptance=acceptance, edits=edits, preflight=status)
