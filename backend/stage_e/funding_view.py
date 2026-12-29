"""Personal, read-only projection of quota-live and cost-live. No provider calls."""
from decimal import Decimal
from os.path import samestat
import re

from batch2_protocol import Refusal
from .channel_desk import _at, _text
from .dialogue_store import check, now
from .legacy_source import LegacyInvalid, Selection, _sensitive, read_snapshot, source_directory

_PROVIDERS = {"minimax":"MiniMax", "glm":"GLM", "opencode-go":"OpenCode Go", "qoder":"Qoder",
              "qoder-cn":"Qoder 国内版", "kimi":"Kimi", "zcode":"ZCode", "antigravity":"Antigravity"}
_WINDOWS = {"rolling":"滚动窗口","weekly":"本周","monthly":"本月","limit_5h":"5 小时",
            "limit_7d":"7 天","limit_month_total":"本月","credits":"积分"}
_BASIS = {"subscription":"月费摊销估算", "metered":"按配置实价估算", "credits":"积分折算估算", "free":"免费"}
_MISSING = {"monthlyFee":"实付月费","monthlyCreditsAllowance":"月积分额度","input":"输入单价","output":"输出单价",
            "cacheRead":"缓存读取单价","cacheWrite":"缓存写入单价","reasoning":"推理单价"}
_TTL = 900_000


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


def _label(value, fallback):
    name = _text(value,40)
    return name if re.fullmatch(r"[一-龥a-zA-Z0-9 ·（）()._-]{1,40}",name) else fallback


def _row(name, value, note="", at=None):
    return dict(name=name,value=value,note=note,at=at)


def _object(value):
    return value if isinstance(value,dict) else {}


def _list(value, limit=100):
    if not isinstance(value,list) or len(value)>limit or not all(isinstance(x,dict) for x in value):
        raise LegacyInvalid()
    return value


def _lane(provider, lane, at):
    # quota.py uses unlike units for different providers. Never infer a currency,
    # a reset epoch unit or a spendable balance from a percentage.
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
        if (total is not None and (any(n is not None and n>total for n in nums[:2]) or
                left is not None and used is not None and left+used!=total)):
            value = "额度不一致，待核对"
        else:
            value = "，".join(s+_fmt(n) for s,n in zip(("剩余 ","已用 ","总额 "),nums) if n is not None) or value
    else:
        if provider=="glm":
            title = "本周" if lane.get("unit")==6 else "额度窗口"
            used = _number(lane.get("percentage"),0,100)
            left = _number(lane.get("remain_pct"),0,100)
        elif provider=="kimi":
            part = _number(lane.get("used_ratio"),0,1)
            used,left = (part*100 if part is not None else None),None
        elif provider=="antigravity":
            title = "本周" if isinstance(window,str) and "Weekly" in window else "5 小时" if isinstance(window,str) and "Five Hour" in window else title
            used,left = None,_number(lane.get("remain_pct"),0,100)
        else:
            used,left = _number(lane.get("used_pct"),0,100),None
        if used is not None and left is not None and abs(used+left-100)>Decimal("0.000001"):
            value = "占比不一致，待核对"
        elif used is not None or left is not None:
            remain = 100-used if used is not None else left
            value = "剩余 "+_fmt(remain)+"%，已用 "+_fmt(100-remain)+"%"
    yield _row(title,value,note,end)


def _quota(doc, at):
    rows,seen = [],set()
    pending = _object(doc.get("pending"))
    for provider in _list(doc.get("providers"),32):
        key = provider.get("provider")
        if not isinstance(key,str) or not key or key in seen:
            raise LegacyInvalid()
        seen.add(key)
        label = _PROVIDERS.get(key,"其他渠道")
        # Older snapshots omit status on success. A contradictory explicit
        # failure must take precedence over a stale ok flag and cached lanes.
        status = provider.get("status", "ok")
        if provider.get("ok") is not True or key in pending or status != "ok":
            message = {"pending_registration":"待登记只读凭证", "unavailable":"当前环境缺少可用的只读连接器",
                       "skipped":"已跳过，未读取额度"}.get(status if isinstance(status,str) else None)
            rows.append(_row(label,message or "旧版未读到额度，请核对连接或权限"))
            continue
        lanes = _list(provider.get("lanes",[]),16)
        if not lanes:
            rows.append(_row(label,"未提供可识别的额度"))
        for index,lane in enumerate(lanes):
            model = _label(lane.get("model"),"") if key in ("minimax","antigravity") else ""
            tag = model if model and model!="general" else str(index+1) if len(lanes)>1 else ""
            for row in _lane(key,lane,at):
                row["name"] = " ".join(filter(None,[label,tag,row["name"]]))
                rows.append(row)
    for key in sorted(_PROVIDERS.keys() & (pending.keys()-seen)):
        rows.append(_row(_PROVIDERS[key],"待核对只读连接"))
    return [dict(title="订阅额度",rows=rows)] if rows else []


def _amounts(account):
    # Reuse cost_amount.summary verdicts only. No rate lookup, list-price
    # substitution, conversion between currencies or allocation by activity.
    if account.get("schema")!="amount-account/v1" or account.get("ok") is False:
        return [_row("渠道金额","旧版未提供可核对的金额记录")]
    rows, totals = [],{}
    for i,item in enumerate(_list(account.get("channels",[]))):
        # The shipped subscription label contains a slash. Do not relax the
        # path filter for arbitrary source-supplied channel or member names.
        label = ("OpenCode Go/订阅模型" if item.get("id") == "opencode-go"
                 and item.get("label") == "OpenCode Go/订阅模型"
                 else _label(item.get("label"),f"渠道 {i+1}"))
        basis = item.get("billingType")
        cur = item.get("currency")
        amount = _number(item.get("amount"))
        missing = item.get("missingConfig",[])
        allowed = (isinstance(cur,str) and re.fullmatch("[A-Z]{3}",cur) and
                   isinstance(basis,str) and basis in _BASIS and not missing and amount is not None
                   and (amount==0 if basis=="free" else item.get("isEstimate",True) is True))
        if allowed:
            value = cur+" "+_fmt(amount)
            totals[cur] = totals.get(cur,Decimal(0))+amount
        elif isinstance(missing,list) and missing:
            value = "待补"+ "、".join(dict.fromkeys(_MISSING.get(k,"计价资料") if isinstance(k,str) else "计价资料" for k in missing))
        else:
            value = "金额待核对"
        notes = [_BASIS.get(basis,"计价方式待核对") if isinstance(basis,str) else "计价方式待核对"]
        tokens = _object(item.get("tokens")).get("total")
        if _count(tokens):
            notes.append(f"{tokens} 词元")
        credits = _number(item.get("creditsUsed"))
        if credits is not None:
            notes.append(_fmt(credits)+" 积分")
        recorded = _number(item.get("recordedSourceCostUsdPartial"))
        covered, count = item.get("recordedSourceCostRows"), item.get("rows")
        if recorded is not None and _count(covered) and _count(count) and 0<covered<=count:
            notes.append(f"来源记录 USD {_fmt(recorded)}（覆盖 {covered}/{count} 条，不计入渠道小计）")
        rows.append(_row(label,value,"，".join(notes)))
    stated = account.get("totalsByCurrencyComputedOnly")
    if isinstance(stated,dict) and {k:_number(v) for k,v in stated.items()}==totals:
        for cur,n in totals.items():
            rows.append(_row("已算渠道小计",cur+" "+_fmt(n),"仅含可核对金额"))
    elif stated is not None:
        rows.append(_row("渠道小计","与旧版合计不符，暂不显示"))
    if _object(account.get("reconciliation")).get("diff") not in (None,0) or _object(account.get("unmatched")).get("rows"):
        rows.append(_row("用量覆盖","部分用量未匹配，请核对"))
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
        label = _label(name,"")
        if not label or label.lower() in ("unknown","none","null","未记录","未知"):
            label = f"署名待核对 {i+1}"
        amount = entry.get("costUsd") if isinstance(entry,dict) else entry
        rows.append(_row(label,_usd(amount)))
    rows.append(_row("未能归属",_usd(doc.get("unknownCostUsd"))))
    return rows


def _alias(value, fallback):
    label = _label(value,"")
    if label.lower() in ("","unknown","none","null","未记录","未知") or _sensitive(label):
        return fallback
    return label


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
        name = _alias(item.get("member" if estimate else "who"),f"代号待核对 {i}")
        if estimate:
            price = _number(item.get("estimatedCostUsd"))
            if price is None:
                return invalid
            amount += price
            value, note = "USD "+_fmt(price),f"{n} 天，{total} 词元，按牌价估算，非实付"
        else:
            model = _alias(item.get("model"),"模型待核对")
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
    balance = snapshot.get("balanceUsd") if "error" not in snapshot else None
    note = "余额时间待核对" if not checked or checked>at else "历史余额" if at-checked>_TTL else "余额核对时间"
    usage = [_row("中转余额",_usd(balance),note,checked)]
    activity = _object(doc.get("activity"))
    messages = activity.get("totalMessages")
    if _count(messages):
        usage.append(_row("消息活动",str(messages)+" 条","不折算费用"))
    tokens = _object(doc.get("tokenAccount"))
    details = []
    total = _object(tokens.get("totals")).get("total")
    if tokens.get("schema")=="token-account/v1" and tokens.get("ok") is not False and _count(total):
        usage.append(_row("已记用量",str(total)+" 词元","累计记录，可能不完整"))
        details.extend(_breakdown(tokens,estimate=False))
        partial = _object(tokens.get("amount"))
        rows = partial.get("sourceCostUsdRows")
        if _count(rows) and rows:
            usage.append(_row("来源记录的费用",_usd(partial.get("sourceCostUsdRecordedPartial")),
                              f"仅覆盖 {rows} 条，不与旧账或估算相加"))
    estimate = _object(doc.get("costEstimate"))
    count = estimate.get("countedDayModelRows")
    if (estimate.get("schema")=="cost-estimate/v1" and estimate.get("cost_source")=="price_map_estimate"
            and _count(count) and count and estimate.get("ok") is not False):
        usage.append(_row("牌价估算",_usd(estimate.get("estimatedCostUsdTotal")),"单独参考，不计入渠道小计"))
        details.extend(_breakdown(estimate,estimate=True))
    groups = [dict(title="中转与用量", rows=usage)]
    activity_rows = []
    for i,(name,entry) in enumerate(_object(activity.get("byPerson")).items()):
        if i>=20:
            break
        count = _object(entry).get("messages")
        if _count(count):
            activity_rows.append(_row(_label(name,f"署名待核对 {i+1}"),f"{count} 条"))
    if activity_rows:
        groups.append(dict(title="按署名看消息活动量",rows=activity_rows))
    groups.append(dict(title="旧账署名（美元）",rows=_people(doc)))
    account = _object(doc.get("amountAccount"))
    amounts = _amounts(account)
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
        if (data.get("refreshFailed") or data.get("ok") is False or
                "_envelope" in data and _object(data["_envelope"]).get("source_ok") is not True):
            return dict(state="failed",at=stamp,groups=[])
        groups = project(data,at)
        recent = stamp and 0<=at-stamp<=_TTL and not data.get("stale")
        if "_envelope" in data:
            meta = data["_envelope"]
            updated = _at(meta.get("updated_at"))
            ttl = meta.get("ttl_sec")
            writer = "refresh" if field=="fetched_at" else "cost_refresh"
            recent = (recent and meta.get("schema")=="console-envelope/v1" and meta.get("writer_id")==writer
                      and meta.get("mode")=="live" and _count(meta.get("seq")) and meta["seq"]>0
                      and updated and _count(ttl) and 0<ttl<=900 and 0<=at-updated<=ttl*1000)
        state = "snapshot" if recent else "historical"
        return dict(state=state,at=stamp,groups=groups)
    except LegacyInvalid:
        return dict(state="invalid",at=None,groups=[])


def handle(service, body):
    if getattr(service.host,"personal_space",False) is not True:
        raise Refusal("PERSONAL_SPACE_REQUIRED")
    check(body is None or body=={})
    service.check()
    root = getattr(service.host.workbench,"legacy_source",None)
    result = dict(version=1,actionAllowed=False,connected=root is not None,readAt=now())
    if root is not None:
        folder = None if type(root) is Selection else source_directory(root).stat()
        at = result["readAt"]
        result["quota"] = _source(root,"quota-live.json","fetched_at",_quota,at)
        result["cost"] = _source(root,"cost-live.json","generatedAt",_cost,at)
        check(root==getattr(service.host.workbench,"legacy_source",None) and (folder is None or samestat(folder,source_directory(root).stat())),
              "旧版来源已变更，请重新读取。")
    service.check()
    return result
