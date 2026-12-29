"""Narrow a shared model's question by the permanent member's remit, not its display name."""
import re

from .roster import bot_id

# Questions, not answers. These scopes confer no execution rights or sign-off.
SPECIALTIES = {bot_id(key):question for key,question in {
    "muse":"只判断哪件事最值得先做，比较取舍后给出一项决定建议。",
    "taizi":"只从当事人沟通的角度，给一句能问清真实需求的具体问法。",
    "zhongshu-1":"只判断方向和长远收益，指出最值得验证的一个关键假设。",
    "zhongshu-2":"只安排先后顺序和依赖。明确第一步和下一个节点的条件。",
    "menxia":"只提反例或容易遗漏的风险，给出能证伪当前设想的具体检查。",
    "shangshu":"只考虑谁在何时负责哪件事，给一句可操作的人员调度建议。",
    "libu-li":"只考虑所需能力和人员缺口，给一项选人或培养建议。",
    "hubu":"只核对成本和资源上限，列金额时逐项相加，给出可负担的分配建议。",
    "libu-li2":"只解决怎样向读者表达。直接写一句能对外使用的文案，别给运营策略。",
    "bingbu-1":"只解决怎样验证需求。给出一个低成本的实地调查动作，明确要观察什么。",
    "bingbu-2":"只解决怎样对照验证。给出一个可复现的小实验和判断指标。",
    "xingbu":"只考虑规则、责任和争议风险，指出需要提前写清的一条约定。",
    "gongbu-1":"只考虑第一次接触的使用者如何操作，指出最容易卡住的一步和改法。",
    "gongbu-2":"只考虑落地和维护，给出可逆的实施或故障恢复步骤。",
}.items()}
LEAD = "分别核对各方意见，直接指出分歧或错误，给出自己的建议和下一步。相同意见只说一次。"
LIMIT = re.compile(r"(?:不[得能]?超(?:过)?|至多|限|最多)\s*([1-9][0-9]{0,2})\s*个?字(?!节|符)|"
                   r"(?<![0-9.])([1-9][0-9]{0,2})\s*个?字以内")


def length_limit(text):
    # A per-line, per-option or quoted requirement is not a whole-answer cap.
    if re.search(r"每[行段句条项个份种款人组类篇页首]|(?:各(?:写|提|给)?|[写起列给提])[两二三四五六七八九2-9]"
                 r"|[「“\"].{0,48}字|标题.{0,6}字|(?:提炼|修改|编辑|处理|原文|文件|输入).{0,5}字"
                 r"|(?:再|另|并|还要)(?:解释|分析|举例|展开|说明|写|列出)",text):
        return None
    matches = LIMIT.findall(text)
    return int("".join(matches[0])) if len(matches) == 1 else None


def follow_up(question, replies):
    """Read-only hints. Never change replies, rerun a job or allocate credit."""
    seen = {}
    limit = length_limit(question)
    for item in replies:
        if item["state"] != "answered":
            continue
        content = item["text"]
        key = "".join(content.split())
        if key in seen:
            item["sameAs"] = seen[key]
        else:
            seen[key] = item["name"].split("（")[0]
        if limit and len(key) > limit:
            item["overLength"] = f"按非空白字符计 {len(key)} 字，超过要求的 {limit} 字。"
