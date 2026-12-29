"""Select a visible interface, then edit only intact original lines in the selected neighborhood."""
from collections import Counter
from io import StringIO

from . import action_map, scope_guard, surface_map
from .button_author import _choice
from .guided_author import _revised, _validate
from .line_author import _apply, _ask, _chinese, _EDIT
from .local_author import RepeatedBehavior, _STR, _array, _items, _object, _require
from .source_map import _cost


def options(wish, files):
    # Never let ranking, clipping, or an array position decide between namesakes.
    rows = surface_map.locate(files, wish)
    counts = Counter(action_map._norm(r["label"]) for r in rows)
    actions = {}
    for r in rows:
        if r["kind"]=="field" or counts[action_map._norm(r["label"])] != 1:
            continue
        label = " ".join(r["label"].split())
        if not label or len(label)>48:
            continue
        noun = "文字" if r["kind"]=="text" else "操作"
        actions[f"调整「{label}」这处{noun}或附近的显示"] = r
    return actions


def mentions(wish, scenes):
    """Order hints by what is visibly named. No image, path or project-specific terms."""
    from . import scene_match
    names = list(scenes)
    order = scene_match.match(wish, scenes)
    return {names[i]:scenes[names[i]]["label"] for i in order
            if scenes[names[i]]["label"] in wish and len(scenes[names[i]]["label"]) > 1}


def _window(files, scene, budget, *, connected=False, spans=None):
    """Display the selected source and its evidenced connections. Only the numbered lines are editable."""
    paths = dict(enumerate(sorted(files), 1))
    numbers = {p:i for i,p in paths.items()}
    candidates = [scene]
    if spans is not None:
        from . import edit_spans
        candidates.extend(edit_spans.guards(files,scene,spans))
    if connected:
        from . import ui_context
        # Keep the same immutable anchor. Only add compiler-observed peers or
        # symbol declarations. Never make text a proxy for a different scope.
        candidates.extend(ui_context.expand(files, scene))
    candidates.extend(scene["related"])
    kept, _ = action_map._pack(files, candidates, budget)
    _require(kept and kept[0]==scene, "现有代码范围过大，不能核对这处操作。")
    lines, anchors, visible = {}, {}, {}
    chunks = []
    for r in kept:
        i = numbers[r["path"]]
        source = files[paths[i]]
        _require(not set("\u2028\u2029").intersection(source))
        if i not in lines:
            lines[i] = list(StringIO(source, newline="\n"))
        start, end = r["first"], r["last"]
        _require(1<=start<=end<=len(lines[i]))
        if all((i,n) in visible for n in range(start,end+1)):
            continue
        label = {"control":"同组控件", "list":"渲染列表", "state":"本地状态", "handler":"事件处理",
                 "declaration":"被引用的声明", "element":"完整元素"}.get(r["kind"],r["kind"]) if connected else r["kind"]
        chunks.append(f"文件{i} · {r['component']} · {label}")
        for n in range(start,end+1):
            key = i,n
            if key in visible:
                continue
            line = visible[key] = lines[i][n-1]
            label = "-"
            if line.strip() and source.count(line)==1 and (spans is None or spans.get((paths[i],n))):
                label = f"L{len(anchors)+1:02}"
                anchors[label] = key
            chunks.append(label+"|"+line.rstrip("\r\n"))
    _require(anchors, "找不到能唯一核对的行。")
    return paths, anchors, visible, "\n".join(chunks)


def _implement(context, guide, infer, files, locations, paths, anchors, visible, previous, *, connected=False, spans=None):
    schema = _object(edits=dict(_array(_object(line=_choice(*locations),
                      action=_choice("replace","before","after"), code=_STR), 4), minItems=1))
    task = _EDIT+"本次只能改设计中选出的行。没有定义的名字不能直接使用。"
    if connected:
        task += ("先照着原始行补齐需要改变的部分。replace 必须保留未改动的属性、回调和标签，"
                 "before 或 after 不可再抄一遍原行。只返回 edits，勿输出解释。")
    if spans is not None:
        from . import edit_spans
        from .line_author import _RULES
        budget = 3000 - _cost(_RULES + edit_spans._TASK + context + guide)
        slots, schema, task, menu = edit_spans.menu(locations,paths,anchors,visible,spans,budget)
        guide += menu
    correction = ""
    for turn in range(2):
        # A failed dispatch, a missing reply, or a malformed envelope can never authorize a retry.
        reply = _ask(infer, task, context+"\n核对设计\n"+guide+correction, schema, 768)
        try:
            selected = {tag:anchors[tag] for tag in locations}
            if spans is not None:
                reply, checks = edit_spans.assemble(reply,slots,paths,selected,visible)
            edits = _apply(reply, files, paths, selected, visible)
            _require(len({e["path"] for e in edits})<=4)
            if previous is not None and edits==previous["edits"]:
                raise RepeatedBehavior("返工与上次没有差异。")
            _require(_validate(edits,files)=="clean","未通过语法检查。")
            revised = _revised(edits,files)
            scope_guard.check({p:files[p] for p in revised},revised)
            if spans is not None:
                edit_spans.verify(revised,checks)
            return edits
        except RepeatedBehavior:
            raise
        except ValueError as exc:
            if turn or exc.__context__ is not None:
                raise
            correction = "\n上次修改未通过。"+str(exc)[:140]+"必须重新从原件修改。"


def plan(wish, files, infer, feedback, selected, previous, scene, *, connected=False, spans=False, paired=False):
    if paired:
        from .source_map import connect
        scene = connect(files, scene, wish)
    goal = _chinese(selected["understanding"],256)
    brief = f"用户原话 {wish}\n期望结果 {goal}\n对应界面 {scene['label']}\n"
    if feedback:
        brief += "独审退回 "+feedback+"\n"
    locations_by_line = None
    if spans:
        from . import edit_spans
        locations_by_line = edit_spans.read({r["path"]:files[r["path"]] for r in (scene,*scene["related"])})
    paths, anchors, visible, shown = _window(files, scene, min(1660,2200-_cost(brief)), connected=connected,
                                            spans=locations_by_line)
    context = brief+"可用的源码片段。编号前缀和竖线不属于原文，横线标记的行仅供参考。\n"+shown
    schema = _object(locations=dict(_array(_object(line=_choice(*anchors),purpose=_STR),4),minItems=1),
                     acceptance=dict(_array(_STR,3),minItems=1))
    task = ("找出实现结果必须改动的最少几行。每项选择一个 L 开头的原文编号并用一句中文写明这行的改法。"
            "不能借用其他作用域的名字，不得增加未要求的权限或副作用。写出两条可观察的验收条件。")
    if connected:
        task += ("优先找已有的回调、变量或被渲染的集合。用户提到的标题可能只是定位线索，"
                 "注意同组的具体元素。改属性应选开标签所在行。只需出现一次的内容不能插进循环体。"
                 "一个编号最多选一次，purpose 写出原有变量名和改法。不改示例，不改无关界面。")
    if spans:
        task += ("先核对现有内容在什么条件下出现。若当前已有所需元素和行为，仅需改变可见范围，"
                 "优先选控制它的条件，说明保留哪些原条件，避免重写已有元素。")
    design = _ask(infer, task, context, schema, 352)
    locations = {}
    for step in _items(design,"locations",4):
        _require(type(step) is dict and set(step)=={"line","purpose"} and type(step["line"]) is str)
        tag = step["line"]
        _require(tag in anchors and tag not in locations,"没有找到不同的可改位置。")
        locations[tag] = _chinese(step["purpose"],160)
    criteria = [_chinese(c,240) for c in _items(design,"acceptance",3)]
    _require(len(criteria)==len(set(criteria)))
    guide = "\n".join(f"{tag} {detail}" for tag,detail in locations.items())
    edits = _implement(context,guide,infer,files,locations,paths,anchors,visible,previous,
                       connected=connected,spans=locations_by_line)
    location = dict(path=scene["path"], line=scene["first"], component=scene["component"])
    return dict(selection=dict(selected,action=location),understanding=goal,acceptance=criteria,
                rationale=guide,edits=edits,preflight="clean")
