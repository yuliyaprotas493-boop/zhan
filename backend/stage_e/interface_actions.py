"""Offer only behavior already supported by verified source bindings.

Words retrieve candidates. The decision seat checks the user's intended outcome.
The compiler, not a model answer, supplies the handler, state or collection.
"""
import re

from . import back_link, choice_state, group_summary, ts_preflight
from .action_author import _pick
from .button_author import _SKIP
from .guided_author import _revised, _validate
from .interaction_map import _words
from .line_author import _chinese
from .local_author import RepeatedBehavior, _require, _STR
from .scope_guard import check


# Match categories, never a project, file, label or fixed request.
_CATALOG = (
    (choice_state, r"读屏|朗读|听出|语音读|屏幕阅读|无障碍|辅助阅读|screen\s*reader", "向读屏软件报告现有选中项"),
    (group_summary, r"多少|有几|几[个条份件项本种张]|数量|计数|总数|数一数|自己数|统计|count\b", "给各组标题标上这组实际显示的数量"),
    (back_link, r"返回|回[到去来]|退[回出]|上(?:一|个)页|刚才那页|怎么[出来关]|回原|go back", "增加能点的返回按钮，沿用现有退出手势的行为"),
)


def options(wish,files):
    # Consider all sites before limiting the menu. A duplicate display name
    # must never be resolved simply by taking the first source occurrence.
    cues = _words(wish)
    options = {}
    for module, pattern, effect in _CATALOG:
        if not re.search(pattern,wish,re.I):
            continue
        for row in module.inventory(files):
            labels = [row["label"],*row.get("options",())]
            words = [name for name in labels if name in wish or _words(name) & cues]
            if not words:
                continue
            title = f"在「{row['label']}」{effect}"
            _require(title not in options and len(options)<8, "操作对象有歧义，无法确定改哪一处。")
            options[title] = module,row
    return options


def criteria(module,r):
    if module is choice_state:
        return ("在按钮上复用决定高亮的同一个条件，保留已有点击和保存逻辑。",
                ["逐项读时只有当前项报告已选中。","切换其他项后，旧项取消选中，新项同时可见和可听。"])
    if module is group_summary:
        return ("直接数正在显示的那组条目。组名和数字一起变化，不另存一份统计。",
                ["每个非空分组的标题都显示对应条目数。","条目移组后两边的数字一起变化，原条目仍可打开。"])
    return ("让用户能点到已有的退出动作，保留原手势，不发送输入内容。",
            ["在当前页面能看见返回入口，点一次回到进入前的页面。","输入内容不会因返回而被发送，原有手势仍有效。"])


def propose(wish, files, infer, feedback, previous, *, bindings=False, direct=False, programs=False, layout=False,
            appearance=False, navigation=False):
    with ts_preflight.inspection_scope():
        items = options(wish,files)
        if bindings:
            from . import ui_bindings
            for title, row in ui_bindings.options(wish,files,direct=direct).items():
                _require(title not in items and len(items)<8, "没有唯一可核对的操作。")
                items[title] = ui_bindings,row
        if programs:
            from . import ui_program
            for title, row in ui_program.options(wish, files, layout=layout, appearance=appearance,
                                                 navigation=navigation).items():
                _require(title not in items and len(items)<18, "没有唯一可核对的操作。")
                items[title] = ui_program,row
        if not items:
            return None
        brief = "用户原话 "+wish+("\n独审意见 "+feedback if feedback else "")
        task = ("先用一句中文说清用户操作后想看到或听到的结果，再选满足它的改动。"
                "只改变用户明确想改变的部分，不把被否定的目标当成指令。"
                "如果要求相反、没有合适的选项或仅提问而未要求改动，选 X。")
        decision = _pick(infer,task,brief,"operation",list(items),176,understanding=_STR)
        intent = _chinese(decision["understanding"],256)
        op = decision["operation"]
        _require(op!=_SKIP and op in items, "不能确认这项改动符合你的要求。")
        module,row = items[op]
        edits = module.compose(files,row)
        if previous is not None and edits==previous["edits"]:
            raise RepeatedBehavior("没有产生与退回版本不同的功能。")
        _require(_validate(edits,files)=="clean","改动未通过本机语法检查。")
        revised = _revised(edits,files)
        check({path:files[path] for path in revised},revised)
        if (bindings and module is ui_bindings) or (programs and module is ui_program):
            why, acceptance = module.criteria(row)
        else:
            why, acceptance = criteria(module,row)
        place = dict(path=row["path"],line=row["first"],component=row["component"])
        selection = dict(operation=op,action=place,subject=row["label"],understanding=intent)
        return dict(selection=selection,understanding=intent,rationale=why,acceptance=acceptance,
                    edits=edits,preflight="clean")
