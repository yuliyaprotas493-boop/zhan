"""Current owner-only reading aids. Never amend or reinterpret a historical channel receipt.

Offsets index Unicode code points of the exact, digest-bound text. Return only controlled labels,
counts and ranges, not a second copy of the owner's input or output.
"""
from bisect import bisect_left
from datetime import date
from fractions import Fraction
from hashlib import sha256
import re

from .dialogue_math import _CLAIM, _NORMAL, _PART, _expression, discrepancies
from .dialogue_roles import length_limit, LIMIT

_NUM = r"(?:[1-9][0-9]?|[一二两三四五六七八九十])"
_ITEMS = re.compile(rf"(?m)^[ \t]*(?:第({_NUM})步|[（(]({_NUM})[)）]|({_NUM})(?:[、)）]|[.](?![0-9]))|[-*•][ \t]+)")
_COUNT = re.compile(rf"(?:列出?|分成|分为|写出|给出)\s*({_NUM})\s*(步|条|点|项)")
_DATE = re.compile(r"(?<!\d)(\d{4})年(\d{1,2})月(\d{1,2})日")
_DAY = re.compile(r"(?:周|星期|礼拜)[一二三四五六日天]|(?<!\d)\d{1,2}月\d{1,2}日")
_CLOCK = re.compile(r"(?<!\d)(?:(上午|下午|晚上|中午|早上)\s*)?"
                    r"(?:([0-9]{1,2})(?:[:：]([0-9]{2})(?!\d)|[点时](?:([0-9]{1,2})分|半)?)"
                    r"|[零〇一二两三四五六七八九十]{1,3}点(?:半|[一二三四五六七八九十]{1,3}分)?)(?!建议|风险|意见|要求|内容|说明|计划|事项|原因)")
_PLACE = re.compile(r"(?:在|地点[为：:]?)\s*([\w·]{1,23}?(?:室|厅|馆|中心|广场|公园|学校|书屋|教室|礼堂|书店))"
                    r"(?=集合|举行|举办|见面|参加|开展|进行|开会|办|见|[，。,、！\n\s]|$)")
_BRING = re.compile(r"(?:每人|请|提醒|记得)(?:自备|携带|带来|带上|带)(?:[一二两三四五六七八九十0-9]+[本份台件张支套个])?"
                    r"([一-龥]{2,10})(?=[，。,、！\n\s]|$)")
_QUOTE = re.compile(r"(?:保留|必须包含|原样写出|照写|写上)[：: ]*[“「]([^”」\n]{1,48})[”」]")
_VALUE = re.compile(r"(?<![0-9.])([0-9]{1,10}(?:\.[0-9]{1,2})?)\s*(?:元|本|份|张|个|人|件|套|台|次|小时)")
_SLOT = re.compile(r"\bTODO\b|待(?:补充|填写|确认|确定|定)|\{\{[^{}\n]{0,48}\}\}|"
                   r"[【\[](?:时间|日期|地点|姓名|负责人|待填|请填[^\n】\]]{0,24})[】\]]",re.I)


def _number(token):
    if not token:
        return None
    return int(token) if token.isdigit() else "一二三四五六七八九十".index(token.replace("两","二"))+1


class Text:
    def __init__(self, question, output):
        self.src = {"input":question,"output":output}
        self.breaks = {k:[m.start() for m in re.finditer("\n",s)] for k,s in self.src.items()}
        self.lines = [m for m in re.finditer(r"[^\r\n]+",output) if m[0].strip()]
        self.items = list(_ITEMS.finditer(output))

    def mark(self,label,span,source="output",attention=False):
        start,end = span
        return dict(label=label,source=source,line=1+bisect_left(self.breaks[source],start),
                    start=start,end=min(start+96,end),attention=attention)


def _facts(summary, marks):
    # Keep a bounded set of references, giving the earliest exceptions priority.
    marks.sort(key=lambda m:not m["attention"])
    return dict(summary=summary,marks=marks[:12])


def _main(text,kind):
    request,output = text.src["input"],text.src["output"]
    chars = [i for i,c in enumerate(output) if not c.isspace()]
    marks = []
    summary = f"原稿 {len(chars)} 个非空白字符"
    # An attendee bringing a book is not a per-author writing limit. Keep every
    # other guard in the shared length parser, including per-section limits.
    scope = re.sub(r"(提醒|请)每人(?=带|携带|自备)",r"\1",request) if kind=="document" else request
    if limit:=length_limit(scope):
        marks.append(text.mark("原话字数上限",LIMIT.search(request).span(),"input"))
        excess = len(chars)-limit
        summary += f"，上限 {limit} 字"
        if excess>0:
            summary += f"，超过 {excess} 字"
            marks.append(text.mark("超出部分起点",(chars[limit],chars[limit]+1),attention=True))
    counts = list(_COUNT.finditer(request))
    if (kind in ("plan","risk_report") and len(counts)==1 and not
            re.search(r"每个|每项|每类|分别|至少|最多|不超|不少于|或|任选|不用列|不要列|无需列|"
                      r"[至到／/～~]\s*[一二两三四五六七八九十0-9]|[“「].{0,48}(?:步|条|项|点)",request)):
        target = _number(counts[0][1])
        marks.append(text.mark("原话分条要求",counts[0].span(),"input",len(text.items)!=target))
        summary += f"，要求 {target} {counts[0][2]}，按行首识别 {len(text.items)} 项"
    if chars:
        marks.append(text.mark("原稿末字",(chars[-1],chars[-1]+1)))
    return _facts(summary, marks)


def _research(text):
    question,output = text.src["input"],text.src["output"]
    marks, seen, found = [],set(),0
    for label,pattern,group in (("日期",_DAY,0),("时刻",_CLOCK,0),("地点",_PLACE,1),
                                ("携带物",_BRING,1),("指定文字",_QUOTE,1),("数值",_VALUE,1)):
        for original in pattern.finditer(question):
            needle = original[group]
            if (label,needle) in seen or len(seen)>=6:
                continue
            seen.add((label,needle))
            exact = re.escape(needle)
            if label=="数值":
                exact = r"(?<![0-9.])"+exact+r"(?![0-9]|[.]\d)"
            match = re.search(exact,output)
            marks.append(text.mark("原话"+label+("，请核对改写" if not match else ""),
                                   original.span(group),"input",not match))
            if match:
                found += 1
                marks.append(text.mark("原稿同文"+label,match.span()))
    return _facts(f"原话取 {len(seen)} 处要点，稿中逐字找到 {found} 处，改写需另核"
                  if seen else "未提取到明确日期、时刻、地点、指定文字或带单位的数值",marks)


def _exact(line):
    claim = _CLAIM.fullmatch(line.strip().translate(_NORMAL))
    if not claim:
        return False
    parts = _PART.findall(claim[1])
    try:
        return (3<=len(parts)<=31 and "".join(parts)=="".join(claim[1].split())
                and _expression(parts)==Fraction(claim[2]))
    except (IndexError,ValueError,ZeroDivisionError):
        return False


def _kernel(text):
    output = text.src["output"]
    marks, equations, stamps, paired, alerts = [],0,0,0,0
    for line in text.lines:
        if len(line[0])>220 or not ("=" in line[0] or "＝" in line[0]):
            continue
        if _exact(line[0]):
            equations += 1
            marks.append(text.mark("等式两边数值一致",line.span()))
        elif discrepancies(line[0]):
            alerts += 1
            marks.append(text.mark("等式数值需核对",line.span(),attention=True))
    for m in _DATE.finditer(output):
        stamps += 1
        try:
            date(*map(int,m.groups()))
            marks.append(text.mark("日历日期存在",m.span()))
        except ValueError:
            alerts += 1
            marks.append(text.mark("请核对日历日期",m.span(),attention=True))
    for m in _CLOCK.finditer(output):
        stamps += 1
        bad = bool(m[2] and (int(m[2])>(12 if m[1] else 23) or int(m[3] or m[4] or 0)>59))
        alerts += int(bad)
        marks.append(text.mark("请核对时分写法" if bad else "时刻写法",m.span(),attention=bad))
    brackets = dict(zip("（“「《【","）”」》】",strict=True))
    stack = []
    for i,c in enumerate(output):
        if c in brackets:
            stack.append((brackets[c],i))
        elif c in brackets.values():
            if stack and stack[-1][0]==c:
                paired += 1
                _,opening = stack.pop()
                if paired<=4:
                    marks.append(text.mark("已配对的起始标点",(opening,opening+1)))
            elif not (c=="）" and i and output[i-1] in "0123456789一二三四五六七八九十"):
                alerts += 1
                marks.append(text.mark("检查闭合标点",(i,i+1),attention=True))
    for _,i in stack:
        marks.append(text.mark("未找到对应闭合标点",(i,i+1),attention=True))
    counts = [(equations,"个等式数值一致"),(stamps,"处日期或时刻"),(paired,"组成对标点"),(alerts+len(stack),"处需核对")]
    return _facts("，".join(f"{n} {s}" for n,s in counts if n) or "未识别可核对的等式、日期、时刻或成对标点",marks)


def _stream(text):
    output,marks,previous,issues = text.src["output"],[],None,0
    for i,item in enumerate(text.items,1):
        num = _number(next((v for v in item.groups() if v),None))
        gap = previous is not None and num is not None and num!=previous+1
        marks.append(text.mark(f"第 {i} 项"+("，序号未接续" if gap else ""),item.span(),attention=gap))
        issues += int(gap)
        previous = num
    if marks:
        return _facts(f"按行首识别 {len(marks)} 项，序号未接续 {issues} 处",marks)
    sentences = [m for m in re.finditer(r"[^。！？!?\r\n]+[。！？!?]?",output) if m[0].strip()]
    for i,m in enumerate(sentences[:12],1):
        marks.append(text.mark(f"第 {i} 句段",m.span()))
    return _facts(f"按换行和句末标点分为 {len(sentences)} 个句段",marks)


def _console(text,kind):
    groups = {
        "document":(("日期或时刻",_DAY.pattern+"|"+_CLOCK.pattern),("地点",_PLACE.pattern+"|地点[：:]"),
                    ("提醒用语","请|记得|别忘|提醒|务必|带上|携带|自备|带来")),
        "plan":(("先后","第一步|首先|然后|随后|最后|下一步"),("时限","截止|之前|以内|当天|本周|下周|[0-9]+天"),
                ("完成标志","完成标志|完成标准|完成条件|验收|检查点|达标|以[^。\\n]{1,18}为准")),
        "risk_report":(("风险","风险|隐患|可能"),("触发","触发|如果|一旦|若|当[^。\\n]{1,20}时"),
                       ("应对","应对|措施|预防|建议|防范|缓解|规避")),
        "budget":(("支出","总支出|花费|合计|总费用|总成本|支出"),("余额","结余|余额|剩余|还剩"),
                  ("超支","超支|超预算|超出预算|预算内|超出.{0,16}预算")),
    }
    marks, labels, absent = [],[],[]
    if kind=="document" and not re.search("通知|邀请|提醒|活动|报名|会议|聚会",text.src["input"]):
        groups["document"] = (("称呼","尊敬的|亲爱的|各位|大家好"),("行动提示","请|欢迎|敬请|希望|联系"),
                              ("结尾","致谢|谢谢|感谢|此致|敬礼|祝好"))
    for label,rule in groups[kind]:
        match = re.search(rule,text.src["output"])
        if match:
            labels.append(label)
            marks.append(text.mark(label+"所在位置",match.span()))
        else:
            absent.append(label)
    summary = "已找到"+"、".join(labels)+"的提示用词" if labels else ""
    if absent:
        summary += ("，" if labels else "")+"未识别"+"、".join(absent)+"的明示用词"
    return _facts(summary,marks)


def _infra(text):
    output,seen,marks,repeated = text.src["output"],set(),[],0
    for m in _SLOT.finditer(output):
        marks.append(text.mark("可能需要替换",m.span(),attention=True))
    count = len(marks)
    for line in text.lines:
        key = line[0].strip()
        if len(key)>=6 and key in seen:
            repeated += 1
            marks.append(text.mark("与前文整行重复",line.span(),attention=True))
        seen.add(key)
    if text.lines:
        last = text.lines[-1]
        marks.append(text.mark("附件最后一行",last.span()))
    return _facts(f"UTF-8 共 {len(output.encode())} 字节，待填标记 {count} 处，整行重复 {repeated} 处（按至少 6 字计）",marks)


def locate(kind,question,output):
    text = Text(question,output)
    hashes = {k:sha256(v.encode()).hexdigest() for k,v in text.src.items()}
    return hashes,dict(main=_main(text,kind),research=_research(text),kernel=_kernel(text),stream=_stream(text),
                       console=_console(text,kind),infra=_infra(text))
