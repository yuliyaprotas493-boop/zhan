"""Local prompts for discussion. No ranking, inferred preference, authority or side effects."""
import re
import unicodedata


_BREAK = re.compile(r"[，,。！？!?；;\r\n]+")
_BOUNDARY = re.compile(
    r"(?:先(?!.*还是)|尽量|控制(?:风险|成本|开销|预算)|暂时|目前|暂不|暂缓|只(?:做|想|能|看|讨论|考虑|研究|要考虑)|仅|限于|除非|如果|前提|不再|"
    r"不(?:做|买|用|接|动|花|付|碰|改|去|采|发|卖|考虑|接受|启动|外|联|雇|投|签|删|公开|执行)|别|要先|等我|宁可)|"
    r".*(?:不要|不能|不许|不准|不想|禁止|不得|不超过|以内|最多|至少|上限|预算|截止|之前|之内|必须|务必|"
    r"优先|最在意|更看重|不允许|前提是|只能|[天周月年]内)"
)
_GOAL = re.compile(r"^(?:我|我们)?(?:想|希望|打算|计划|目标|要|准备|需要)")
_CHOICE = re.compile(
    r"^(?:(?:我们|我)是该(?:选择|选)?|(?:我们|我)?(?:到底|究竟)?(?:是该|应该|该|要|想|打算|准备)?(?:先做|先选|选择|选|是|比较|考虑)|"
    r"(?:我们|我)(?:应该|该|想|要|打算|准备)|(?:应该|该))"
)
_UNCERTAIN = re.compile(
    r"^(?:我|我们|你|你们|他|她|它|这|那|其实|但|可|虽然|结果|最后|现在|无论|不管|不论|即使|不确定|不知道)$|"
    r"^(?:无论|不管|不论|即使|虽然|尽管|如果)|(?:都行|都可以|都要|都不|不确定|没想好|不知道)$"
)
_UNKNOWN = {"", "未知", "不详", "无", "无来源", "未提供", "待补", "待核实", "待验证", "未验证", "未核验",
            "unknown", "unverified", "n/a", "?", "待定"}


def _key(value):
    return " ".join(unicodedata.normalize("NFKC", value).casefold().split())


def _quote(value):
    # Short excerpts are projections only. Never rewrite the stored wording.
    clean = " ".join(value.split())
    return "「" + (clean if len(clean) <= 32 else clean[:31] + "…") + "」"


def _fragments(text):
    parts = [p.strip() for p in _BREAK.split(text) if p.strip()] or [text.strip()]
    # "能不能" asks a question. Preserve any independent limits in the same clause.
    limits = list(dict.fromkeys(p for p in parts if _BOUNDARY.match(re.sub("能不能|要不要|想不想|会不会", "？", p))))
    main = [p for p in parts if p not in limits]
    focus = next((p for p in main if _GOAL.match(p)), (main or parts)[0])
    return focus, limits


def _proposals(text, options):
    """Only surface an explicit alternative for manual addition, never count it as chosen."""
    joined = re.sub(r"[，,]\s*(?=还是)", "", text)
    clauses = [p.strip() for p in _BREAK.split(joined) if "还是" in p]
    if len(clauses) != 1 or clauses[0].count("还是") != 1:
        return []
    clause = clauses[0]
    left, right = (v.strip() for v in clause.split("还是"))
    if not left or not right or _UNCERTAIN.search(left) or _UNCERTAIN.search(right):
        return []
    # “我还是想…” is an assertion. Prefer abstaining to splitting an ambiguous sentence.
    if re.match(r"^(?:很|太|挺|比较|不太|不错|一样|没变|希望|认为|觉得|算了|想要|喜欢|有点|不确定)", right):
        return []
    asking = re.search(re.escape(clause) + r"\s*[?？]", joined) or right.endswith(("更好", "更合适", "呢"))
    if not (_CHOICE.match(left) or " 还是 " in clause or len(left) == len(right) == 1 or
            (asking and not re.search(r"我|觉得|认为|看来|似乎|已经", left))):
        return []
    left = _CHOICE.sub("", left, count=1).strip()
    right = re.sub(r"(?:更好|更合适|比较好|合适|好些|呢)$", "", right).strip()
    if right.startswith("先做") and "先做" in clause.split("还是")[0]:
        right = right[2:].strip()
    if left.startswith("选") and right.startswith("选"):
        left, right = left[1:].strip(), right[1:].strip()
    elif right.startswith("选择") and _CHOICE.match(clause):
        right = right[2:].strip()
    elif right.startswith("选") and _CHOICE.match(clause):
        right = right[1:].strip()
    pair = [p.strip(" 「」『』“”\"") for p in (left, right)]
    if (any(not p or len(p) > 48 or p not in clause or _UNCERTAIN.search(p) for p in pair)
            or _key(pair[0]) == _key(pair[1])):
        return []
    known = {_key(name) for name in options}
    return [name for name in pair if _key(name) not in known][:8 - len(options)]


def _sources(options, evidence):
    # A source has at most one count on each side of each option. Contradictions
    # remain visible even when both accounts name the same source.
    grouped = {o: {"support": set(), "challenge": set()} for o in options}
    missing = {o: set() for o in options}
    for row in evidence:
        if not isinstance(row, dict) or not {"id", "option", "position", "text", "source"} <= row.keys():
            raise ValueError("材料字段不完整")
        name, side = row["option"], row["position"]
        if (not isinstance(name, str) or name not in grouped or side not in ("support", "challenge")
                or not isinstance(row["text"], str) or not row["text"].strip()
                or not isinstance(row["source"], str)):
            raise ValueError("请核对材料及对应选项")
        source = _key(row["source"])
        if source in _UNKNOWN:
            missing[name].add(side)
        else:
            grouped[name][side].add(source)
    return grouped, missing


def _tradeoff(text):
    """Use expressed limits to choose a question. No default weight or estimated costs."""
    if re.search(r"不允许|禁止|不能|不得|必须|不要|不外|不采|不联|不想|不希望|不愿|不打扰", text):
        return ("有没有一种做法，既能达到目的，又能守住你说的限制？",
                "只要发现需要越过这条限制，就先放下那条路，换个做法再比。")
    if re.search(r"隐私|安全", text):
        return ("万一出错，谁会受影响，损失能不能挽回？",
                "如果实际影响比预想的更难挽回，就先停下来比较风险更小的做法。")
    if re.search(r"预算|费用|开销|成本|花钱|金额|省钱|付费|[元块万]以内", text):
        return ("算上后续维护和中途退出，哪一项支出最可能超出你的承受范围？",
                "如果眼下省下的钱抵不过以后的持续支出，就把两种花费分开重算。")
    if re.search(r"尽快|截止|之前|[天周月年]内|期限|来得及|时间|速度|早一点", text):
        return ("最早能看到什么实际结果，又有哪些事情以后得重做？",
                "如果返工比这次省下的时间还长，就重新比较快慢。")
    if re.search(r"长期|以后|将来|未来|持续|多年|长远", text):
        return ("今天的选择会让你以后失去哪种可能？",
                "如果改方向时要放弃的积累比预想的多，就重新考虑更容易回头的路。")
    return ("和维持现状相比，哪一点改善值得你以后持续投入？",
            "如果短期改善难以持续，或中途退出的代价太高，就把维持现状也放回来比较。")


def _opening(focus, limits, proposals, tradeoff):
    question, reopen = tradeoff
    if proposals:
        names = "、".join(map(_quote, proposals))
        return (f"原话里有{names}。可以先把想比较的方向加进来，也可以都不选。",
                question, reopen)
    subject = _quote(focus)
    if any(re.search("研究|讨论|了解|探索|调研|看看|比较|分析", s) for s in [focus, *limits]):
        return (f"围绕{subject}，先找一个反复出现的具体难处，看看现有办法在哪里不够用。",
                "最近哪一次真实经历，最能说明这个问题值得解决？",
                "如果现有办法已经够用，可以先不投入。若同样的难处反复出现，再比较不同解法。")
    if limits:
        return (f"先看看哪些做法能满足{_quote(limits[0])}，再比较哪一步最容易回头。", question, reopen)
    return (f"谈到{subject}，先把维持现状和只改变一件小事放在一起看。",
            "看到什么具体变化，你才会觉得值得继续？", reopen)


def _question(name, evidence):
    # A term can prompt a check. Its presence establishes neither truth nor a new constraint.
    notes = [e["text"] for e in evidence if e["option"] == name and _key(e["source"]) not in _UNKNOWN]
    if any(re.search(r"隐私|安全|伤害|泄露|事故", note) for note in notes):
        return "材料提到的风险影响谁，出了问题还能不能补救？"
    if any(re.search(r"费用|花费|成本|支出|便宜|维护费|价格|预算", note) for note in notes):
        return "把后续维护和退出的成本也算进去，两边比较的总花费还差多少？"
    if any(re.search(r"时间|周期|工期|延期|天数|小时|耗时", note) for note in notes):
        return "两边从什么时候开始计时，算到第一次可用，还是算到真正完成？"
    return "两边说的是同一对象、同一段时间和同一种用法吗？"


def _dispute(name, both, same, selected, reopen, evidence):
    subject = _quote(name)
    if same:
        suggestion = f"同一来源既被用来支持{subject}，也被用来反对它。先核对两种说法各自成立的条件。"
        question = _question(name, evidence)
    elif both:
        suggestion = f"关于{subject}，支持和反对的材料都有。先看哪一方的条件更接近你的实际情况。"
        question = _question(name, evidence)
    else:
        suggestion = f"目前只看到对{subject}的反对材料。先核对它在你的情况下是否成立。"
        question = "这个问题是偶尔发生，还是只要走这条路就绕不开？"
    if selected == name:
        suggestion = f"你选了{subject}。" + suggestion.replace(subject, "它")
        reopen = "如果反例在你的条件下也会出现，就重新比较其他做法和暂缓的代价。"
    return suggestion, question, reopen


def _compare(options, grouped, missing, selected, tradeoff, evidence):
    question, reopen = tradeoff
    order = ([selected] if selected else []) + [o for o in options if o != selected]
    for name in order:
        yes, no = grouped[name]["support"], grouped[name]["challenge"]
        if no and (name == selected or yes):
            return _dispute(name, bool(yes), bool(yes & no), selected, reopen, evidence)
    for name in order:
        if missing[name]:
            kind = "反对" if "challenge" in missing[name] else "支持"
            return (f"有{kind}{_quote(name)}的说法还找不到出处，暂时没计入来源数。",
                    "这些说法能追溯到哪次观察或哪份原始记录？", reopen)
    blank = [o for o in options if not any(grouped[o].values())]
    if len(blank) == len(options):
        if selected:
            suggestion = f"你选了{_quote(selected)}，目前还没有可核对的材料。先想想什么情况会让你改选。"
        elif len(options) == 1:
            suggestion = f"目前只有{_quote(options[0])}。先和保持现状相比，看看它具体改善了什么。"
        else:
            suggestion = "几个方向都还缺材料。挑一个真实场景，用同一把尺子比较结果和付出的代价。"
        return suggestion, question, reopen
    if selected:
        label = _quote(selected)
        if selected in blank:
            return (f"你选了{label}，但现有材料只涉及别的方向。先补一条能直接检验这个选择的记录。",
                    f"什么结果会让你放弃{label}？", reopen)
        other = f"也看看{_quote(blank[0])}在相同条件下的表现。" if blank else ""
        return (f"你选了{label}。目前关于它的材料都偏向支持。{other}",
                "哪种情况最可能让这个选择失去优势？", reopen)
    if blank:
        return (f"还没有材料说明{_quote(blank[0])}的表现，直接排除它可能会漏掉更好的办法。",
                "有没有同一条件下的记录，可以和已有材料对照？", reopen)
    for name in options:
        if grouped[name]["challenge"]:
            return _dispute(name, False, False, None, reopen, evidence)
    if len(options) == 1:
        return (f"关于{_quote(options[0])}，现有材料只提到好处。先找一个可能失败的场景。",
                "如果不作改变，同样的问题能不能解决？", reopen)
    sources = [source for o in options for source in grouped[o]["support"]]
    if len(sources) != len(set(sources)):
        return ("有材料同时支持多个方向。先找能说明它们差别的记录，同一份材料不能当成多次独立验证。",
                question, reopen)
    return ("各个方向都有支持材料。先核对适用条件和反例，来源多寡不能说明哪条路更合适。",
            question, reopen)


def advise(text, options, evidence, selected=None, *, priced=False):
    """Project one owner's supplied notes. Inputs must already exclude withdrawn material."""
    if (not isinstance(text, str) or not text.strip() or len(text) > 1024
            or not isinstance(options, (list, tuple)) or len(options) > (32 if priced else 8)
            or any(not isinstance(o, str) or not o.strip() for o in options)
            or len(set(options)) != len(options)
            or (selected is not None and selected not in options)
            or not isinstance(evidence, (list, tuple)) or len(evidence) > 64):
        raise ValueError("请核对原话、选项和材料范围")
    focus, limits = _fragments(text)
    proposals = _proposals(text, options)
    grouped, missing = _sources(options, evidence)
    candidates = [dict(name=name, support=len(sides["support"]), challenge=len(sides["challenge"]),
                       conflict=all(sides.values())) for name, sides in grouped.items()]
    context = _tradeoff(text)
    if not options:
        prompts = _opening(focus, limits, proposals, context)
    else:
        prompts = _compare(options, grouped, missing, selected, context, evidence)
    suggestion, question, reopen = prompts
    result = dict(focus=focus, constraints=limits, candidates=candidates, suggestion=suggestion,
                  question=question, reopen=reopen)
    if proposals:
        result["proposals"] = proposals
    return result


def reconsider(view, assessment):
    """Only a refutation of the current choice can change its follow-up question."""
    if not view["needsReview"] or not view["selected"] or not view["outcomes"]:
        return assessment
    outcome = view["outcomes"][-1]
    if outcome["impact"] != "refuted" or outcome["option"] != view["selected"]:
        return assessment
    latest = next(e for e in reversed(view["history"]) if e["kind"] == "choose")
    if outcome["revision"] <= latest["revision"]:
        return assessment
    note = outcome["text"]
    if re.search("退出|退订|预付|付清|解约|违约|退款", note):
        question = "提前退出时，哪些钱能退，哪些仍要付？请先核实付款周期和解约条款。"
    elif re.search("费用|价格|预算|收费|成本|涨价", note):
        question = "哪笔实际支出和原先估计不同，重新算过以后还在预算内吗？"
    elif re.search("延期|进度|时间|来不及|推迟", note):
        question = "实际卡在哪个环节，换个方案也会遇到同样的等待吗？"
    elif re.search("失效|故障|维护|停机|中断|损坏", note):
        question = "故障多久能恢复，谁负责维护，有没有可用的替代方案？"
    else:
        question = "当时判断所依赖的哪个条件没有成立？换个做法，结果会有何不同？"
    prior = "原报告只反映当时的报价。" if "costSnapshot" in view else ""
    return dict(assessment, suggestion=f"你记录了{_quote(note)}。{prior}先核实这条反馈，再决定是否继续采用{_quote(view['selected'])}。",
                question=question, reopen="补齐证据后再选择。原来的理由和这次观察都会保留。")


def _money(fen):
    return f"{fen // 100:,}" + (f".{fen % 100:02d}" if fen % 100 else "") + " 元"


def priced_options(view):
    """Keep the checked price independent from the owner's supporting or contrary observations."""
    source, selected = view["costSnapshot"], view["selected"]
    result = advise(view["text"], view["options"], view["evidence"], selected, priced=True)
    quotes = [q for q in source["options"] if q["name"] in view["options"]]
    if not quotes:
        result.update(suggestion="当前做法都缺少对应的报价，无法判断总成本。",
                      question="能否先补齐同一期限下的费用和退出条件？")
        return result
    lowest, cap = quotes[0]["totalFen"], source["budgetFen"]
    leaders = [q["name"] for q in quotes if q["totalFen"] == lowest]
    who = "、".join(_quote(name) for name in leaders[:2])
    if len(leaders) > 2:
        who += f"等 {len(leaders)} 个方案"
    chosen = next((q for q in quotes if q["name"] == selected), None)
    if lowest > cap:
        price = f"留在比较中的报价都超预算，最低也超出 {_money(lowest - cap)}。建议先暂缓。"
        question = "能否缩短使用期，或去掉非必要项目后重新询价？"
    elif selected and not chosen:
        price = f"所选做法没有对应的已核算报价。其余已报价方案最低为 {_money(lowest)}。"
        question = "补齐所选做法的费用后，额外价值值得这笔支出吗？"
    elif chosen and chosen["totalFen"] > lowest:
        extra = chosen["totalFen"] - lowest
        price = f"你选择的{_quote(selected)}比{who}多花 {_money(extra)}。"
        if chosen["totalFen"] > cap:
            price += f'这会超出预算 {_money(chosen["totalFen"] - cap)}。'
        question = "哪些具体好处值得这笔差价？有没有同样有效且在预算内的做法？"
    elif len(leaders) > 1:
        price = f"{who}并列最低，都是 {_money(lowest)}。单看价格分不出优劣。"
        question = "如果提前结束，哪份报价的退出条件和售后保障更适合你？"
    else:
        price = f"按所给报价，{who}最低，共 {_money(lowest)}。"
        if len(quotes) > 1:
            price += f'比{_quote(quotes[1]["name"])}少 {_money(quotes[1]["totalFen"] - lowest)}。'
        question = "如果服务中断，维护和替代成本会不会抵消节省的钱？"
    if len(quotes) < len(view["options"]):
        price += "有做法缺少报价，未计入价格比较。"
    if any(row["challenge"] for row in result["candidates"]):
        price += "你记录了反对材料，选择前先核对其中的风险。"
        question = result["question"]
    result.update(suggestion=price, question=question,
                  reopen="使用期、付款条件或实际表现发生变化时，回看当时的依据，再决定是否重选。")
    return result
