"""Read-only quota, cost snapshot and owner-selected, minimized legacy charges."""
from base64 import b64decode, b64encode
from decimal import Decimal
from hashlib import sha256
from os.path import samestat
import re

from batch2_protocol import Refusal
from .channel_desk import _at, _text
from .dialogue_store import check, now
from .legacy_source import LegacyInvalid, Selection, _document, _sensitive, read_snapshot, source_directory

_PROVIDERS = {"minimax":"MiniMax", "glm":"GLM", "opencode-go":"OpenCode Go", "qoder":"Qoder",
              "qoder-cn":"Qoder 国内版", "kimi":"Kimi", "zcode":"ZCode", "antigravity":"Antigravity"}
_WINDOWS = {"rolling":"滚动窗口","weekly":"本周","monthly":"本月","limit_5h":"5 小时",
            "limit_7d":"7 天","limit_month_total":"本月","credits":"积分"}
_BASIS = {"subscription":"月费摊销估算", "metered":"按配置实价估算", "credits":"积分折算估算", "free":"免费"}
_MISSING = {"monthlyFee":"实付月费","monthlyCreditsAllowance":"月积分额度","input":"输入单价","output":"输出单价",
            "cacheRead":"缓存读取单价","cacheWrite":"缓存写入单价","reasoning":"推理单价"}
_TTL = 900_000
_AMOUNT_STATUS = {
    "subscription":("月费摊销(账本期=摊销期,整月费摊账本期用量)","月费摊销(按配置摊销期token)"),
    "metered":("按量实价计算(估算,账单为准)",),"credits":("credits折算(估算,账单为准)",),"free":("免费(真数)",),
}
_CHANNELS = {"metered":"按量计价","subscription":"订阅套餐","free":"免费渠道","preset":"预设计价","":"渠道待核"}
_COPY_LIMIT = 700 * 1024
_INVALID = "费用明细格式或摘要不符。请选择脱敏后的旧版原件。"


def _number(n, low=0, high=2**53-1):
    return Decimal(str(n)) if type(n) in (float,int) and low <= n <= high else None


def _count(n):
    return type(n) is int and 0 <= n < 2**53


def _fmt(n):
    if n == 0:
        return "0"
    if n.adjusted() < -12:
        return str(n)
    return format(n,"f").rstrip("0").rstrip(".") if n.as_tuple().exponent < 0 else str(n)


def _usd(value):
    n = _number(value,1-2**53)
    return "USD "+_fmt(n) if n is not None else "待核对"


def _signed(n):
    return ("+" if n>0 else "")+_fmt(n)


def _ledger_label(value):
    label = _text(value,40)
    if (not label or label!=value or not re.fullmatch(r"[一-龥a-zA-Z0-9 ·（）()._-]{1,40}",label)
            or label.lower() in ("unknown","none","null","未记录","未知","未能归属","已隐藏署名")
            or _sensitive(label) or re.search(
                r"[0-9]{7}|(?:^|[ .(（_-])(?:sk-|gh[pousr]_|github_pat_|eyJ|AKIA|ASIA|xox[abprs]-)"
                r"|signature|session|private|口令|签名|会话标识",
                label,re.I)):
        return ""
    return label


def _row(name, value, note="", at=None):
    return dict(name=name,value=value,note=note,at=at)


def _object(value):
    return value if isinstance(value,dict) else {}


def _available(item):
    # Older successes can omit both fields. Explicit failures or unknown
    # statuses must never turn a cached reading into a successful zero.
    return (item.get("ok",True) is True and item.get("status","ok")=="ok"
            and not any(item.get(key) for key in ("refreshFailed","error","err")))


def _list(value, limit=100):
    if not isinstance(value,list) or len(value)>limit or not all(isinstance(x,dict) for x in value):
        raise LegacyInvalid()
    return value


def _lane(provider, lane, at):
    # quota.py uses unlike units for different providers. Never infer a currency,
    # a reset epoch unit or a spendable balance from a percentage.
    if not _available(lane):
        yield _row("额度","该窗口未读到额度")
        return
    if provider=="minimax":
        for key,title in (("remain_5h_pct","5 小时"),("remain_week_pct","本周")):
            n = _number(lane.get(key),0,100)
            yield _row(title, "剩余 "+_fmt(n)+"%" if n is not None else "待核对")
        return
    window = lane.get("window")
    title = _WINDOWS.get(window,"额度") if isinstance(window,str) else "额度"
    reset = next((lane[k] for k in ("next_reset_time","resets_at","expires_at","period_end") if lane.get(k) is not None),None)
    end = _at(reset)
    note = "" if reset is None else "重置时间待核" if not end else "此期已结束" if end<=at else "本期截止或重置"
    value = "待核对"
    if provider in ("qoder","qoder-cn","zcode"):
        nums = [_number(lane.get(k)) for k in ("remaining","used","total")]
        left,used,total = nums
        if (any(lane.get(k) is not None and n is None for k,n in zip(("remaining","used","total"),nums))
                or total is not None and (any(n is not None and n>total for n in nums[:2]) or
                left is not None and used is not None and left+used!=total)):
            value = "额度不一致，待核对"
        else:
            value = "，".join(s+_fmt(n) for s,n in zip(("剩余 ","已用 ","总额 "),nums) if n is not None) or value
    else:
        if provider=="glm":
            title = "本周" if lane.get("unit")==6 else "额度窗口"
            used = _number(lane.get("percentage"),0,100)
            left = _number(lane.get("remain_pct"),0,100)
            if ((lane.get("percentage") is not None and used is None)
                    or (lane.get("remain_pct") is not None and left is None)):
                used,left = None,None
        elif provider=="kimi":
            part = _number(lane.get("used_ratio"),0,1)
            used,left = (part*100 if part is not None else None),None
        elif provider=="antigravity":
            title = "本周" if isinstance(window,str) and "Weekly" in window else "5 小时" if isinstance(window,str) and "Five Hour" in window else title
            used,left = None,_number(lane.get("remain_pct"),0,100)
        elif provider=="opencode-go":
            used,left = _number(lane.get("used_pct"),0,100),None
        else:
            yield _row("额度","未识别此渠道的额度单位")
            return
        if used is not None and left is not None and abs(used+left-100)>Decimal("0.000001"):
            value = "占比不一致，待核对"
        elif used is not None or left is not None:
            remain = 100-used if used is not None else left
            value = "剩余 "+_fmt(remain)+"%，已用 "+_fmt(100-remain)+"%"
    yield _row(title,value,note,end)


def _provider_window(provider, lane, at):
    # Reuse the old snapshot formatter. Only fixed labels and validated numbers
    # may cross this boundary, never platform-provided account/model identifiers.
    if type(lane) is not dict or not lane or not _available(lane):
        raise ValueError
    if provider=="minimax":
        for name,label in (("5h","5 小时"),("week","7 天")):
            value = lane.get("remain_"+name+"_pct")
            if lane.get("unlimited_"+name) is True:
                if value is not None:
                    raise ValueError
                yield _row(label,"无此限制")
            elif value is not None:
                left = _number(value,0,100)
                reset = "reset_"+name
                end = _at(lane.get(reset))
                if left is None or reset in lane and not end:
                    raise ValueError
                yield _row(label,"剩余 "+_fmt(left)+"%","重置时间" if end else "",end)
        return
    if provider in ("glm","opencode-go","kimi"):
        field = {"glm":"percentage","opencode-go":"used_pct","kimi":"used_ratio"}[provider]
        if _number(lane.get(field),0,1 if provider=="kimi" else 100) is None or "remain_pct" in lane:
            raise ValueError
        if (provider=="opencode-go" and lane.get("window") not in ("rolling","weekly","monthly")
                or provider=="kimi" and lane.get("window") not in ("limit_5h","limit_7d","limit_month_total")):
            raise ValueError
    else:
        values = {k:_number(lane[k]) for k in ("total","used","remaining") if k in lane}
        if (lane.get("window")!="credits" or None in values.values() or not ("remaining" in values or "used" in values)
                or "total" in values and max(values.values())>values["total"]
                or len(values)==3 and values["total"]!=values["used"]+values["remaining"]):
            raise ValueError
    row, = _lane(provider,lane,at)
    if any(k in lane for k in ("next_reset_time","resets_at","expires_at")) and not row["at"]:
        raise ValueError
    if row["at"] and provider in ("glm","kimi","opencode-go"):
        row["note"] = "重置时间"
    if provider=="glm":
        if lane.get("type")=="TIME_LIMIT":
            row["name"] = "工具调用"
        elif lane.get("unit")==6:
            row["name"] = "每周额度"
        elif lane.get("type")=="TOKENS_LIMIT":
            row["name"] = "5 小时" if lane.get("number")==5 else "模型用量"
    elif provider=="opencode-go" and lane.get("window")=="rolling":
        row["name"] = "5 小时"
    elif provider=="kimi" and "total" in lane:
        total,used,left = (lane[k] for k in ("total","used","remaining"))
        if (not all(type(n) is int and _number(n) is not None for n in (total,used,left))
                or not total or used+left!=total or used/total!=lane["used_ratio"]):
            raise ValueError
        row["value"] = f"剩余 {left}，总额 {total}"
    yield row


def _imported_window(provider,lane,at,*,current):
    # Current exports and live reads share one protocol validator. Older files
    # also supported partial amounts and descriptive rows without a status flag.
    if current or (provider=="minimax" and any(k.startswith(("reset_","unlimited_")) for k in lane)) or (
            provider=="glm" and lane.get("type") in ("TIME_LIMIT","TOKENS_LIMIT")):
        try:
            rows=list(_provider_window(provider,lane,at))
        except (KeyError,TypeError,ValueError,ArithmeticError):
            rows=[]
    else:
        rows=list(_lane(provider,lane,at))
    if not rows:
        return [_row("额度","额度窗口待核对")]
    for row in rows:
        if row["at"] and row["at"]<=at:
            row.update(value="此期已结束",note="原件重置时间")
        elif not row["at"] and row["note"]=="重置时间待核":
            row.update(value="待核对")
    return rows


def _quota(doc, at):
    rows,seen = [],set()
    pending = _object(doc.get("pending"))
    for provider in _list(doc.get("providers"),32):
        key = provider.get("provider")
        if not isinstance(key,str) or not key or key in seen:
            raise LegacyInvalid()
        seen.add(key)
        label = _PROVIDERS.get(key,"其他渠道")
        origin=provider.get("source",key)
        if origin!=key:
            region={("minimax","minimax-io"):"国际",("glm","glm-cn"):"国内"}.get((key,origin)) if isinstance(origin,str) else None
            if not region:
                rows.append(_row(label,"来源与地区待核对"))
                continue
            label+=" "+region
        # Older snapshots omit status on success. A contradictory explicit
        # failure must take precedence over a stale ok flag and cached lanes.
        status = provider.get("status", "ok")
        if provider.get("ok") is not True or key in pending or not _available(provider):
            message = {"pending_registration":"待登记只读凭证", "unavailable":"当前环境缺少可用的只读连接器",
                       "unsupported":"暂无独立查询入口，请到客户端核对",
                       "skipped":"已跳过，未读取额度"}.get(status if isinstance(status,str) else None)
            rows.append(_row(label,message or "旧版未读到额度，请核对连接或权限"))
            continue
        try:
            lanes = _list(provider.get("lanes",[]),16)
        except LegacyInvalid:
            rows.append(_row(label,"额度窗口待核对"))
            continue
        if not lanes:
            rows.append(_row(label,"未提供可识别的额度"))
        for index,lane in enumerate(lanes):
            model = _ledger_label(lane.get("model")) if key in ("minimax","antigravity") else ""
            tag = model if model and model!="general" else str(index+1) if len(lanes)>1 else ""
            explicit=provider.get("status")=="ok" and key in ("minimax","glm","opencode-go","qoder","qoder-cn","kimi")
            for row in _imported_window(key,lane,at,current=explicit):
                row["name"] = " ".join(filter(None,[label,tag,row["name"]]))
                rows.append(row)
    for key in sorted(_PROVIDERS.keys() & (pending.keys()-seen)):
        rows.append(_row(_PROVIDERS[key],"待核对只读连接"))
    return [dict(title="订阅额度",rows=rows)] if rows else []


def _amounts(account, ledger_tokens=None):
    # Reuse cost_amount.summary verdicts only. No rate lookup, list-price
    # substitution, conversion between currencies or allocation by activity.
    if (account.get("schema")!="amount-account/v1" or not _available(account) or
            account.get("isEstimate",True) is not True):
        return [_row("渠道金额","旧版未提供可核对的金额记录")]
    rows, totals, disputed = [],{},set()
    channels = _list(account.get("channels",[]))
    identifiers = set()
    for i,item in enumerate(channels):
        # The shipped subscription label contains a slash. Do not relax the
        # path filter for arbitrary source-supplied channel or member names.
        label = ("OpenCode Go/订阅模型" if item.get("id") == "opencode-go"
                 and item.get("label") == "OpenCode Go/订阅模型"
                 else _ledger_label(item.get("label")) or f"渠道 {i+1}")
        basis = item.get("billingType")
        cur = item.get("currency")
        amount = _number(item.get("amount"))
        missing = item.get("missingConfig",[])
        currency = isinstance(cur,str) and re.fullmatch("[A-Z]{3}",cur)
        tokens = _object(item.get("tokens")).get("total")
        rate = _number(item.get("perTokenRate"))
        duplicate = isinstance(item.get("id"),str) and item["id"] in identifiers
        if isinstance(item.get("id"),str):
            identifiers.add(item["id"])
        conflict = (basis=="subscription" and item.get("perTokenRate") is not None and
                    (not _count(tokens) or not tokens or rate is None or amount is None or
                     abs(rate*tokens-amount)>Decimal("0.0000005")+amount*Decimal("1e-15")))
        status = item.get("amountStatus")
        pending = ("amountStatus" in item and
                   (not isinstance(basis,str) or status not in _AMOUNT_STATUS.get(basis,())))
        unknown = account.get("unknownAmountChannels")
        unresolved = isinstance(unknown,list) and "id" in item and item["id"] in unknown
        allowed = (currency and isinstance(basis,str) and basis in _BASIS and missing==[] and amount is not None
                   and (amount==0 and item.get("isEstimate",False) is False if basis=="free"
                        else item.get("isEstimate",True) is True)
                   and not conflict and not duplicate and not pending and not unresolved)
        if currency and item.get("amount") is not None and not allowed:
            disputed.add(cur)
        if allowed:
            value = cur+" "+_fmt(amount)
            totals[cur] = totals.get(cur,Decimal(0))+amount
        elif conflict or duplicate:
            value = "摊销单价与金额不符" if conflict else "渠道重复，待核对"
        elif isinstance(missing,list) and missing:
            value = "待补"+ "、".join(dict.fromkeys(_MISSING.get(k,"计价资料") if isinstance(k,str) else "计价资料" for k in missing))
        elif _count(item.get("rows")) and item["rows"]==0 and amount is None and not item.get("creditsSessions"):
            value = "未见本期用量"
        else:
            value = "金额待核对"
        notes = [_BASIS.get(basis,"计价方式待核对") if isinstance(basis,str) else "计价方式待核对"]
        if _count(item.get("rows")):
            notes.append(f"{item['rows']} 行")
        if _count(tokens):
            notes.append(f"{tokens} 词元")
        if allowed and basis=="subscription" and rate is not None:
            notes.append("每词元 "+cur+" "+_fmt(rate))
            if item.get("amountStatus")=="月费摊销(账本期=摊销期,整月费摊账本期用量)":
                notes.append("整月费摊入账本期")
        credits = _number(item.get("creditsUsed"))
        if credits is not None:
            notes.append(_fmt(credits)+" 积分")
        recorded = _number(item.get("recordedSourceCostUsdPartial"))
        covered, count = item.get("recordedSourceCostRows"), item.get("rows")
        if recorded is not None and _count(covered) and _count(count) and 0<covered<=count:
            notes.append(f"来源记录 USD {_fmt(recorded)}（覆盖 {covered}/{count} 条，不计入渠道小计）")
        rows.append(_row(label,value,"，".join(notes)))
    stated = account.get("totalsByCurrencyComputedOnly")
    if isinstance(stated,dict):
        for cur,n in totals.items():
            prior = _number(stated.get(cur))
            if cur not in disputed and prior==n:
                rows.append(_row("已算渠道小计",cur+" "+_fmt(n),"仅含可核对金额"))
            elif cur not in disputed and prior is not None:
                rows.append(_row(cur+" 小计差额",cur+" "+_signed(n-prior),
                                 f"分项合计 {_fmt(n)} 减旧版小计 {_fmt(prior)}，暂不合计"))
            else:
                rows.append(_row(cur+" 小计","待核对","缺少同币种小计或存在冲突项"))
        if stated.keys()-totals.keys() or disputed-totals.keys():
            rows.append(_row("渠道小计","与旧版合计不符，暂不显示"))
    elif stated is not None:
        rows.append(_row("渠道小计","与旧版合计不符，暂不显示"))
    unknown = account.get("unknownAmountChannels")
    if isinstance(unknown,list) and 0<len(unknown)<=len(channels):
        rows.append(_row("尚未计价",f"{len(unknown)} 个渠道","已算小计不包含这些渠道"))
    unmatched = _object(account.get("unmatched"))
    if unmatched.get("rows"):
        n,units = unmatched["rows"], _object(unmatched.get("tokens")).get("total")
        value = f"{n} 行，{units} 词元" if _count(n) and _count(units) else "待核对"
        rows.append(_row("未匹配渠道",value,"请核对渠道配置，无法分摊到成员"))
    rec = _object(account.get("reconciliation"))
    # cost_amount.summary includes unmatched tokens in the layer. A zero
    # declared diff is insufficient if either source disagrees with its rows.
    parts = [_object(item.get("tokens")).get("total") for item in channels]
    if "unmatched" in account:
        parts.append(_object(unmatched.get("tokens")).get("total"))
    for field,diff,label in (("amountLayerTotalTokens","diff","计价层与用量账"),
                             ("sessionsLiveTotalTokens","sessionsVsLedgerDiff","会话窗口与用量账")):
        if field not in rec and diff not in rec:
            continue
        left,right = rec.get(field),rec.get("ledgerCountedTotalTokens")
        if not (_count(left) and _count(right) and type(rec.get(diff)) is int and left-right==rec[diff]):
            rows.append(_row(label,"差额待核对","旧表缺项或差值不符"))
            continue
        if ledger_tokens is not None and ledger_tokens!=right:
            rows.append(_row(label,"差额待核对",f"旧表记载用量 {right} 词元，用量账为 {ledger_tokens} 词元"))
            continue
        if field=="amountLayerTotalTokens" and (not all(map(_count,parts)) or sum(parts)!=left):
            rows.append(_row(label,"差额待核对","渠道与未匹配用量有缺项，或分项之和与计价层不符"))
            continue
        note = f"{left} 减 {right} 词元"
        if diff=="sessionsVsLedgerDiff" and left!=right:
            note += "，会话窗口滚动或刷新时差可能影响对比"
        rows.append(_row(label,_signed(Decimal(left-right))+" 词元",note))
    if _count(rec.get("ledgerBadRows")) and rec["ledgerBadRows"]:
        rows.append(_row("用量账异常",f"{rec['ledgerBadRows']} 行","未计入用量合计"))
    return rows


def _people(doc):
    rows = []
    records = doc.get("ledgerRows")
    if not _count(records) or not records:
        return [_row("按人账目","尚无可核对的账单行")]
    names = _object(doc.get("byPersonCostUsd",doc.get("byPerson")))
    if len(names)>200 or len(names)>records:
        return [_row("按人账目","条数待核对")]
    for i,(name,entry) in enumerate(names.items()):
        label = _ledger_label(name) or f"署名待核对 {i+1}"
        amount = entry.get("costUsd") if isinstance(entry,dict) else entry
        rows.append(_row(label,_usd(amount)))
    rows.append(_row("未能归属",_usd(doc.get("unknownCostUsd"))))
    return rows


def _lines(body):
    """Only the minimized, bounded projection from the browser. Never read a client path."""
    check(type(body) is dict and set(body)=={"op","name","size","sha256","data"} and
          body["op"]=="reconcile" and body["name"]=="cost-ledger.jsonl" and _count(body["size"]) and
          0<body["size"]<=_COPY_LIMIT and type(body["data"]) is str and
          len(body["data"])==4*((body["size"]+2)//3),_INVALID)
    try:
        raw = b64decode(body["data"],validate=True)
        check(len(raw)==body["size"] and sha256(raw).hexdigest()==body["sha256"]
              and b64encode(raw).decode()==body["data"],_INVALID)
        copy = _document(raw)
        check(set(copy)=={"schema","lines"} and copy["schema"]=="v9-charge-lines/v1",_INVALID)
        items = _list(copy["lines"],1024)
        prior = 0
        for item in items:
            check(_count(item.get("line")) and prior<item["line"]<=2048,_INVALID)
            prior = item["line"]
            if item.get("kind") in ("excluded","invalid"):
                check(set(item)=={"kind","line"},_INVALID)
                continue
            check(set(item)=={"line","kind","who","model","channel","costUsd","ts"} and
                  item["kind"] in ("named","unknown","hidden") and
                  (bool(item["who"]) and _ledger_label(item["who"])==item["who"] if item["kind"]=="named"
                   else item["who"]=="") and _ledger_label(item["model"])==item["model"] and
                  isinstance(item["channel"],str) and item["channel"] in _CHANNELS and
                  (item["ts"] is None or _at(item["ts"]) is not None) and
                  _number(item["costUsd"],1-2**53) is not None,_INVALID)
        return items
    except (ValueError,TypeError,KeyError,RecursionError,OverflowError):
        check(False,_INVALID)


def _statement(items, body, doc):
    """Compare only explicit USD charges with the original by-person USD ledger."""
    people,entries,skipped,invalid = {},[],0,[]
    net = Decimal(0)
    for item in items:
        kind,line = item["kind"],item["line"]
        if kind=="excluded":
            skipped += 1
            continue
        if kind=="invalid":
            invalid.append(line)
            continue
        key = (kind,item["who"])
        slot = people.setdefault(key,dict(index=len(people),net=Decimal(0),old=0.0,count=0,credits=0))
        amount = _number(item["costUsd"],1-2**53)
        net += amount
        slot["net"] += amount
        slot["old"] += float(item["costUsd"])  # original cost_by_person.py accumulation
        slot["count"] += 1
        slot["credits"] += int(amount<0)
        entries.append(dict(line=line,person=slot["index"],amount="USD "+_fmt(amount),credit=amount<0,
                            model=item["model"] or "模型待核",channel=_CHANNELS[item["channel"]],at=_at(item["ts"])))
    checks = [_row("计价行净额","USD "+_fmt(net) if entries else "没有可计价的行",
                   f"{len(entries)} 条明确记录美元金额，另有 {skipped} 条用量或估算未计入")]
    if invalid:
        numbers = "、".join(map(str,invalid[:8]))
        checks.append(_row("格式待核",f"{len(invalid)} 行未计入","原件行号 "+numbers+(" 等" if len(invalid)>8 else "")))
    names = doc.get("byPersonCostUsd",doc.get("byPerson"))
    count = doc.get("ledgerRows")
    usable = _count(count) and count>0 and isinstance(names,dict) and len(names)<=min(200,count)
    if usable:
        note = "快照可能还含其他来源的未署名账目"
        sources = _object(doc.get("sources"))
        match = re.fullmatch(r"rows=([0-9]{1,12}) bad=([0-9]{1,12})",str(sources.get("costLedger","")))
        if match and int(match[1])<=count:
            old = int(match[1])
            change = "本次计价行数相同" if old==len(entries) else f"本次计价行数变化 {_signed(Decimal(len(entries)-old))}"
            note = f"其中旧明细 {old} 行，其他来源 {count-old} 行。{change}"
        checks.append(_row("费用快照",f"共 {count} 行",note))
        for name in names:
            if _ledger_label(name) and ("named",name) not in people:
                people[("named",name)] = dict(index=len(people),count=0)
        if doc.get("unknownCostUsd") not in (None,0) and ("unknown","") not in people:
            people[("unknown","")] = dict(index=len(people),count=0)
    else:
        checks.append(_row("费用快照","尚无可对照的署名汇总","请核对 cost-live.json 的账单行数与署名"))
    groups = []
    for (kind,who),slot in people.items():
        label = who or ("未能归属" if kind=="unknown" else "已隐藏署名")
        previous = (doc.get("unknownCostUsd") if kind=="unknown" else names.get(who)) if usable and kind!="hidden" else None
        prior = _number(previous.get("costUsd") if isinstance(previous,dict) else previous,1-2**53)
        if not slot["count"]:
            groups.append(_row(label,"所选明细中未见","快照 USD "+_fmt(prior) if prior is not None else "快照金额待核对"))
            continue
        notes = [f"{slot['count']} 行"]
        if slot["credits"]:
            notes.append(f"含 {slot['credits']} 笔冲正")
        if kind=="hidden":
            notes.append("仅按隐藏行汇总，未匹配个人")
        elif prior is None:
            notes.append("缺少可比的快照金额")
        else:
            before = round(slot["old"],6) if kind=="unknown" else slot["old"]
            delta = prior-slot["net"]
            notes.append("快照 USD "+_fmt(prior))
            notes.append("按原口径金额相同" if not delta or Decimal(str(before))==prior
                         else "快照减明细 USD "+_signed(delta))
        groups.append(_row(label,"USD "+_fmt(slot["net"]),"，".join(notes)))
    return dict(sha256=body["sha256"],checks=checks,people=groups,entries=entries)


def _breakdown(account, *, estimate):
    # Two independent old reports. Even identical display names are not join keys.
    key = "byMember" if estimate else "byWhoModel"
    if key not in account:
        return []
    kind = "牌价估算" if estimate else "观测用量"
    invalid = [_row(kind,"明细待核对","请核对原快照的记录、条数和合计")]
    try:
        items = _list(account[key],200)
    except LegacyInvalid:
        return invalid
    rows, units, observations, amount = [],0,0,Decimal(0)
    for i,item in enumerate(items,1):
        total = item.get("totalTokens" if estimate else "total")
        n = item.get("days" if estimate else "rows")
        if not _count(total) or not _count(n) or not n:
            return invalid
        units += total
        observations += n
        name = _ledger_label(item.get("member" if estimate else "who")) or f"代号待核对 {i}"
        if estimate:
            price = _number(item.get("estimatedCostUsd"))
            if price is None:
                return invalid
            amount += price
            value, note = "USD "+_fmt(price),f"{n} 天，{total} 词元，按牌价估算，非实付"
        else:
            model = _ledger_label(item.get("model")) or "模型待核对"
            value, note = f"{total} 词元",f"{model}，{n} 条用量记录，不折算费用"
        rows.append(_row(kind+" · "+name,value,note))
    if estimate:
        # cost_ccusage rounds each member and the overall estimate separately.
        stated = _number(account.get("estimatedCostUsdTotal"))
        if (not items or observations>account["countedDayModelRows"] or stated is None or
                abs(amount-stated)>Decimal("0.00005")*(len(items)+1)):
            return invalid
        expected = account.get("totalTokens",units)
    else:
        count = account.get("countedRows",observations)
        if not _count(count) or count!=observations:
            return invalid
        expected = account["totals"]["total"]
    return rows if _count(expected) and expected==units else invalid


def _cost(doc, at):
    if not any(k in doc for k in ("ledgerRows","amountAccount","tokenAccount","costEstimate","activity","snapshotTotalsForReconciliation")):
        raise LegacyInvalid()
    snapshot = _object(doc.get("snapshotTotalsForReconciliation"))
    checked = _at(snapshot.get("checkedAt"))
    balance = snapshot.get("balanceUsd") if _available(snapshot) else None
    note = "余额时间待核对" if not checked or checked>at else "历史余额" if at-checked>_TTL else "余额核对时间"
    usage = [_row("中转余额",_usd(balance),note,checked)] if "snapshotTotalsForReconciliation" in doc else []
    activity = _object(doc.get("activity"))
    messages = activity.get("totalMessages")
    if _count(messages):
        usage.append(_row("消息活动",str(messages)+" 条","不折算费用"))
    tokens = _object(doc.get("tokenAccount"))
    details = []
    total = _object(tokens.get("totals")).get("total")
    known = tokens.get("schema")=="token-account/v1" and _available(tokens) and _count(total)
    if known:
        usage.append(_row("已记用量",str(total)+" 词元","累计记录，可能不完整"))
        details.extend(_breakdown(tokens,estimate=False))
        partial = _object(tokens.get("amount"))
        rows = partial.get("sourceCostUsdRows")
        count = tokens.get("countedRows",rows)
        if _count(rows) and _count(count) and 0<rows<=count:
            usage.append(_row("来源记录的费用",_usd(partial.get("sourceCostUsdRecordedPartial")),
                              f"仅覆盖 {rows} 条，不与旧账或估算相加"))
    elif "tokenAccount" in doc:
        usage.append(_row("已记用量","用量账待核对"))
    estimate = _object(doc.get("costEstimate"))
    count = estimate.get("countedDayModelRows")
    if (estimate.get("schema")=="cost-estimate/v1" and estimate.get("cost_source")=="price_map_estimate"
            and _count(count) and count and _available(estimate) and _available(_object(estimate.get("ingest")))):
        usage.append(_row("牌价估算",_usd(estimate.get("estimatedCostUsdTotal")),"单独参考，不计入渠道小计"))
        details.extend(_breakdown(estimate,estimate=True))
    elif "costEstimate" in doc and not (_count(count) and not count and _available(estimate)):
        usage.append(_row("牌价估算","估算记录待核对"))
    if not usage:
        usage.append(_row("用量记录","未提供"))
    groups = [dict(title="中转与用量", rows=usage)]
    activity_rows = []
    for i,(name,entry) in enumerate(_object(activity.get("byPerson")).items()):
        if i>=20:
            break
        count = _object(entry).get("messages")
        if _count(count):
            activity_rows.append(_row(_ledger_label(name) or f"署名待核对 {i+1}",f"{count} 条"))
    if activity_rows:
        groups.append(dict(title="按署名看消息活动量",rows=activity_rows))
    groups.append(dict(title="旧账署名（美元）",rows=_people(doc)))
    account = _object(doc.get("amountAccount"))
    amounts = _amounts(account,total if known else None) if "amountAccount" in doc else []
    if amounts:
        groups.append(dict(title="渠道估算",rows=amounts))
    if details:
        groups.append(dict(title="按旧代号看用量与牌价",rows=details))
    return groups


def _source(root, file, field, project, at):
    try:
        data = read_snapshot(root,file)
        if data is None:
            return dict(state="missing",at=None,groups=[])
        stamp = _at(data.get(field))
        if (not _available(data) or
                "_envelope" in data and _object(data["_envelope"]).get("source_ok") is not True):
            return dict(state="failed",at=stamp,groups=[])
        groups = project(data,at)
        recent = stamp and 0<=at-stamp<_TTL and not data.get("stale")
        deadline = stamp+_TTL if recent else at
        for key in ("generated_at","collector_heartbeat_at"):
            if key in data:
                recorded = _at(data[key])
                recent = recent and recorded and 0<=at-recorded<_TTL
                if recent:
                    deadline = min(deadline, recorded+_TTL)
        if "_envelope" in data:
            meta = data["_envelope"]
            updated = _at(meta.get("updated_at"))
            ttl = meta.get("ttl_sec")
            writer = "refresh" if field=="fetched_at" else "cost_refresh"
            recent = (recent and meta.get("schema")=="console-envelope/v1" and meta.get("writer_id")==writer
                      and meta.get("mode")=="live" and _count(meta.get("seq")) and meta["seq"]>0
                      and updated and _count(ttl) and 0<ttl<=900 and 0<=at-updated<ttl*1000)
            if recent:
                deadline = min(deadline,updated+ttl*1000)
        state = "snapshot" if recent else "historical"
        return dict(state=state,at=stamp,groups=groups,
                    **(dict(validUntil=deadline) if recent and field=="fetched_at" else {}))
    except LegacyInvalid:
        return dict(state="invalid",at=None,groups=[])


def handle(service, body):
    if getattr(service.host,"personal_space",False) is not True:
        raise Refusal("PERSONAL_SPACE_REQUIRED")
    from .snapshot_selection import _owner
    host, wb, book, binding = _owner(service)
    session = wb.session
    root = getattr(wb,"legacy_source",None)
    selection = _lines(body) if body is not None and body!={} else None
    result = dict(version=1,actionAllowed=False,connected=root is not None,readAt=now(),
                  matchScope=sha256(("zhan-billing-space/v1:"+binding).encode()).hexdigest())
    snapshot = {}
    def costs(doc,at):
        nonlocal snapshot
        groups = _cost(doc,at)
        snapshot = doc
        return groups
    if root is not None:
        folder = None if type(root) is Selection else source_directory(root).stat()
        at = result["readAt"]
        result["quota"] = _source(root,"quota-live.json","fetched_at",_quota,at)
        result["cost"] = _source(root,"cost-live.json","generatedAt",costs,at)
    if selection is not None:
        result["ledger"] = _statement(selection,body,snapshot)
    owner = _owner(service)
    check(owner[0] is host and owner[1] is wb and owner[2] is book and owner[3]==binding and wb.session==session
          and root is getattr(wb,"legacy_source",None)
          and (root is None or folder is None or samestat(folder,source_directory(root).stat())),
          "旧版来源已变更，请重新读取。")
    return result
