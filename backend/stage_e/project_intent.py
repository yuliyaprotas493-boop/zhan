"""Bounded, read-only paraphrase preview for the default local inventory order."""
import re
from batch2_protocol import Refusal, digest

OBJECTIVE = "生成项目文件校验清单"
_INVENTORY = re.compile(
    r"(?:请)?(?:帮我|给我|为我)?(?:生成|制作|列出|整理|做)(?:一份|个)?"
    r"(?:当前|这个|本)?项目(?:的|里所有|中所有)?文件(?:的)?(?:SHA-?256|校验值|校验)(?:清单|列表)[。！!]?",
    re.IGNORECASE)


DUPLICATES = "查找内容相同的文件"
HANDOVER = "交接前查重并生成校验清单"
COSTS = "按预算比较方案总成本"
_COST_QUERY = re.compile(
    r"(?:请)?(?:帮我|给我|为我)?(?:按预算)?(?:"
    r"(?:比较|对比|核对|算算|比较一下|算一下)(?:这些|这几种|这几个|各)?方案的?总成本|"
    r"(?:看看|比较一下)?(?:这几种|这些|这几个)方案(?:中|里)?(?:哪种|哪个|哪个方案)(?:最|更)?省钱)[。！!？?]?"
)
_HANDOVER_QUERY = re.compile(
    r"(?:请)?(?:帮我|给我|为我)?(?:交接前查重并生成校验清单|核对交接资料|"
    r"(?:检查|核对)(?:一下)?(?:这些|这批|项目)文件[，,]?准备交接|"
    r"(?:准备交接|交接前)[，,]?(?:请)?(?:帮我)?(?:检查|核对)(?:一下)?(?:这些|这批|项目)文件)[。！!]?"
)
_REQUEST = r"(?:请)?(?:帮我|帮忙|给我|为我|替我)?"
_DUPLICATE_QUERY = re.compile(
    _REQUEST + r"(?:"
    r"(?:查找|找出|找找|找一下|看看|列出|检查)"
    r"(?:这些文件里|项目里|项目中)?(?:哪些文件(?:内容相同|重复了?|是重复的)|(?:内容相同|重复)的?文件)"
    r"|(?:把|将)(?:内容相同|重复)的?文件(?:找出来|列出来|指出来)"
    r"|(?:只|只要)?(?:(?:给|对)?(?:这些|这批|项目)?文件(?:做|进行)?)?(?:按内容)?查重(?:一下)?)"
    r"(?:吧)?[。！!]?")

# The whole question and every trailing clause must be accounted for. A
# number specifies the whole approved batch, never a choice of N files.
_SAME_FILES = re.compile(
    _REQUEST + r"(?:看看|查查|检查一下|找找|告诉我|列出)?"
    r"(?:(?:这些|这批|这几[份个]|这(?P<count>[0-9一二三四五六七八九十两]{1,3})[份个]|项目里的?)?文件"
    r"(?:里面?|中|当中)?[，,]?(?:有没有|有|哪些是?|哪几个是?|哪几份是?)"
    r"(?:内容)?(?:完全一样|一模一样|完全相同|相同|重复)(?:的文件|的|了)?(?:吗|呢)?"
    r"|哪些文件(?:的)?内容(?:完全一样|一模一样|完全相同|相同|重复|一样)(?:了|呢)?"
    r"|(?:这些文件里|项目里|项目中)?有没有(?:重复|内容(?:相同|一样|完全一样|一模一样))的?文件(?:呢|啊)?)")
_READ_ONLY = re.compile(
    r"(?:请)?(?:(?:只要|只)?(?:给我|帮我)?(?:指出来|列出来|告诉我|列一下)(?:就行了?|即可|就好)?"
    r"|(?:别|不|不要|不用|不允许)(?:删除?|删掉|改动|修改)(?:任何|这些|原)?(?:文件|原件)?)")


def _same_files(text, count):
    parts = re.split(r"[。？！!?，,；;]", text.rstrip("。！!？?"))
    if len(parts) > 4:
        return False
    while len(parts) > 1 and _READ_ONLY.fullmatch(parts[-1].strip(" ")):
        parts.pop()
    query = "，".join(p.strip(" ") for p in parts)
    if _DUPLICATE_QUERY.fullmatch(query):
        return True
    match = _SAME_FILES.fullmatch(query)
    if not match:
        return False
    stated = match["count"]
    if not stated:
        return True
    if type(count) is not int or not 1 <= count <= 99:
        return False
    tens, units = divmod(count, 10)
    digits = ["", *"一二三四五六七八九"]
    prefix = "" if not tens else ("十" if tens == 1 else digits[tens] + "十")
    return stated in (str(count), prefix + digits[units]) or (count == 2 and stated == "两")


def match_objective(host, text):
    """Match only the local project's vocabulary. No plan, grant or dispatch."""
    if not isinstance(text, str) or len(text) > 100:
        return None
    assigned = getattr(host, "mandated_objective", None)
    if assigned and text != assigned and not (
            assigned == DUPLICATES and getattr(host, "review_questions", False) is True):
        return None
    if _COST_QUERY.fullmatch(text) and COSTS in getattr(host, "approved_options", {}):
        objective = COSTS
    elif _HANDOVER_QUERY.fullmatch(text) and HANDOVER in getattr(host, "approved_options", {}):
        objective = HANDOVER
    elif (DUPLICATES in getattr(host, "approved_options", {})
          and _same_files(text, getattr(host, "inventory_count", None))):
        objective = DUPLICATES
    elif _INVENTORY.fullmatch(text) and getattr(host, "approved_objective", None) == OBJECTIVE:
        objective = OBJECTIVE
    else:
        return None
    return objective if not assigned or assigned == objective else None


def preview(host, text):
    objective = match_objective(host, text)
    if objective is None:
        raise Refusal("UNSUPPORTED_INTENT")
    ref = host.plan_for_text(host.scope.copy(), objective)
    plan = host.plan(ref)
    if (plan["objective"] != objective or not plan.get("inventory") or "jobs" in plan
            or (objective == DUPLICATES and not _same_files(text, len(plan["inventory"])))
            or plan.get("report") != {DUPLICATES: "duplicates", HANDOVER: "handover",
                                      COSTS: "costs", OBJECTIVE: None}[objective]):
        raise Refusal("WRONG_ORDER")
    binding = digest(["inventory-preview-v1", host.scope, ref, plan, text])
    auto = hasattr(host, "auto_flow") and getattr(host, "confirm_plan", True) is False
    return dict(objective=objective, files=len(plan["inventory"]), confirmation=binding,
                autoStart=auto), ref


def confirm(host, body):
    summary, ref = preview(host, body["text"])
    if body["confirmation"] != summary["confirmation"]:
        raise Refusal("CHANGED_INTENT")
    return host._submit_plan(ref, host.plan(ref), body["requestId"], original=body["text"])
