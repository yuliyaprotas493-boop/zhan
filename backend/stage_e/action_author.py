"""Select a labelled action and work from its actual event and state transitions."""
from io import StringIO
import re

from . import action_focus, action_map
from .button_author import _choice, _SKIP
from .guided_author import _validate
from .line_author import _apply, _ask, _chinese, _EDIT, _DESIGN, _PROPOSAL, _steps
from .local_author import RepeatedBehavior, _STR, _array, _items, _object, _require

_RESTORE = "键盘关闭后把焦点还给打开它的按钮"
_OTHER = "调整这个控件的其他行为或呈现"
_OPEN = "打开后进入面板内部"
_SAME = "只在从该入口打开且键盘确实关闭时恢复"
_ANY = "离开任何页面都恢复"
_BACK = "只有从原按钮进入并按指定键关闭时回到原按钮"
_NEVER = "关闭后不改变焦点"
_ALWAYS = "不论怎么进入或关闭都回到原按钮"


def _options(labeled, *items):
    # The JSON grammar constrains output but does not show the model its menu.
    return ("\n可选结果\n"+"\n".join("· "+value for value in (*items, _SKIP))) if labeled else ""


def _pick(infer, task, context, field, choices, limit, **extra):
    """Name observable outcomes with short, disjoint codes. Do not bias decoding
    towards the most likely first token of a long Chinese sentence."""
    _require(0 < len(choices) <= 20)
    codes = {chr(65+i): value for i,value in enumerate(choices)}
    codes["X"] = _SKIP
    menu = "".join(f"\n{c}　{value}" for c,value in codes.items())
    schema = _object(**extra, **{field:_choice(*codes)})
    reply = _ask(infer, task+f"最后一个字段 {field} 只写对应字母。", context+menu, schema, limit)
    _require(reply[field] in codes)
    return {**reply,field:codes[reply[field]]}


def _restore(infer, brief, binding, goal, label, files, labeled):
    _require(binding, "找到按钮，但没有核对到它与键盘关闭操作之间的完整联系。")
    b = binding
    chain = (f'入口 {label} 在 {b["target"]}:{b["line"]} 把 {b["state"]} 改为 {b["opened"]}。\n'
             f'已有 {b["hotkey"]} 处理在 {b["hook"]}:{b["dismiss"]} 切换到 {b["closed"]}。'
             "按钮可能在打开后从页面移除，关闭后重新出现。其他入口也可能进入该区域。\n")
    if labeled==2:
        design = _pick(infer,"确定何时移动焦点，保留既有的关闭顺序。用一句中文说明依据，列出两条可测结果。",
                       brief+chain,"locations",(_SAME,_OPEN,_ANY),260,rationale=_STR,
                       acceptance=dict(_array(_STR,3),minItems=1))
    else:
        design = _ask(infer, "确定何时把键盘焦点交回入口。只按用户的要求改变焦点，不改原先的关闭顺序。"
                  "rationale 用中文简述为什么，acceptance 给出两条能实际检验的结果。",
                  brief+chain+_options(labeled, _SAME, _OPEN, _ANY), _object(locations=_choice(_SAME, _OPEN, _ANY, _SKIP),
                                      rationale=_STR, acceptance=dict(_array(_STR,3),minItems=1)), 260)
    _require(design["locations"] == _SAME, "关闭条件没有与原请求对齐。")
    reason = _chinese(design["rationale"],360)
    criteria = _criteria(design)
    task = ("检验操作结果。先从指定按钮进入，按已有快捷键退出。"
            "再从别的地方进入并退出。选择两次焦点应有的表现。没有把握就停。")
    prompt = brief+chain+"期望结果 "+goal+"\n"+"\n".join(criteria)
    answer = (_pick(infer,task,prompt,"edits",(_BACK,_NEVER,_ALWAYS),80) if labeled==2 else
              _ask(infer, task, prompt+_options(labeled,_BACK,_NEVER,_ALWAYS),
                   _object(edits=_choice(_BACK, _NEVER, _ALWAYS, _SKIP)), 80))
    _require(answer["edits"] == _BACK, "没有核对到应当恢复的原入口。")
    return action_focus.compose(files, b), criteria, reason


def _criteria(design):
    criteria = [_chinese(c,240) for c in _items(design, "acceptance", 3)]
    _require(len(criteria) == len(set(criteria)))
    return criteria


def _lines(infer, brief, files, rows, goal, labeled):
    # Scope the proposal to intact lines shown to the engineer. Hints and
    # comments never become file names or executable instructions.
    paths = dict(enumerate(sorted(files),1))
    span = action_map.render(files, rows)
    shown = {}
    for row in rows:
        p = row["path"]
        _require(not set("\u2028\u2029").intersection(files[p]))
        i = next(i for i, name in paths.items() if name == p)
        if i not in shown:
            shown[i] = list(StringIO(files[p], newline="\n"))
    visible = {}
    for record in span.split("\n"):
        tag, _, text = record.partition("|")
        i, n = map(int, tag.split(":"))
        if 1 <= n <= len(shown[i]):
            value = shown[i][n-1]
            _require(value.rstrip("\r\n") == text)
            visible[i,n] = value
    anchors = {f"{i}:{n}": (i,n) for (i,n), value in visible.items()
               if value.strip() and files[paths[i]].count(value) == 1}
    _require(anchors, "找不到能单独核对的修改位置。")
    context = brief+"期望 "+goal+"\n控件和相连的处理逻辑\n"+span+"\n"
    if labeled:
        locations = dict(_array(_object(line=_choice(*sorted(anchors)), purpose=_STR), 3), minItems=1)
        schema = _object(locations=locations, acceptance=_PROPOSAL["properties"]["acceptance"])
        design = _ask(infer, _DESIGN+"每处 line 只填文件号:行号，purpose 用一句中文说明具体行为，勿抄代码。",
                      context, schema, 350)
        steps = []
        for step in _items(design,"locations",3):
            _require(type(step) is dict and set(step)=={"line","purpose"} and step["line"] in anchors)
            steps.append(step["line"]+" "+_chinese(step["purpose"],180))
        guide = "\n".join(steps)
    else:
        design = _ask(infer, _DESIGN, context, _PROPOSAL, 350)
        guide = "\n".join(_steps(design, visible))
    schema = _object(edits=dict(_array(_object(
        line=_choice(*sorted(anchors)), action=_choice("replace","before","after"), code=_STR), 6), minItems=1))
    changes = _ask(infer, _EDIT, context+"逐项核实再实施\n"+guide, schema, 768)
    return _apply(changes,files,paths,anchors,visible), _criteria(design), guide


def _bound_return(wish, label, rows, files):
    """The proposal is deterministic once the requested event and both ends
    of its transition are bound. Acceptance is observable by a reviewer."""
    b = action_focus.binding(files,rows)
    _require(b, "没有唯一匹配的键盘关闭动作。")
    key = b["hotkey"]
    names = {key.casefold()}
    if key=="Escape":
        names.update(("esc","退出键"))
    tokens = re.findall(r"[a-z0-9]+",wish.casefold())
    _require(any(k in tokens if k.isascii() else k in wish for k in names),
             "请求中的按键与实际关闭操作不一致。")
    _require(re.search(r"焦点|聚焦|光标|键盘|focus|\btab\b",wish,re.I),
             "没有核对到用户希望改变焦点的依据。")
    criteria = [
        f"通过「{label}」打开后，用 {key} 关闭，焦点回到「{label}」，可直接再次打开。",
        f"{key} 仍按原顺序处理更上层的内容，目标区域未关闭时不抢回焦点。",
        "没有从该按钮进入时，不把焦点移到它上面。",
    ]
    reason = (f"沿用 {key} 的原关闭逻辑，只记录这次从哪个按钮打开。"
              f"界面从 {b['opened']} 返回 {b['closed']} 后，再聚焦当前实例的按钮。")
    return action_focus.compose(files,b), criteria, reason


def plan(wish, files, infer, feedback, target, previous, *, version):
    labeled = min(version-24,2)
    label, rows = target
    _require(label and label in wish and len([r for r in rows if r["kind"]=="action"]) == 1,
             "页面操作名称不唯一，不能确定要修改的入口。")
    brief = f"用户原话 {wish}\n现有操作 {label}\n" + (f"独审退回 {feedback}\n" if feedback else "")
    choices = _choice(_RESTORE,_OPEN,_OTHER,_SKIP)
    if labeled==2:
        decision = _pick(infer,"先用一句中文还原操作结果。关注最后一步，用户想让键盘焦点停在哪里？"
                         "没有涉及键盘焦点的操作归到 C，遇到同名但无关的操作选 X。",
                         brief,"operation",(_RESTORE,_OPEN,"目标与键盘焦点无关"),144,understanding=_STR)
        if decision["operation"]=="目标与键盘焦点无关":
            decision["operation"]=_OTHER
    elif labeled:
        decision = _ask(infer, "先用一句中文说清操作、时间顺序与最终结果，再按最终结果选择最具体的选项。"
                        "如果只是提到这个按钮，目标和它的行为无关，选依据不足。",
                        brief+_options(True,_RESTORE,_OPEN,_OTHER), _object(understanding=_STR, operation=choices), 144)
    else:
        decision = _ask(infer, "按用户希望发生的事情判断操作。区分打开后进入面板、关闭后恢复入口、"
                        "其他具体改动。若同名但动作无关选依据不足。understanding 用一句中文保留原意。",
                        brief, _object(operation=choices, understanding=_STR), 144)
    op = decision["operation"]
    _require(op in (_RESTORE, _OPEN, _OTHER), "无法确认用户要改变这个操作。")
    goal = _chinese(decision["understanding"],256)
    if op == _RESTORE and version>=27:
        edits, criteria, reason = _bound_return(wish, label, rows, files)
    elif op == _RESTORE:
        edits, criteria, reason = _restore(infer, brief, action_focus.binding(files,rows), goal, label, files, labeled)
    elif version>=30:
        from . import surface_author
        selected = dict(operation=op, understanding=goal, subject=label)
        return surface_author.plan(wish, files, infer, feedback, selected, previous,
                                   dict(rows[0], label=label, related=rows[1:]), connected=version>=32,
                                   spans=version>=36, paired=version>=37)
    else:
        edits, criteria, reason = _lines(infer, brief, files, rows, goal, labeled)
    if previous is not None and edits == previous["edits"]:
        raise RepeatedBehavior("返工没有带来新的行为变化。")
    _require(len({e["path"] for e in edits})<=4 and _validate(edits,files)=="clean",
             "没有通过项目语法预检。")
    source = rows[0]
    selection = dict(subject=label, operation=op, understanding=goal,
                     action=dict(path=source["path"], line=source["first"], component=source["component"]))
    return dict(selection=selection, understanding=goal, acceptance=criteria, rationale=reason, edits=edits,
                preflight="clean")
