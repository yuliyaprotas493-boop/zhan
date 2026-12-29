"""Require a traceable choice to discard unsaved changes. No saves or new destinations."""
import re
from .action_author import _pick
from .guided_author import _validate
from .line_author import _apply, _chinese
from .local_author import RepeatedBehavior, _STR, _require

_ASK = "有未保存的修改时，先让使用者决定是否放弃"
_CHANGE = "每次退出自动保存或直接清空"
_ELSE = "要改的不是放弃修改这件事"


def plan(wish,files,infer,feedback,targets,previous):
    _require(len(targets)==1,"没有找到唯一入口。")
    row, = targets
    opener, action = row["opener"], row["action"]
    brief = f"用户原话 {wish}\n入口 {opener}\n已有的离开操作 {action}\n"
    if feedback:
        brief += f"独审退回 {feedback}\n"
    response = _pick(infer,"先概括用户在编辑期间的操作与希望看到的结果。"
                     "按用户希望怎样处理尚未保存的修改选择，未要求改动离开操作时选 C。",
                     brief,"operation",(_ASK,_CHANGE,_ELSE),144,understanding=_STR)
    _require(response["operation"]==_ASK, "没有核实到离开前需确认放弃修改的要求。")
    goal = _chinese(response["understanding"],256)
    path, line = row["path"],row["line"]
    raw = files[path]
    _require(not set("\u2028\u2029").intersection(raw))
    lines = raw.split("\n")
    original = lines[line-1]+("\n" if line<len(lines) else "")
    handler = row["callback"]
    needle = "onClick={"+handler+"}"
    _require(original.count(needle)==1 and raw.count(original)==1 and re.fullmatch(r"[\w$]+",handler))
    space = re.match(r"[ \t]*",original)[0]+"  "
    guard = f'({row["guard"]}) && ({row["dirty"]})'
    replacement = ("onClick={() => {\n"+space+"  if ("+guard
                   +' && !window.confirm("还有未保存的修改，确定放弃吗？")) return;\n'
                   +space+"  "+handler+"();\n"+space+"}}")
    paths = dict(enumerate(sorted(files),1))
    pos = next(i for i,p in paths.items() if path==p), line
    body = original.replace(needle,replacement)
    edits = _apply(dict(edits=[dict(line="button",action="replace",code=body)]),
                   files,paths,{"button":pos},{pos:original})
    if previous is not None and edits==previous["edits"]:
        raise RepeatedBehavior("这次改动和退回版相同。")
    _require(_validate(edits,files)=="clean", "未完成表单修改语法预检。")
    criteria = [f"从「{opener}」进入并改动内容，按「{action}」后可选择继续填写，原输入和选择仍在。",
                "确认放弃时退出，不触发提交。未改动时不要求再次确认。",
                "选择继续填写后仍可正常提交，其他编辑入口及既有禁用条件不变。"]
    reason = "只在该入口调用原离开操作前检查本次改动。未确认放弃时不离开或写入。"
    return dict(understanding=goal, selection=dict(operation=_ASK,subject=opener,understanding=goal,
                discard={k:row[k] for k in ("path","component","line","action")}),
                rationale=reason, acceptance=criteria, edits=edits, preflight="clean")
