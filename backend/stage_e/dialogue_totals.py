"""A read-only decimal cross-check of explicitly priced line items, never a financial ledger."""
from decimal import Decimal
from typing import NamedTuple
import re

_PRICE = r"([0-9]{1,10}(?:\.[0-9]{1,2})?)\s*元"
_CAP = re.compile(r"(?:预算|上限|不超过|控制在|最多花|总额)\s*(?:为|是|：|:)?\s*" + _PRICE + r"(?![/／每])")
_ITEM = re.compile(r"([^0-9]{1,24}?)\s*" + _PRICE + "$")
_SKIP = re.compile(r"[每均约从至含按共或减乘折余总×*/~～\-−%]|预算|合计|小计|累计|合起来|加起来|上限|剩下|余额|单价|方案|包括|以内|至少|最多|不超过")
_TOTAL = re.compile(r"(?:以上|本次|预计)?(?:总(?:费用|成本|支出|开支|花费|金额|价|计|额|共|和)|"
                    r"(?:费用|成本|支出|开支|花费|金额)?(?:合计|共计|总计|加起来|合起来))\s*(?:为|是|：|:)?\s*"+_PRICE+r"$")
_SPLIT = re.compile(r"[，,、\n。；;！!?？]")
_GROUPED = re.compile(r"[0-9],[0-9]{3}")
_BILL = re.compile(r"分项|明细|合计|相加|合算|总计|加起来|总共|核对|核算|分配|安排|分摊|清单|怎么花|怎么分|开支|采购单")
_BARE = re.compile(r"[^，,。？?、；;：:\n]{0,12}$")
_SEPARATE = re.compile(r"选|哪[款种家个条]|还是|或者|抑或|替代|套餐|报价|不同方案|方案\s*[一二三四五六七八九十甲乙丙丁A-Za-z0-9]|"
                       r"(?:基础|升级|普通|进阶|简易|定制|经济|高级|标准|专业|豪华|旗舰|精简|经典|入门)[款版型档组]|"
                       r"对比|比较|比价|甲方|乙方|[AB甲乙][款类组案家店]|[两二多23三](?:种|份|套|家|个)(?:报价|方案|选择|建议)|"
                       r"单人|人均|每人预算|每位预算|按人|优惠|减免|折扣|补贴|返现|抵扣|收入|退款|满减|分摊")


def display(n):
    return f"{n:.2f}".rstrip("0").rstrip(".")


# These are literal, closed claims, not guesses about preferences. A question,
# a condition, or a quoted fee is not a promise of free service.
_FEES = {
    "场地":r"场地(?:租赁|租用)?费?|场租|会场费|场馆费",
    "运输":r"运费|运输费?|配送费?|邮费|快递费?",
    "人工":r"人工费?|人力费?|劳务费?",
    "设备":r"设备(?:租赁)?费?",
    "门票":r"门票费?|入场费",
}
_CLOSED = re.compile(r"[,，。；;\n！!]")
_AMBIGUOUS = re.compile(r"如果|假设|假如|要是|万一|是否|若|可能|比如|例如|[“”「」『』‘’\"']"
                        r"|对照|基准|原文|引用|据说|之前|原来|原先|更正|纠正|改[为成]|改口|调整|变更|有误"
                        r"|仅|前提|条件|限[于时定首前]|第一|第二|第[0-9]|首[天日场次月小时]|其余|超出|另[外计收算]|除非|但是|不过")
_DIFFERENT_SCOPE = re.compile(r"另[计算收付列]|另外|不[包含计]|除外|预算外|在外|单独[列算计]|对照|更正")
_NEGATED = re.compile(r"未|不|无|免|去掉|扣|取消|退|删|排除|剔除|避免|节省|省下|原价|原先|错误|误算|错计|[?？]")


def free_terms(question):
    if (not any(w in question for w in ("免","无偿","0元")) or _AMBIGUOUS.search(question)
            or _SEPARATE.search(question) or _DIFFERENT_SCOPE.search(question)):
        return []
    clauses=[s.strip() for s in _CLOSED.split(question)]
    # A second mention can change the terms, even without a word like "更正".
    return [name for name,alts in _FEES.items() if len(re.findall(alts,question)) == 1 and any(
        re.fullmatch(rf"(?:(?:本次|此次|其中|已确定))?(?:(?:{alts})(?:为|已|是)?(?:免费|无偿|0(?:\.00?)?元|全免)|免(?:收)?(?:{alts})|免费(?:提供)?(?:{alts}))",s)
        for s in clauses)]


_SUPPLIED = re.compile(r"(?:本次|此次|已确定)?([一-龥]{1,10}?)(?:已|是|为)?(?:免费|无偿)(?:提供|借用|领取)?")
_UNCLEAR = re.compile(r"不|未|没|无|并非|想|可否|能否|都|再|暂|试|部分")


def supplied_items(question):
    """Only stand-alone clauses in the current turn, never quoted text or guesses.

    Names are extracted user data and may not be appended to trusted instructions.
    """
    if ("免费" not in question and "无偿" not in question) or any(x.search(question) for x in
            (_AMBIGUOUS, _DIFFERENT_SCOPE, _SEPARATE)) or re.search(r"原价|买赠|折扣|抵扣|活动期间|押金|另付|换购",question):
        return []
    result=[]
    for piece in _CLOSED.split(question):
        match=_SUPPLIED.fullmatch(piece.strip())
        if not match or _UNCLEAR.search(match[1]) or question.count(match[1])!=1:
            continue
        name=match[1]
        if not any(re.fullmatch(aliases,name) for aliases in _FEES.values()):
            result.append(name)
    return result[:5]


_COUNTERS = "张|本|份|台|辆|套|桶|人|袋|件|只|组|箱|块|瓶|包|杯|盒|页|枚|次|个"
_ASKED_UNIT = re.compile(r"(?:几|多少)\s*("+_COUNTERS+r")(?=[？?。，,！!；;、\s]|$)")
_SHORT_QUANTITY = re.compile(r"\s*[0-9零〇一二三四五六七八九十百千万两]+\s*("+_COUNTERS+r")\s*[。.!！]?\s*")


def requested_unit(question):
    """Only an unambiguous explicit counting unit, never conversions or quoted instructions."""
    units = _ASKED_UNIT.findall(question)
    if len(units) == 1 and not re.search(r"[「」“”\"《》]|换算|改用|举例|翻译|改写|反问", question):
        return units[0]


def contradictions(question,reply):
    """Keep the original reply visible when an explicit unit or cost conflicts."""
    warnings = []
    unit = requested_unit(question)
    short = _SHORT_QUANTITY.fullmatch(reply)
    if unit and short and short[1] != unit:
        warnings.append(f"你问的是几{unit}，回答用的是“{short[1]}”，请核对单位。")
    for name in supplied_items(question):
        purchase = re.compile(r"(?:购买|买|采购|订购|购置|添置)(?:一[套个批张台只])?"+
                              re.escape(name)+r"(?=$|[：:！! ]|以|来|用于|便于)")
        for piece in _SPLIT.split(reply):
            if (_NEGATED.search(piece) or _AMBIGUOUS.search(piece)
                    or re.search("无需|不用|别|曾|原建议|此前|转述|已经|买过",piece)):
                continue
            if purchase.search(piece.strip()):
                warnings.append(f"你已说明{name}免费。这里又建议购买，请先核对是否还需采购。")
                break
    for name in free_terms(question):
        for piece in _SPLIT.split(reply):
            if _NEGATED.search(piece) or _GROUPED.search(piece):
                continue
            match = re.search(r"(?:"+_FEES[name]+r")\s*(?:预算|支出|费用|为|：|:)?\s*"+_PRICE,piece)
            if match and Decimal(match[1])>0:
                warnings.append(f"你已说明{name}免费。这里列了{match[0]}，请核对。")
                break
    return warnings


_FINAL = re.compile(r"(?:^|[。；;\n])\s*最终(?:方案|分配|安排)\s*[:：]\s*")
_INLINE = re.compile(r"元\s*(?:包含|包括|含)")
_ALLOCATION = re.compile(r"([一-龥]{0,10})预算\s*(?:为|是|：|:)?\s*" + _PRICE +
                         r"[。，,]\s*分项(?:金额)?\s*[:：]\s*([^。；;\n]+?)"
                         r"(?:。\s*([一-龥]{1,8})免费(?:[，,]不计入成本)?)?。?")
_INCLUDED = re.compile(r"(?:([一-龥]{1,8})0(?:\.00?)?元[，,]\s*)?([一-龥]{1,10})" + _PRICE +
                       r"\s*(?:包含|包括|含)(?!税)([^。；;\n]+?)。?")


def _one_list(question, reply, inline):
    # The entire answer must be one allocation against the owner's named cap.
    # A zero/free clause may only echo a term the owner already made explicit.
    match = (_INCLUDED if inline else _ALLOCATION).fullmatch(reply.strip())
    if not match or _AMBIGUOUS.search(question) or _AMBIGUOUS.search(reply):
        return None
    if inline:
        free, subject, amount, items = match.groups()
    else:
        subject, amount, items, free = match.groups()
    cap = _CAP.search(question)
    if (not cap or Decimal(cap[1]) != Decimal(amount) or
            not re.search(r"(?:^|[，,。；;？！\n])\s*"+subject+r"$", question[:cap.start()])):
        return None
    if free and not any(re.fullmatch(_FEES[name],free) and not re.search(_FEES[name],items)
                        for name in free_terms(question)):
        return None
    pieces = re.split(r"[，,、]", items)
    if not 2 <= len(pieces) <= 13:
        return None
    for index, piece in enumerate(pieces):
        if index == len(pieces)-1 and _TOTAL.fullmatch(piece.strip()):
            continue
        item = _ITEM.fullmatch(piece.strip())
        if not item or not re.fullmatch(r"[一-龥]{1,16}",item[1].strip()):
            return None
        label = item[1]
        if (_NEGATED.search(label) or _SKIP.search(label) or
                re.search(r"建议|分别|也可|原有|旧价|替换|意见|主张|提议|认为|列|改至|改到|应为|估计|暂定|另|差额|结算|汇总", label)):
            return None
    return items


# One purchase only. Require a complete question and an explicit answer, so
# neither alternatives nor the lead's comparison of others can become facts.
_DIGIT = "[一二三四五六七八九]"
_TENS = rf"{_DIGIT}十{_DIGIT}?"
_HUNDREDS = rf"[一二两三四五六七八九]百(?:{_TENS}|零{_DIGIT})?"
_THOUSANDS = rf"[一二两三四五六七八九]千(?:{_HUNDREDS}|零(?:{_TENS}|{_DIGIT}))?"
_INTEGER = rf"(?:[0-9]{{1,10}}|{_THOUSANDS}|{_HUNDREDS}|{_TENS}|十{_DIGIT}?|{_DIGIT}|两|零)"
_MONEY = rf"{_INTEGER}(?:元钱?|分钱?)|[0-9]{{1,10}}\.[0-9]{{1,2}}元钱?"
_OWNER = re.compile(r"([一-龥]{0,12}?)(?:共有|现有|有|(?:总预算|预算|总额)[为是:：]?)("+_MONEY+")")
_BUY = r"(?:购买|买|采购|订购|购置)了?"
_PURCHASE_UNITS = _COUNTERS+"|支|枝|双|斤|公斤|千克|米|卷|把|根|条"
_QUANTITY = re.compile(_BUY+rf"({_INTEGER})({_PURCHASE_UNITS})([一-龥]{{0,12}})")
_EACH = re.compile(rf"(?:每({_PURCHASE_UNITS})(?:单价)?|单价)[为是:：]?({_MONEY})|"
                   rf"({_MONEY})[/／]({_PURCHASE_UNITS})")
_INLINE_PURCHASE = re.compile(_BUY+rf"({_INTEGER})({_PURCHASE_UNITS})每({_PURCHASE_UNITS})(?:单价)?[为是:：]?({_MONEY})的([一-龥]{{1,12}}?)(?:后)?")
_ASK_BALANCE = re.compile(r"(?:请问)?(?:还?剩[下余]?|余额|还余)[为是]?(?:多少(?:钱|元钱?|分钱?)?|几元)")
_STYLE = re.compile(r"[?？，,。](?:请|只)?(?:用?(?:一|1)句话(?:回?答|说明)?|(?:给出|列出|写出|列)算式)$")
_NEXT_PURCHASE = re.compile(rf"(?:(?:上回|上次|刚才)(?:列|买)?的([一-龥]{{1,12}}?))?(?:如果)?再买({_INTEGER})({_PURCHASE_UNITS})([一-龥]{{0,12}})")
# Only a single subtraction with a single purchase. Never evaluate arbitrary
# output, strip unrelated numbers, or infer units from another operation.
_CURRENCY = rf"(?:{_INTEGER}|[0-9]{{1,10}}\.[0-9]{{1,2}})"
_EQUATION = re.compile(rf"({_CURRENCY})元?[-−－]([(（]?)"
                       rf"({_INTEGER})({_PURCHASE_UNITS})?[×*]({_CURRENCY})元?"
                       rf"(?:[/／]({_PURCHASE_UNITS}))?([)）]?)[=＝]({_MONEY})")
_UNCERTAIN = re.compile(r"[不未没约估猜或也另再各每免折买赠及和加减退扣含说假]|分别|至少|最多|大概|可能|建议|方案|以上|以下"
                        r"|[零一二两三四五六七八九十百千万]")
_LEFT = re.compile(r"(?:还?剩[余下]?|余额|还余)(?:还有|有)?[为是:：]?("+_MONEY+")")
_SPENT = re.compile(rf"(?:{_BUY}({_INTEGER})({_PURCHASE_UNITS})(?:({_MONEY})的)?([一-龥]{{0,12}}?))?"
                    r"(?:共计?|一共|总共)?(?:花费|花了|花|支出|用去|用掉)了?("+_MONEY+")")
_CN_DIGITS = str.maketrans("零一二三四五六七八九两", "01234567892")


def _amount(token):
    # Grammar above rejects incomplete amounts like 一百二 and fractions of a cent.
    number = token.rstrip("元分钱").translate(_CN_DIGITS)
    if number.isascii():
        value = Decimal(number)
    else:
        value = Decimal(0)
        if number.startswith("十"):
            number = "1"+number
        for unit, scale in (("千",1000),("百",100),("十",10)):
            head, sep, tail = number.partition(unit)
            if sep:
                value += int(head)*scale
                number = tail
        value += int(number or 0)
    return value / 100 if "分" in token else value


class Purchase(NamedTuple):
    subject: str
    item: str
    unit: str
    cap: Decimal
    count: Decimal
    price: Decimal

    def calculation(self):
        return (f"{display(self.cap)} − {display(self.count)} × {display(self.price)} = "
                f"{display(self.cap-self.count*self.price)} 元")


def purchase(question, previous=None):
    if not ("剩" in question or "余额" in question or "还余" in question):
        return None
    if re.search(r"[0-9.]\s+[0-9.]",question):
        return None
    question = "".join(question.split()).rstrip("。！？!?")
    parts = _CLOSED.split(_STYLE.sub("",question).rstrip("？?"))
    if not _ASK_BALANCE.fullmatch(parts[-1]):
        return None
    if len(parts)==2 and previous:
        follow = _NEXT_PURCHASE.fullmatch(parts[0])
        old = purchase(previous) if follow else None
        if (old and follow[3]==old.unit and all(not label or label==old.item for label in (follow[1],follow[4]))
                and _amount(follow[2])>0):
            return old._replace(count=old.count+_amount(follow[2]))
        return None
    if len(parts)==3 and (inline := _INLINE_PURCHASE.fullmatch(parts[1])):
        parts[1:2] = ["买"+inline[1]+inline[2]+inline[5], "每"+inline[3]+inline[4]]
    if len(parts)!=4 or any(p.search(question) for p in (_AMBIGUOUS, _SEPARATE, _DIFFERENT_SCOPE)):
        return None
    parts[2] = parts[2].removesuffix("后")
    start = _OWNER.fullmatch(parts[0])
    buy, each = _QUANTITY.fullmatch(parts[1]), _EACH.fullmatch(parts[2])
    if not buy:
        buy, each = _QUANTITY.fullmatch(parts[2]), _EACH.fullmatch(parts[1])
    if not start or not buy or not each or (each[1] or each[4]) not in (None,buy[2]):
        return None
    subject, item = start[1], buy[3]
    unit_price = each[2] or each[3]
    if _UNCERTAIN.search(subject+item) or "元" not in start[2]+unit_price:
        return None
    cap, count, price = _amount(start[2]), _amount(buy[1]), _amount(unit_price)
    if min(cap,count,price)<=0:
        return None
    return Purchase(subject, item, buy[2], cap, count, price)


def price_equation(line):
    if re.search(r"[0-9.]\s+[0-9.]",line):
        return None
    statement = "".join(line.split()).removesuffix("。")
    statement = re.sub(r"^(?:余额)?算式(?:为|是|[：:])","",statement)
    expr = _EQUATION.fullmatch(statement)
    if (not expr or (expr[2],expr[7]) not in (("", ""), ("(", ")"), ("（","）"))
            or (expr[4] and expr[6] and expr[4]!=expr[6])):
        return None
    return (_amount(expr[1]),_amount(expr[3]),_amount(expr[5]),expr[4] or expr[6],_amount(expr[8]))


def _balance(order, reply):
    if re.search(r"[0-9.]\s+[0-9.]", reply):
        return None
    subject, item, unit, cap, count, price = order
    answers = _CLOSED.split("".join(reply.split()).removesuffix("。"))
    if len(answers)==3:
        # A full restatement is allowed only when every input, the item and
        # the requested unit still match this exact purchase.
        if purchase("，".join(answers[:2])+"，还剩多少钱？") != order:
            return None
        answers = answers[2:]
    if len(answers)==2:
        # Accept a single restatement of this purchase only, never another
        # member's estimate, an additional expense or a different quantity.
        spent = _SPENT.fullmatch(answers[0].removeprefix(subject))
        if (not spent or _amount(spent[5])!=count*price or
                spent[1] and (_amount(spent[1])!=count or spent[2]!=unit or spent[4]!=item) or
                spent[3] and _amount(spent[3])!=price):
            return None
    elif len(answers)!=1:
        return None
    left = _LEFT.fullmatch(answers[-1].removeprefix(subject))
    if left:
        stated = _amount(left[1])
    elif len(answers)==1 and re.fullmatch(_MONEY,answers[0]):
        stated = _amount(answers[0])
    elif len(answers)==1 and (expr := price_equation(answers[0])):
        if expr[3] not in (None,unit) or expr[:3] != (cap,count,price):
            return None
        stated = expr[4]
    else:
        return None
    balance = cap-count*price
    calculation = order.calculation()
    note = f"按提问复算，余额为 {display(balance)} 元，"
    note += "与回复一致。" if stated==balance else f"与回复写的 {display(stated)} 元不同。"
    return dict(scope="balance", calculation=calculation, note=note, attention=stated!=balance)


_BUFFER = re.compile("机动金|备用金|应急金|备用费|预留金|预备金")
_REQUEST = re.compile(r"(?:请)?(?:(?:如何|怎么)(?:安排|分配|分|花)|(?:给出?|列出?|说明|提供)(?:预算)?"
                      r"(?:分项(?:金额|清单|明细)?|明细|清单)|(?:控制在|不超过)?[0-9]{1,4}字(?:以内|内)?)")
_LIMIT_LINE = re.compile(r"[一-龥]{0,10}预算\s*(?:为|是|：|:)?\s*"+_PRICE)
_ATTENDANCE = re.compile(r"[一-龥]{0,16}(?:参加人数|有|预计)\d{1,6}人")
_FIXED_RESERVE = re.compile(rf"(?:请)?(?:预留|留出|留)(?:一笔)?({_BUFFER.pattern})\s*"+_PRICE)
_LOCK = re.compile(rf"(?:(?:{_BUFFER.pattern})?不得调整|不得调整(?:{_BUFFER.pattern})?)")
_INCLUDED_FEE = re.compile(r"(?:其他支出|费用|开支)(?:中)?(?:含|包含|包括)([一-龥]{1,6})\s*"+_PRICE)


def _requirements(question):
    """Keep an owner's exact amounts separate from the single budget cap."""
    fixed = {}
    constraints = False
    remaining = []
    for clause in _SPLIT.split(question):
        piece = clause.strip()
        match = _FIXED_RESERVE.fullmatch(piece) or _INCLUDED_FEE.fullmatch(piece)
        if match and not re.search(re.escape(piece)+r"\s*[?？]",question):
            if match[1] in fixed or _SKIP.search(match[1]):
                return question, {}, True
            fixed[match[1]] = Decimal(match[2])
            constraints = True
        elif _LOCK.fullmatch(piece):
            constraints = True
        else:
            remaining.append(piece)
    if not constraints:
        return question, {}, False
    rest = "，".join(remaining)
    if _AMBIGUOUS.search(rest) or _DIFFERENT_SCOPE.search(rest):
        return question, {}, True
    return rest, fixed, True


def _allowance(question, items, cap, total):
    """Only restate the arithmetic of one unconstrained, expressly requested reserve."""
    names = _BUFFER.findall(question)
    if len(names)!=1:
        return None
    name = names[0]
    if re.search(name+r"\s*[?？]",question):
        return None
    requested = False
    for piece in _SPLIT.split(question):
        piece = piece.strip()
        if re.fullmatch(r"(?:请)?(?:留出|预留|留)(?:一笔)?"+name,piece):
            requested = True
        elif free_terms(piece):
            for term in free_terms(piece):
                if term not in free_terms(question) or any(re.search(_FEES[term],key) for key in items):
                    return None
        elif piece and not (_REQUEST.fullmatch(piece) or _LIMIT_LINE.fullmatch(piece)
                            or _ATTENDANCE.fullmatch(piece)):
            # Other clauses may constrain priorities, costs or the reserve.
            return None
    if not requested or name not in items or sum(bool(_BUFFER.search(key)) for key in items)!=1:
        return None
    fixed = total-items[name]
    available = cap-fixed
    if not 0<available<items[name]:
        return None
    return (f"其余分项合计 {display(fixed)} 元。若只调整{name}，可从 {display(items[name])} 元"
            f"改为 {display(available)} 元，合计 {display(cap)} 元。")


def cross_check(question, reply, *, synthesis=False, previous=None):
    if order := purchase(question, previous):
        balance = _balance(order, reply)
        if balance is not None:
            return balance
    # Scope qualifications apply to the whole answer, also before the lead's
    # final list. A separately funded reserve is not part of the same cap.
    # A specified reserve is an item within the cap. Removing it from the
    # cap search must not discard the obligation to check the exact amount.
    question, fixed, restricted = _requirements(question)
    inline = not synthesis and bool(_INLINE.search(reply))
    explicit = synthesis and bool(_FINAL.search(reply))
    if inline or (synthesis and not explicit):
        reply = _one_list(question, reply, inline)
        if not reply:
            return None
    if _DIFFERENT_SCOPE.search(question) or _DIFFERENT_SCOPE.search(reply):
        return None
    if explicit:
        # Never sum different proposals, or a comparison and its conclusion.
        # Accept only one explicit closing list. All other lead prose stays unpriced.
        end = _FINAL.split(reply)
        if len(end) != 2:
            return None
        reply = end[1].strip().removesuffix("。")
        if (re.search(r"方案|建议|比如|分别|也可|若|如果|原有|旧价|替换|[「」“”]",reply)
                or any(not _ITEM.fullmatch(piece.strip()) for piece in _SPLIT.split(reply))):
            return None
    # Competing estimates or an old and a new price are not separate expenses.
    # Apply this to the selected list, not the comparison before a final list.
    if (reply.count("建议") >= 2
            or re.search(r"估算|测算|估价|原[定价为先来]|现[定价为]|初定|拟定|改定|修订|现行|调整[到为至]|改[为成至到]", reply)):
        return None
    limits = _CAP.findall(question)
    if (len(limits) != 1 or _GROUPED.search(reply) or question.count("元") != 1 or
            _SEPARATE.search(question) or _SEPARATE.search(reply)):
        return None
    # Only an apparent single budget allocation. A recommendation request
    # may list unrelated choices without using a specific comparison word.
    cap_match = _CAP.search(question)
    if (not _BILL.search(question) and
        (question[cap_match.end():].strip("。！？?!. ") or not _BARE.fullmatch(question[:cap_match.start()]))):
        return None
    if re.search(r"款|其中一|推荐[一二两三四五六七八九十\d]",question+reply):
        return None
    cap = Decimal(limits[0])
    items = {}
    extra = False
    stated = None
    # In "预算300元，含宣传单50元、横幅20元、…", the first price is
    # another line item. Never peel 含 off a nested cost or a tax-inclusive price.
    list_start = re.match(r"^[^0-9，,。；;、\n]{0,16}预算\s*(?:为|是|：|:)?\s*"+_PRICE+
                          r"[，,]\s*(?:包含|包括|含)(?!税)(?=[^0-9，,。；;、\n]{1,18}"+_PRICE+r"、)",reply)
    if list_start and Decimal(list_start[1])==cap:
        reply=reply[list_start.end():]
    for chunk in _SPLIT.split(reply):
        if "元" not in chunk:
            continue
        total_line = _TOTAL.fullmatch(chunk.strip())
        if total_line:
            if stated is not None:
                return None
            stated = Decimal(total_line[1])
            continue
        if _CAP.search(chunk) and chunk.count("元") == 1:
            continue
        piece = re.sub(r"^\s*[-•*]?\s*(?:[0-9]+[.、)]\s*)?", "", chunk)
        prefix, _, label = piece.replace("：",":").rpartition(":")
        if prefix and label and not label.strip()[:1].isdigit():
            piece = label
        piece = piece.strip()
        reserve = re.fullmatch(r"(?:预留|留出|留)"+_PRICE+r"(?:作为|作)?(?:机动金?|备用金?|应急金?)",piece)
        if reserve:
            label = re.search(r"(?:机动|备用|应急)金?",piece)[0]
            piece = label+reserve[1]+"元"
        match = _ITEM.fullmatch(piece)
        if not match or _SKIP.search(match[1]) or not re.search(r"[一-龥A-Za-z]",match[1]):
            if synthesis:
                return None
            extra = True
            continue
        item_label = match[1].strip()
        if item_label in items:
            return None
        items[item_label] = Decimal(match[2])
    amounts = items.values()
    if not 2 <= len(amounts) <= 12:
        return None
    total = sum(amounts)
    expression = " + ".join(map(display, amounts)) + " = " + display(total) + " 元"
    if inline and total < cap:
        result = f"已列分项相加为 {display(total)} 元，请核对是否列全及其余金额的用途。"
    elif extra:
        result = "另有金额未相加，请核对范围和重复项。"
    elif total > cap:
        result = f"分项相加超出 {display(cap)} 元预算 {display(total-cap)} 元。"
    elif total < cap:
        result = f"分项相加比 {display(cap)} 元预算少 {display(cap-total)} 元。"
    else:
        result = f"分项之和与 {display(cap)} 元预算相同。"
    mismatch = not extra and stated is not None and stated!=total
    if mismatch:
        result = f"列出的分项合计 {display(total)} 元，与回复写的 {display(stated)} 元不同。"+result
    for name, required in fixed.items():
        if items.get(name) != required:
            observed = f"列为 {display(items[name])} 元" if name in items else "未找到同名分项"
            result += f"你指定的{name}为 {display(required)} 元，回复中{observed}，请核对。"
            mismatch = True
    report = dict(calculation=expression, note=result,
                  attention=extra or mismatch or total>cap or ((synthesis or inline) and total!=cap),
                  **({"scope":"final"} if synthesis else {}))
    # A closing list following several competing suggestions is not sufficient
    # to infer an adjustable amount. Use only a single, completely parsed budget.
    if synthesis and not explicit and not restricted and not mismatch and total>cap:
        proposal = _allowance(question,items,cap,total)
        if proposal:
            report["proposal"] = proposal
    return report
