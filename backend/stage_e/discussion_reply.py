"""Owner-only follow-ups. A thought experiment never becomes a claim, choice or instruction."""
import re

from .deliberation_advice import _fragments, _key, _proposals, _quote, _tradeoff

_PART = re.compile(r"[，,。！？!?；;\r\n]+|不过|但是|而是|但|改成|(?=只想|更想|还是想|也不想|我想)")
_UNSURE = re.compile(r"不知道|不确定|能不能|要不要|想不想|不清楚|会不会|不太懂|不懂|不会用|说不准|没想好")
_REJECT = r"(?:(?<!特)别(?!人|的)|无法|不|没|拒绝|禁止|避免|讨厌|受不了|坏了|失效|行不通|放弃|用不了)"
_NEGATIVE = re.compile(_REJECT + r".{0,10}$")
_AFTER = re.compile(r"^.{0,7}" + _REJECT)
# Denying an interpretation doesn't affirm its opposite. Drop that inference.
_CORRECTION = re.compile(r"(?:没(?:有)?|从没|并未)(?:说|要求|表示|觉得|说过|说要)|(?:不是|并非|没有)(?:说|觉得|完全|都|真的)?不")
_STOP = re.compile(
    r"都(?:不太?(?:合适|适合|行|喜欢|要|想|需要|用|是|试|好)|没(?:兴趣|感觉|用))|换一批|"
    r"停在这|先到这|到此为止|别再给|不想继续|不想再试|不要再试|没兴趣|不合我的|不适合我|"
    r"(?:别|不用|不要|不想|停止|不需要)(?:再|继续|给我|再给我)?(?:推荐|建议|举例|提醒我|试了|试用|体验|看了|继续|问)|"
    r"^(?:我|这[些个]|刚才的|例子|两个|先|暂时|都|也|请|就|真的|一个也|现在|想){0,6}"
    r"(?:不太合适|不合适|不喜欢|不想要|不想试|不需要|不用|不要|不看|不试|算了|到这|停|暂停|停下|停一停|打住|放下)(?:一下|这些|了|吧|啦|了吧)?$"
)
_REMIND = re.compile(r"忘记|别忘|不忘|老忘|总忘|忘了|记得带|提醒我|记不住|漏带")
_OUTSIDE = re.compile(
    r"急救|受伤|抑郁|活不下去|不想醒|心脏|胸痛|病情|手术|诊断|医疗|治疗|症状|生病|医院|就医|药|伤害|自杀|自残|轻生|不想活|报警|暴力|危险|安全|隐私|"
    r"投资|转账|股票|基金|理财|保险|财务|花费|开销|付钱|签约|合同|法律|诉讼|买|卖|下单|贷款|费用|成本|预算|花钱|付款|付费|价格|报价|收费|风险|"
    r"决策|工作安排|辞职|离职|招聘|考试|论文|报告|项目|方案|研究|分析|编程|代码|执行|授权|批准|部署|删除|外发|发给|发送|联网|"
    r"联系|叫车|预订|预约|控制|操控|开机|打开|启动|播放|代我|订票|叫人|打个?电话|下载|发消息|(?:替我|帮我|直接)(?!试|看看)|"
    r"文件|查重|校验|网络|维修|修理|怎么修|故障|安装|接上|设置|问问[他她]|查一下|搜一下|搜索"
)
_WATCH = re.compile(r"遥控|想不想看|要不要看|看点|看啥|看什么|该看|电视|影片|节目|视频|片子|电影")
_MOOD = re.compile(r"孤单|孤独|空落|空荡|冷清|无聊|寂寞|盼头|打发时间|没意思|觉得(?:少了|缺)(?:点|了点)?什么")
_UNDECIDED = re.compile(
    r"^(?:我|也|还|都|真的|完全|自己|现在|有点|连)*(?:不知(?:道|该)|没想好|说不准|说不清|不确定|没头绪|没方向|不清楚)"
    r"(?:自己|要|该|想|做|干|点|些|什么|啥|嘛|好|呢|了|啊|怎么办|从哪开始)*$"
)
# Keep speech, nearby people and solitude separate. These keys only describe
# which local examples to show or exclude. Never store them as preferences.
_SUBJECTS = {
    "talk": r"讲话|聊天|聊聊|聊一聊|说几句|说说话|说话|找个人聊|和人聊|约朋友|开口|互动",
    "company": r"有人陪|陪伴|有人一起|陪我|有人在|人气|热闹|人声|笑声|几声笑|听.{0,6}(?:别人|有人|人说|人笑)",
    "alone": r"独处|一个人待|一个人坐|自己待|单独待|一个人过|独自",
    "quiet": r"安静|清静|宁静",
    "landscape": r"风景|景色|窗外|窗边",
    "sound": r"音乐|录音|声音|噪音|人声|吵|嘈杂|听歌",
    "screen": r"屏幕|荧幕|电视|视频|影片|节目|电影|文字|看字",
    "story": r"故事|剧情|小说",
    "reset": r"休息|放空|离屏|歇一|歇会",
    "curious": r"有趣|好奇|新鲜|趣味|观察|找一找",
    "outside": r"出门|出去|出屋|外出|散步|去楼下",
}
_MODES = {"talk": "company", "landscape": "quiet", "alone": "quiet", "quiet": "quiet",
          "company": "company", "story": "story", "reset": "reset", "curious": "curious"}


def _attitude(text, pattern):
    """Use local negation on either side. A rejected example is never a preference."""
    last = 0
    for part in _PART.split(text):
        clause = _UNSURE.sub("", part)
        hits = list(re.finditer(pattern, clause))
        for i, match in enumerate(hits):
            prefix = clause[:match.start()]
            suffix = clause[match.end():hits[i+1].start() if i+1 < len(hits) else None]
            last = -1 if _NEGATIVE.search(prefix) or _AFTER.match(suffix) else 1
        if last > 0 and not hits and re.fullmatch(r"(?:已经|也|都|完全|根本|真的|真)?(?:没有?用|行不通|不行|受不了)了?", clause):
            last = -1
    return last


_OTHER = re.compile(r"^(?:他|她|孩子|家人|朋友|别人|大家|我(?:妈|爸|家人|朋友|孩子))|[「“『\"]")
_REQUEST = re.compile(r"^(?:请|我|给我|先|想|再|让我|可以)*(?:试一下|试一试|试试|体验一下|看看)(?:吧|吗)?$")


def _everyday(text):
    if _OTHER.search(text.strip()):
        return False
    return (_MOOD.search(text) or _WATCH.search(text) or _UNDECIDED.fullmatch(text.strip(" 。！？?!"))
            or any(re.search(_SUBJECTS[key], text) for key in _MODES))


def _context(turns):
    """Replay only owner words since this brief. Keep original excerpts, not a merged instruction."""
    limits, signs = {}, {}
    stopped = False
    for index, text in enumerate(turns):
        fresh = True
        for raw in _PART.split(text):
            part = raw.strip()
            if not part or _OTHER.search(part):
                continue
            correction = _CORRECTION.search(part)
            if not correction and _STOP.search(_UNSURE.sub("?", part)):
                stopped = True
                continue
            if _UNSURE.search(part):
                continue
            hits = sorted((m.start(), key) for key, pattern in _SUBJECTS.items()
                          if (m := re.search(pattern, part)))
            mentions = {key: _attitude(part, _SUBJECTS[key]) for _, key in hits}
            if re.search(r"离开屏幕|关掉电视|离屏", part):
                mentions["screen"] = -1
            if fresh and not correction and any(mentions.get(key) == 1 for key in _MODES):
                # An older attraction is not a command to keep offering it.
                # A refusal, on the other hand, stands until specifically revised.
                replaced = {key for key in _MODES if signs.get(key) == 1}
                for key in replaced:
                    signs.pop(key)
                limits = {k: v for k, v in limits.items() if not replaced.intersection(v[1])}
                fresh = False
            for key, sign in mentions.items():
                if correction or signs.get(key) != sign:
                    limits = {k: v for k, v in limits.items() if key not in v[1]}
                signs.pop(key, None)
                if not correction:
                    signs[key] = sign
            if correction or _REQUEST.fullmatch(part):
                continue
            if _fragments(part)[1] or -1 in mentions.values():
                limits[part] = (index, mentions)
                if len(limits) > 16:
                    del limits[next(iter(limits))]
    prior = [part for part, (index, _) in limits.items() if index < len(turns)-1]
    return signs, prior[-8:], stopped


def _samples(signs, text):
    """Only offer local, optional readings for familiar everyday situations."""
    if signs.get("screen") == -1:
        return [] if signs.get("reset") == -1 else ["reset"]
    excluded = {key for key, sign in signs.items() if sign < 0}
    if signs.get("alone") == 1 or signs.get("quiet") == 1 or "sound" in excluded:
        excluded.add("company")
    if "landscape" in excluded:
        excluded.add("quiet")
    if "alone" in excluded:
        excluded.add("reset")
    # A window is often where something happened, not a request for scenery.
    choices = [_MODES[key] for key in reversed(signs)
               if key in _MODES and key != "landscape" and signs[key] > 0]
    if signs.get("landscape") == 1:
        choices.append("quiet")
    if _MOOD.search(text):
        choices.extend(["company", "curious"])
    return [key for key in dict.fromkeys(choices + ["quiet", "story", "reset", "curious"])
            if key not in excluded][:3]


def _try(turns, signs):
    """Offer contrasting, optional examples only for everyday, reversible exploration."""
    text = "\n".join(turns)
    if _OUTSIDE.search(text):
        return None
    if _REMIND.search(text):
        examples = []
        if _attitude(text, "纸条|便签|便利贴|贴纸|写字|纸笔") >= 0:
            examples.append("在一定会经过的位置放一张便签")
        if _attitude(text, "铃|闹钟|手机|电子|打扰|屏幕|通知") >= 0:
            examples.append("给自己设一个提前几分钟的手机提醒")
        if not examples and re.search("带|拿|出门|忘在|忘拿", text):
            examples.append("把要带的东西和每天必拿的东西放在一起")
        return ("把提示放在还来得及行动的那一刻。这里只是讨论，没替你设置提醒。",
                "在这之前，有哪件事是你每次一定会做的？", examples, [])
    if not _everyday(turns[0]):
        return None
    # A new, unrelated answer must not inherit a sample from an earlier mood.
    latest = turns[-1].strip(" 。！？?!")
    if not (_everyday(latest) or _REQUEST.fullmatch(latest) or _CORRECTION.search(latest)
            or re.search(r"出门|出去|屏幕|声音|看字|文字|没(?:有)?答案|不清楚|说不|没想好|不确定|再来一个", latest)):
        return None
    samples = _samples(signs, text)
    if signs.get("screen") == -1:
        return ("先把屏幕放一边。", "要先停在这里吗？", [], samples)
    lead = next(iter(samples), None)
    if signs.get("talk") == 1 and not (
            signs.get("company") == -1 or signs.get("quiet") == 1 or signs.get("alone") == 1 or lead == "story"):
        return ("可以先想想跟谁说几句话会最自在，不用急着约时间。这里不会联系任何人。",
                "想和熟悉的人聊一聊，还是只需要有人听你说？",
                ["先想一句愿意和熟人分享的近况", "想一件希望有人陪着做的小事"], samples)
    if lead == "company":
        ideas = ["给自己留一件喜欢的小事，回家后再做"]
        if signs.get("sound") != -1:
            ideas.append("听几分钟熟悉的声音")
        return ("可以先看看一小段有人在的日常，不用开口。这里不会联系任何人。",
                "这样的热闹离你近一点好，还是远一点好？", ideas, samples)
    if lead == "quiet" and (signs.get("quiet") == 1 or signs.get("alone") == 1 or signs.get("talk") == -1):
        ideas = []
        if signs.get("alone") != -1 and signs.get("reset") != -1:
            ideas.append("留两分钟独处，什么也不安排")
        ideas.append("安静地看一会儿窗外")
        return ("可以先给自己一点不被打扰的时间。", "有哪一刻让你想多停一会儿？", ideas, samples)
    if lead == "reset" and signs.get("reset") == 1:
        return ("可以先歇一会儿，时间由你决定。", "这一小会儿够了吗？", [], samples)
    if lead == "curious" and signs.get("curious") == 1:
        return ("可以从身边的小细节找点趣味。", "有没有什么是刚才没注意到的？", [], samples)
    if _WATCH.search(text) or "story" in signs or signs.get("landscape") == 1:
        ideas = {"quiet": "先看一小段没有对白的风景", "story": "先看一个故事的开头"}
        return ("先不用懂设备或选节目，也可以看一眼就停。", "哪一处让你想接着看，或者想换一换？",
                [ideas[k] for k in samples if k in ideas], samples)
    if signs.get("alone") == -1 or signs.get("quiet") == -1:
        return ("先把你不想要的情况排除，不用急着选做法。", "当时你希望身边发生点什么？", [], [])
    return ("不用先定目标。可以从一个小片段开始。", "哪一点让你想多停一会儿？",
            ["回想昨天最愿意再来一次的事", "想一件今天可以少做的事"], samples)


def follow_up(view, advice):
    history = view["history"]
    start = next(i for i in range(len(history)-1, -1, -1)
                 if history[i]["kind"] in ("revise", "create", "fromCosts"))
    thread = history[start:]
    replies = [event for event in thread if event["kind"] == "answer"]
    reply = replies[-1] if replies else None
    if reply:
        advice = dict(advice, reply={k:reply[k] for k in ("question", "text")})
    # Never overwrite a checked price or weaken a warning or request for contrary evidence.
    fixed = "costSnapshot" in view or view["needsReview"] or view["evidence"]
    if not fixed:
        current = _fragments(reply["text"])[1][:8] if reply else advice["constraints"]
        advice["constraints"] = [part for part in current if not (
            _REQUEST.fullmatch(part) or _CORRECTION.search(part) or _OTHER.search(part))]
    if fixed or view["selected"] or len(view["options"]) >= 8:
        if reply and history[-1] == reply and advice["question"] == reply["question"]:
            advice["question"] = ("哪一条可以找到出处，放进对应做法的材料里核对？" if fixed else
                                  "你想保留哪个做法作比较，还有什么情况会让你改变主意？")
        return advice

    turns = [view["text"], *(r["text"] for r in replies)]
    signs, prior, stopped = _context(turns)
    if prior:
        advice["priorConstraints"] = prior
    removed = {_key(event["option"]) for event in thread if event["kind"] == "removeOption"}
    # A subsequent alternative can still be explicitly proposed after stopping.
    # Never revive a refused pair or an older example behind a newer comparison.
    if reply and advice.get("proposals") and any(
            re.search(_REJECT, _UNSURE.sub("", t)) and not _CORRECTION.search(t) for t in turns[1:]):
        advice.pop("proposals")
        if not view["options"]:
            advice.update(suggestion="先放下原来的比较，按你刚才的补充重新考虑。",
                          question="现在最想保留什么？")
    proposals = _proposals(reply["text"], view["options"]) if reply else []
    if proposals:
        advice["proposals"] = proposals
        if not view["options"]:
            advice.update(suggestion="你在回答中提到两种可能。可以加入比较，也可以先继续聊。",
                          question=_tradeoff(reply["text"])[0])
    elif stopped:
        advice.pop("proposals", None)
        if not view["options"]:
            advice.update(suggestion="先停在这里。不需要解释原因。", question="想补充时再说就好。",
                          reopen="如果想换个方向，可以直接修改想法。")
        return advice
    # The main "交给绽" path also leads here for people who don't know
    # what they want yet. Never turn an unmatched concrete order into a sample.
    exploring = (not thread[0].get("requestedWork")
                 or any(_UNSURE.search(t) or re.search(r"试试|试一下|先试|试一试|说不清", t) for t in turns))
    if exploring and not advice.get("proposals") and not any(
            _proposals(t, []) for t in turns[:-1] if "还是" in t):
        trial = _try(turns, signs)
        if trial:
            suggestion, question, examples, samples = trial
            known = {_key(name) for name in view["options"]} | removed
            if not view["options"] or any(_key(name) in known for name in examples):
                others = [name for name in examples if _key(name) not in known]
                if others:
                    advice["experiments"] = others[:8-len(view["options"])]
            if not view["options"]:
                advice.update(suggestion=suggestion, question=question,
                              reopen="不想继续，随时可以停。")
                if samples and not removed and view["status"] == "open":
                    advice["samples"] = samples
        elif reply and not view["options"]:
            focus, _ = _fragments(reply["text"])
            question, reopen = _tradeoff(reply["text"])
            advice.update(suggestion=f"你刚才提到{_quote(focus)}。先核对限制和依据，再决定是否继续。",
                          question=question, reopen=reopen)
    if reply:
        recent = {r["question"] for r in replies[-3:]}
        if advice.get("samples") and _CORRECTION.search(reply["text"]):
            advice["question"] = "刚才的片段里，有哪一处还想接着看？"
        if advice["question"] in recent:
            advice["question"] = next(q for q in (
                "有哪一点想留下，或者想换掉？",
                "哪种情况是你最不想要的？可以只说一件事。",
                "有没有一次情况稍微好一点？那次有什么不同？",
                "接下来更想保留什么，或者先把这件事放一放？",
            ) if q not in recent)
    return advice
