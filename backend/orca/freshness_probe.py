#!/usr/bin/env python3
"""真相链新鲜度探针 (P0, 2026-12-18): 入口数据断没断, 一查便知, 断了大声报。

查什么 (端到端, 不是只看一个文件):
  sessions/feed/镜像/快照/已发布快照/snapshot_loop 心跳 的生成时间年龄
  (默认 >120 秒 = alarm, 未来时间戳 = alarm);
  三处人数对不对得上 (sessions counts.running vs feed dataStatus.running
  vs 快照 working.sessionsRunning);
  sessions 是不是旧链版式 (缺 unverified/active 字段 = 旧 collector 抢写污染,
  时间戳再新也 alarm——2026-12-18 14:01Z 旧链复活就是这样骗过过期明标的);
  单写者: /proc 里 collector.py --watch 进程数 (>1 alarm, 旧路径 alarm,
  0 个 warn——数据马上会过期);
  workers 登记真源: running/expired/finished 计数, 过期未 finish 的 warn 点名;
  零人在干但有落盘活动 warn (2026-12-19 干活零人: 有活在干没人登记,
  工程台显示零人; 活动不算人数, 但零登记+有活动必须报警催登记);
  部分漏登记 warn (刑部条件5: 已有路登记、其余活动条目对不上任何
  登记名/任务也 warn 点名; 比对按活动时刻筛时间相关登记——在干路与
  刚交付路的活动尾巴算已登记, 交付后又落盘/古代登记不掩盖新活动——
  标题先剥证据/复审/部门等写法后缀、中文数字归一, 再子串或长公共
  子串比对, 批次号不同或 A/B 路由不同不许模糊吞掉真漏登记;
  活动仍不算人数);
  dashboard/quota/seat-bindings 三面供给年龄 (高标准验收7 返工:
  与 120 秒判据对齐, >max_age warn; 只以文件内 generatedAt 计龄,
  不以 mtime 计——拷贝刷新 mtime 不等于内容恢复, generatedAt 缺失/
  不可解析/在未来一律 warn 不假绿; dashboard 面另查分片 partial/
  failedShards 与 oldestShardAgeSec>1200 秒 warn——generatedAt 是
  合并时刻, 单片停滞时只查它会假绿, 高标准验收8返工条件2);
  context 供给年龄 (>600 秒 warn, 靠 refresh/watchdog 供给,
  停更不等于干活链断, 但要看得见);
  bot-quota 席位投影 (2026-12-19 稳定收口条件2: checkedAt >600 秒、
  public 同源副本 checkedAt 与 data 版不一致、或 stale 明标, 均 warn
  点名——此前席位层停 94 分钟/public 停 20 小时探针看不见)。

用法:
  freshness_probe.py              # JSON 输出 + 写 backend/data/freshness-live.json
  freshness_probe.py --human      # 人话版
  freshness_probe.py --max-age 120
  freshness_probe.py --selftest   # 临时夹具自测, 不动真数据
退出码: 0 全好 / 1 有 warn / 2 有 alarm。尚书巡检/宿主定时调用它,
退出码非 0 就是报警; 本脚本自己不常驻、不改任何数据 (只写自己的探针结果,
该文件在 backend/data/ 下, 已被 .gitignore 排除, 不入公开仓)。
路径口径与 refresh.py 一致, 同一组环境变量覆盖
(CONSOLE_DATA_DIR / CONSOLE_SPACE_WORK / CONSOLE_SPACE_SESSIONS /
 CONSOLE_SPACE_FEED / WORKERS_LIVE)。
"""
import argparse, json, os, posixpath, re, sys, tempfile, time
from datetime import datetime, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
if __package__:
    from . import freshness_core as _core
else:
    # Also support direct invocation under python -I and runpy.run_path.
    sys.path.insert(0, str(HERE))
    try:
        import freshness_core as _core
    finally:
        sys.path.pop(0)
parse_ts = _core.parse_ts
BACKEND = HERE.parent
DATA = Path(os.environ.get("CONSOLE_DATA_DIR", BACKEND / "data"))
SPACE_WORK = Path(os.environ.get("CONSOLE_SPACE_WORK",
    str(Path.home() / "workspace/goals/second-chance/work")))
SPACE_SESSIONS = Path(os.environ.get("CONSOLE_SPACE_SESSIONS",
    SPACE_WORK / "orca-trial/sessions-live.json"))
SPACE_FEED = Path(os.environ.get("CONSOLE_SPACE_FEED",
    SPACE_WORK / "u05-space-feed.json"))
# dashboard 分片最旧片年龄 warn 阈值: 正常轮扫 16 片×写间隔约50-55s,
# 峰值约800-900s(13-15分钟, 实测749.9s 仍增长); 1200s 留约300s 余量,
# 超过即轮扫停滞/持续失败, generatedAt 再新也 warn 不假绿。
DASHBOARD_OLDEST_SHARD_WARN_SEC = 1200


def default_paths():
    return {
        "sessions": SPACE_SESSIONS,
        "feed": SPACE_FEED,
        "mirror": DATA / "sessions-live.json",
        "snapshot": DATA / "console-snapshot.json",
        "published": BACKEND.parent / "public/console-snapshot.json",
        "snapshotLoop": DATA / "snapshot-loop-live.json",
        "workers": Path(os.environ.get("WORKERS_LIVE", DATA / "workers-live.json")),
        "quota": DATA / "quota-live.json",
        "dashboard": DATA / "dashboard-live.json",
        "seatBindings": DATA / "seat-bindings.json",
        "context": DATA / "context-live.json",
        "botQuota": DATA / "bot-quota-live.json",
        "botQuotaPublished": BACKEND.parent / "public/bot-quota-live.json",
        # 空间 DB: ingest/refreshFromWorkspace 送达的落点。宿主文件再新,
        # 送达断了用户看到的还是旧的 (2026-12-18 实测 DB 停 22:41 而
        # cron 每 2 分钟 spawn 成功), 必须端到端查到这一站。
        "spaceDb": Path(os.environ.get("CONSOLE_SPACE_DB",
            str(Path.home() / "workspace/ts-spaces/"
                "u05-gong-cheng-kong-zhi-tai/app.db"))),
    }


def load(p):
    try:
        return json.loads(Path(p).read_text(encoding="utf-8")), None
    except FileNotFoundError:
        return None, "文件不存在"
    except Exception as e:
        return None, f"读不了/形状不对: {e}"


def scan_writers():
    """活着的 collector --watch 进程 [(pid, cmdline)]。"""
    out = []
    for d in Path("/proc").iterdir():
        if not d.name.isdigit() or int(d.name) == os.getpid():
            continue
        try:
            cmd = (d / "cmdline").read_bytes().replace(b"\0", b" ").decode(
                "utf-8", "replace").strip()
        except OSError:
            continue
        if "collector.py" in cmd and "--watch" in cmd:
            out.append((int(d.name), cmd))
    return sorted(out)


_DEPT = r"(?:刑部|门下|兵部|工部|礼部|吏部|尚书|中书|太子)"
_REVIEW = r"(?:终复审|复审|审查|复核|独立审|审)"


def _core_title(s):
    """剥活动标题/登记名的写法差异: 证据/复审/部门后缀、审查前缀、日期尾。

    只剥不带任务信息的套话 (如「续批19-A证据」「刑部终复审稳定收口13」
    「加速学习10-刑部审」), 返工/急修等实义后缀保留; 剥后不足 2 字不剥。
    """
    s = re.sub(r"[-·]20\d{6}$", "", str(s or "").strip())
    for _ in range(3):
        prev = s
        s = re.sub(r"^[-·\s]+|[-·\s]+$", "", s)
        m = re.match(rf"^{_DEPT}?{_REVIEW}(.+)$", s)
        if m and len(m.group(1)) >= 2:
            s = m.group(1)
        for pat in (rf"[-·]{_DEPT}{_REVIEW}?$",
                    r"[-·]?(?:证据|施工|任务书|终复审|复审|审查|复核|独立审|报告|总结)$"):
            m = re.search(pat, s)
            if m and m.start() >= 2:
                s = s[:m.start()]
        if s == prev:
            break
    return s


_CN_DIGIT = {"一": 1, "二": 2, "三": 3, "四": 4, "五": 5,
             "六": 6, "七": 7, "八": 8, "九": 9}


def _norm_key(s, strip_affix=True):
    """比对规范化: 全角转半角、中文数字归一 (十二=12)、去标点空白、小写。"""
    s = _core_title(s) if strip_affix else str(s or "")
    s = "".join(chr(ord(c) - 0xFEE0) if "！" <= c <= "～" else c for c in s)
    s = re.sub(r"([一二三四五六七八九])十([一二三四五六七八九])?",
               lambda m: str(_CN_DIGIT[m.group(1)] * 10
                             + _CN_DIGIT.get(m.group(2), 0)), s)
    s = re.sub(r"十([一二三四五六七八九])",
               lambda m: str(10 + _CN_DIGIT[m.group(1)]), s)
    s = s.replace("十", "10")
    for cn, d in _CN_DIGIT.items():
        s = s.replace(cn, str(d))
    # 路由甲乙丙丁归一成 abcd (数字/分隔符后+任意中文/分隔/结尾才算
    # 路由, 与 _route_of 同口径, 不枚举套话后缀): 「加速学习11甲施工」
    # 与登记「学习11A路」、「工部前端十二甲」与「加速前端12-A」、
    # 「稳定收口14-乙返工」与「-B返工」写法差不再误报。
    s = re.sub(r"(?:(\d)[-·_]?|[-·_])([甲乙丙丁])"
               r"(?=$|[-·_\s]|[\u4e00-\u9fff])",
               lambda m: (m.group(1) or "")
               + "abcd"["甲乙丙丁".index(m.group(2))], s)
    return re.sub(r"[^\w]+", "", s).lower()


def _route_of(texts):
    """A/B 路由标记 (甲乙丙丁/-A/A路/返工A/id 里 -a-), 无则 None。

    路由是区分并发路的硬信息: A 路活动不许被 B 路登记模糊吞掉。
    结构判定, 不枚举套话后缀 (刑部复审稳定收口14 二次封驳: 后缀表
    必然漏 -B返工/-B水位/-乙返工/路B返工/返工B 等真实写法):
    分隔符 [-·_] 后 [A-D] 且其后为中文、数字+中文、分隔符或结尾
    即路由; 数字后裸 [A-D] (12A/14A工部)、路[A-D] 同口径认;
    甲乙丙丁前须数字或分隔符、后跟任意中文/分隔/结尾即路由;
    (返工|急修)[A-D]、复审[A-D] 结尾认路由。字母后跟 ASCII 字母
    不认, 防误认英文词 (-data 的 d 后跟 a、-context 的 c 后跟 o)。
    """
    cn = r"[\u4e00-\u9fff]"
    tail = rf"(?=$|[-·_]|{cn}|\d+{cn})"  # 路由字母后须中文/数字+中文/分隔/结尾
    for raw in texts:
        s = str(raw or "").strip()
        m = re.search(r"(?:[\d一二三四五六七八九十]|[-·_])([甲乙丙丁])"
                      rf"(?=$|[-·_\s]|{cn})", s)
        if m:
            return "abcd"["甲乙丙丁".index(m.group(1))]
        m = (re.search(rf"[-·_]([A-Da-d]){tail}", s)
             or re.search(rf"路([A-Da-d]){tail}", s)
             or re.search(r"(?:返工|急修)([A-Da-d])\d?$", s)
             or re.search(rf"(?:复审|审查|审)([A-Da-d]){tail}", s)
             or re.search(rf"\d([A-Da-d]){tail}", s)
             or re.search(rf"(?:^|[\d\s\-·_])([A-Da-d])路{tail}", s))
        if m:
            return m.group(1).lower()
    return None


def _digit_groups(norm):
    """规范化串的全部数字组 (批次号等), 剥 20\\d{6} 日期前缀。

    日期前缀标题「20261219稳定收口13」与「20261219稳定收口14」
    首组同为日期, 剥掉后比全部数字组才分得开 13/14
    (刑部审稳定收口14 封驳点3)。
    """
    return re.findall(r"\d+", re.sub(r"^20\d{6}", "", norm))


def _lcs_len(a, b):
    """最长公共子串长度 (标题/登记名都很短, DP 足够)。"""
    best, prev = 0, [0] * (len(b) + 1)
    for ca in a:
        cur = [0] * (len(b) + 1)
        for j, cb in enumerate(b, 1):
            if ca == cb:
                cur[j] = prev[j - 1] + 1
                best = max(best, cur[j])
        prev = cur
    return best


def _activity_covered(title, t_act, workers):
    """活动条目是否被某条时间相关的登记覆盖 (已登记/刚交付尾巴)。

    时间相关: 登记开始不晚于活动后 600 秒 (登记滞后宽限), 且未在
    活动前 300 秒以上就已 finish——交付后又落盘是新活动, 古代登记
    (如昨天的「刑部」) 不掩盖今天的漏登记。未 finish 的登记另须
    heartbeatAt 不早于活动前 600 秒, startedAt 缺失/不可解析一律
    不覆盖 (刑部审稳定收口14 封驳点2: 古代未收工/缺时间戳登记不
    永久掩盖, 宁可 warn 不假绿)。标题比对: 规范化后相等/子串
    (短边 >=3, 通用短名如「刑部」不单独算覆盖; k in 标题型子串
    另须 len(k) >= 60% 标题, 通用短名如「Muse」不吞
    muse-strategy), 或长公共子串 >=4 且占标题 >=60% 的模糊比对;
    子串与模糊同守批次: 标题带数字组时命中的 key 须含全部相同
    数字组 (剥日期前缀后比, 无数字的通用 key 不覆盖带批次标题,
    如登记名「稳定收口」不覆盖「稳定收口13」); 模糊另守路由:
    标题带路由时登记路由必须相同。路由两边都已知且不同则该登记
    整体不覆盖 (封驳点1/3)。
    """
    nt = _norm_key(title)
    if not nt:
        return True
    t_route = _route_of([title])
    t_digits = _digit_groups(nt)
    for w in workers:
        started = parse_ts(w.get("startedAt"))
        if started is None or started > t_act + 600:
            continue
        finished = parse_ts(w.get("finishedAt"))
        if finished is not None:
            if finished < t_act - 300:
                continue
        else:
            heartbeat = parse_ts(w.get("heartbeatAt"))
            if heartbeat is None or heartbeat < t_act - 600:
                continue
        w_route = _route_of([w.get("name"), w.get("task"), w.get("id")])
        if t_route and w_route and t_route != w_route:
            continue
        keys = [_norm_key(w.get("name")), _norm_key(w.get("task")),
                _norm_key(w.get("id"), strip_affix=False)]
        for k in keys:
            if len(k) < 2:
                continue
            if k == nt:
                return True
            if t_digits and not all(g in _digit_groups(k)
                                    for g in t_digits):
                continue
            if min(len(k), len(nt)) >= 3 and (
                    nt in k or (k in nt and len(k) >= 0.6 * len(nt))):
                return True
            if t_route and w_route != t_route:
                continue
            lcs = _lcs_len(nt, k)
            if lcs >= 4 and lcs >= 0.6 * len(nt):
                return True
    return False


def _is_user_upload(session):
    """活动源文件在 workspace/user/ 下 = 用户上传/交来的文件, 不是路。

    稳定收口15: 绽上传指南 v2 落 workspace/user/files/, collector 把它
    当落盘活动, 探针报漏登记——用户文件不该靠补假登记清零, 按源路径
    排除。只认 sourceFile 规范化后含连续段 workspace/user; sourceFile
    缺失/不可解析不排除 (宁可 warn 不假绿), ../ 穿越先 normpath 折叠
    再判段, workspace/user/../frontend 不算用户上传。
    """
    src = session.get("sourceFile") if isinstance(session, dict) else None
    if not isinstance(src, str) or not src.strip():
        return False
    parts = posixpath.normpath(src.replace("\\", "/")).split("/")
    return any(parts[i:i + 2] == ["workspace", "user"]
               for i in range(len(parts) - 1))


def _additional_checks(docs, paths, now, max_age, add, age_check):
    hb = docs["snapshotLoop"]
    if hb is None:
        add("snapshotLoop", "warn", "快照循环心跳读不到, 仓库版快照供给状态未知")
    else:
        age_check("snapshotLoop", paths["snapshotLoop"], hb,
                  ["lastOkAt", "lastCycleAt"], max_age)
        if hb.get("stale"):
            add("snapshotLoopStale", "alarm",
                f"快照循环自报 stale, lastError={hb.get('lastError')}")

    # 三面供给年龄 (warn 级, 高标准验收7 返工): dashboard/quota/
    # seat-bindings 与 120 秒判据对齐 (>max_age warn)。只认文件内
    # generatedAt 计龄, 不回退 mtime——public/dist 拷贝会刷新 mtime
    # 而内容 generatedAt 不动, 以 mtime 计龄就是假新鲜 (刑部首审
    # 点名)。generatedAt 缺失/不可解析/在未来一律 warn, 不假绿。
    def supply_face(key, label):
        if key not in paths:
            add(key, "warn", f"探针未给 {label} 路径, 供给年龄未知")
            return
        doc = docs.get(key)
        if doc is None:
            add(key, "warn", f"{label}文件读不到, 供给年龄未知")
            return
        gen = doc.get("generatedAt")
        ts = parse_ts(gen)
        # dashboard 分片面(验收8条件2): partial/failedShards 非空或最旧片
        # 年龄超阈值, generatedAt 新鲜也不许 ok——合并时刻新不等于数据新
        dash_problems, dash_extra = [], {}
        if key == "dashboard":
            failed = doc.get("failedShards")
            oldest = doc.get("oldestShardAgeSec")
            dash_extra = {"partial": bool(doc.get("partial")),
                          "failedShards": failed if isinstance(failed, list) else [],
                          "oldestShardAgeSec": oldest}
            if doc.get("partial") or (isinstance(failed, list) and failed):
                dash_problems.append(
                    f"分片真扫未完整 partial={bool(doc.get('partial'))} "
                    f"failedShards={failed}")
            if isinstance(oldest, (int, float)) and not isinstance(oldest, bool) \
                    and oldest > DASHBOARD_OLDEST_SHARD_WARN_SEC:
                dash_problems.append(
                    f"最旧片年龄 oldestShardAgeSec={oldest} 秒 "
                    f"(上限 {DASHBOARD_OLDEST_SHARD_WARN_SEC} 秒, 正常峰值"
                    "约800-900秒), 轮扫停滞/持续失败")
        try:
            mtime_age = round(now - Path(paths[key]).stat().st_mtime, 1)
        except OSError:
            mtime_age = None
        if ts is None:
            add(key, "warn",
                f"{label}无可解析 generatedAt (={gen!r}), 年龄不可判定, "
                "不以 mtime 冒充新鲜", mtimeAgeSec=mtime_age)
        elif now - ts < -5:
            add(key, "warn",
                f"{label} generatedAt 在未来 {round(ts - now)} 秒 "
                f"(generatedAt={gen}), 时钟/版式有问题, 不判新鲜",
                ageSec=round(now - ts, 1), generatedAt=gen,
                mtimeAgeSec=mtime_age)
        elif now - ts > max_age:
            add(key, "warn",
                f"{label}已停更 {round(now - ts)} 秒 (上限 {max_age} 秒, "
                f"以 generatedAt={gen} 计龄; mtime 年龄 {mtime_age} 秒"
                "不作判据, 拷贝刷新不等于内容恢复), 供给未达判据",
                ageSec=round(now - ts, 1), generatedAt=gen,
                mtimeAgeSec=mtime_age)
        elif dash_problems:
            add(key, "warn",
                f"{label} generatedAt {round(now - ts)} 秒前虽新鲜, 但"
                + "; ".join(dash_problems) + ", 不判 ok 假绿",
                ageSec=round(now - ts, 1), generatedAt=gen,
                mtimeAgeSec=mtime_age, **dash_extra)
        else:
            add(key, "ok",
                f"{label}新鲜, generatedAt {round(now - ts)} 秒前 "
                f"(上限 {max_age} 秒)",
                ageSec=round(now - ts, 1), generatedAt=gen,
                mtimeAgeSec=mtime_age, **dash_extra)

    supply_face("dashboard", "dashboard 供给")
    supply_face("quota", "quota 供给")
    supply_face("seatBindings", "seat-bindings 供给")

    # context 供给年龄 (warn 级, 非三面判据): 靠 refresh/watchdog,
    # 不是干活链本身, 维持 >600 秒 warn 口径不擅改。
    doc = docs["context"]
    if doc is None:
        add("context", "warn", "context 供给文件读不到")
    else:
        ts = None
        for k in ("generatedAt", "updatedAt", "at"):
            ts = parse_ts(doc.get(k))
            if ts is not None:
                break
        if ts is None:
            try:
                ts = Path(paths["context"]).stat().st_mtime
            except OSError:
                ts = None
        if ts is None:
            add("context", "warn", "context 供给没有时间可查")
        elif now - ts > 600:
            add("context", "warn", f"context 供给已停更 {round(now - ts)} 秒 "
                                   f"(靠 refresh/watchdog 供给, 需补刷)",
                ageSec=round(now - ts, 1))
        else:
            add("context", "ok", f"context 供给新鲜, {round(now - ts)} 秒前",
                ageSec=round(now - ts, 1))

    # bot-quota 席位投影 (稳定收口条件2): 年龄/同源同步/stale 三判 warn
    bq = docs.get("botQuota")
    if "botQuota" not in paths:
        add("botQuota", "warn", "探针未给 bot-quota 路径, 席位额度供给未知")
    elif bq is None:
        add("botQuota", "warn", "bot-quota-live.json 读不到, 席位额度供给未知")
    else:
        bq_ts = parse_ts(bq.get("checkedAt"))
        bq_pub = docs.get("botQuotaPublished") or {}
        if bq_ts is None:
            add("botQuota", "warn", "bot-quota-live.json 无 checkedAt, 年龄不可判定")
        elif now - bq_ts > 600:
            add("botQuota", "warn",
                f"bot-quota 席位投影已停更 {round(now - bq_ts)} 秒 "
                f"(checkedAt={bq.get('checkedAt')}, quotaFetchedAt="
                f"{bq.get('quotaFetchedAt')}, 靠 snapshot_loop 每轮重算, 需查)",
                ageSec=round(now - bq_ts, 1))
        elif bq.get("stale"):
            add("botQuota", "warn",
                f"bot-quota 明标 stale: {bq.get('staleReason')}",
                ageSec=round(now - bq_ts, 1))
        elif bq_pub.get("checkedAt") != bq.get("checkedAt"):
            add("botQuota", "warn",
                f"public/bot-quota-live.json 未跟随同步 "
                f"(public checkedAt={bq_pub.get('checkedAt')} vs data "
                f"{bq.get('checkedAt')})",
                ageSec=round(now - bq_ts, 1))
        else:
            add("botQuota", "ok",
                f"bot-quota 席位投影新鲜, {round(now - bq_ts)} 秒前重算, "
                f"public 同步一致",
                ageSec=round(now - bq_ts, 1))


def probe(paths, writers, now=None, max_age=120):
    now = time.time() if now is None else now
    checks = []

    def add(name, level, detail, **kw):
        checks.append({"name": name, "level": level, "detail": detail, **kw})

    docs = {}
    for key in ("sessions", "feed", "mirror", "snapshot", "published",
                "snapshotLoop", "workers", "quota", "dashboard",
                "seatBindings", "context",
                "botQuota", "botQuotaPublished"):
        if key not in paths:  # 旧调用方/夹具未给 botQuota 路径: 明标未知不崩
            docs[key] = None
            continue
        docs[key], err = load(paths[key])
        if err and key in ("sessions", "feed"):
            docs[key] = None

    s_ts, counts, s_run = _core.probe(
        docs, now, max_age, add, paths=paths,
        modified=lambda path: Path(path).stat().st_mtime,
        extra=lambda age: _additional_checks(docs, paths, now, max_age, add, age))

    # 单写者
    if len(writers) > 1:
        add("singleWriter", "alarm",
            f"{len(writers)} 个 collector --watch 同时在写: "
            + "; ".join(f"pid{pid}" for pid, _ in writers))
    elif len(writers) == 1:
        pid, cmd = writers[0]
        if "console-attack" in cmd or "E-evidence" in cmd:
            add("singleWriter", "alarm",
                f"唯一写者是旧链 collector pid{pid}, 无 muse 源, 人数不可信")
        else:
            add("singleWriter", "ok", f"唯一写者 pid{pid}")
    else:
        add("singleWriter", "warn",
            "没有 collector 常驻在写, 数据将在 2 分钟内过期 "
            "(refresh.py --start-watch 拉起)")

    # workers 登记真源
    wdoc = docs["workers"]
    if wdoc is None or not isinstance(wdoc.get("workers"), list):
        add("workers", "alarm", "登记表读不到或形状不对, 在干人数真源断了")
    else:
        running, expired, finished = [], [], 0
        for w in wdoc["workers"]:
            if w.get("finishedAt"):
                finished += 1
                continue
            hb_ts = parse_ts(w.get("heartbeatAt") or w.get("startedAt"))
            if hb_ts is not None and now - hb_ts <= 600:
                running.append(w.get("name") or w.get("id"))
            else:
                expired.append(w.get("id"))
        add("workers", "ok" if not expired else "warn",
            f"登记真源: 在干 {len(running)} ({'、'.join(running) or '无'}), "
            f"心跳过期未收工 {len(expired)}"
            + (f" ({'、'.join(str(e) for e in expired)}, 派活方未 heartbeat/finish)"
               if expired else "")
            + f", 已收工 {finished}",
            running=running, expired=expired)
        # 两源对照 (刑部条件): 登记心跳 vs muse 会话口径不同可并存,
        # 但差值必须说出来, 不能长期对不上没人提。差>0 warn 不 alarm。
        # 对账按 sessions 快照时刻算登记在干数: 快照后才 finish/登记的路
        # 造成的时序差不是漏登记, 不滚动 warn; 快照时刻就对不上的差
        # (含外部真会话 busy 无登记) 照样 warn 点名。
        if isinstance(s_run, int):
            asof = len(running)
            if s_ts is not None:
                asof = 0
                for w in wdoc["workers"]:
                    started = parse_ts(w.get("startedAt"))
                    finished = parse_ts(w.get("finishedAt"))
                    hb = parse_ts(w.get("heartbeatAt") or w.get("startedAt"))
                    if started is not None and started > s_ts + 5:
                        continue
                    if finished is not None and finished <= s_ts:
                        continue
                    if hb is not None and hb < s_ts - 600:
                        continue
                    asof += 1
            diff = s_run - asof
            if diff == 0:
                add("workersVsSessions", "ok",
                    f"人数对照: sessions running={s_run} 与 workers 登记在干="
                    f"{asof} 一致"
                    + (f" (按快照时刻对账; 现在登记在干 {len(running)}, "
                       "差为快照后登记/收工的时序差)"
                       if asof != len(running) else ""),
                    sessionsRunning=s_run, workersRunning=len(running),
                    workersRunningAsof=asof)
            else:
                add("workersVsSessions", "warn",
                    f"人数对照: sessions running={s_run} 与 workers 登记在干="
                    f"{asof} 差 {diff:+d} (按快照时刻对账, 现在登记在干 "
                    f"{len(running)}; 口径不同: sessions 含外部真会话, "
                    f"workers 只认登记心跳; 差长期存在说明有路没登记/没心跳)",
                    sessionsRunning=s_run, workersRunning=len(running),
                    workersRunningAsof=asof)
        # 零人在干 + 有落盘活动 = 大概率有活在干没登记 (2026-12-19 零人
        # 事故形态)。活动不算人数不造假, 但必须 warn 催派活方补登记,
        # 不能让工程台安安静静显示零个人。真没人干活时活动也会在 30 分钟
        # 后自然消失, warn 随之解除。
        active_n = counts.get("active")
        if s_run == 0 and isinstance(active_n, int) and active_n > 0:
            add("zeroRunningWithActivity", "warn",
                f"在干人数=0 但有 {active_n} 条近30分钟落盘活动: 可能有路在干"
                "没登记/心跳过期 (活动证据不算人数); 派活方核对并补 "
                "workers.py register/run 登记, 真没人干则等活动过期自动解除",
                active=active_n)
        # 部分漏登记 (刑部条件5): running>0 时此前静默——已有 1 路登记、
        # 其余路漏登记不报警。活动条目 (state=active) 标题与时间相关
        # 登记 (在干 + 刚交付尾巴) 的名/任务/id 比对, 写法差异先规范化
        # (见 _activity_covered), 对不上的点名 warn。已交付尾巴/标题
        # 写法不同不再滚动误报; 交付后又落盘、批次/路由对不上、只有
        # 古代登记的活动仍报警, 不靠调阈值或补假登记掩盖。
        unmatched = []
        for s in (docs["sessions"] or {}).get("sessions") or []:
            if not isinstance(s, dict) or s.get("state") != "active":
                continue
            title = str(s.get("title") or s.get("name") or "")
            if not _norm_key(title):
                continue
            if _is_user_upload(s):
                continue  # 用户上传文件非路活动, 不催登记 (稳定收口15)
            t_act = parse_ts(s.get("lastActivityAt"))
            if t_act is None and isinstance(s.get("ageSec"), (int, float)):
                t_act = now - s["ageSec"]
            if t_act is None:
                t_act = s_ts if s_ts is not None else now
            if _activity_covered(title, t_act, wdoc["workers"]):
                continue
            unmatched.append(title)
        if unmatched:
            add("unregisteredActivity", "warn",
                f"{len(unmatched)} 条落盘活动对不上任何时间相关登记 "
                "(可能有路在干没登记, 部分漏登记此前静默; 已交付尾巴与"
                "标题写法差异已规范化比对): "
                + "、".join(unmatched[:5])
                + ("…" if len(unmatched) > 5 else "")
                + "; 派活方核对, 真在干补 workers.py register/run 登记, "
                  "已交付后又落盘的核对谁在续写 (活动不算人数)",
                unmatched=unmatched)

    # 空间送达落点: snapshot.updated 年龄 (cron 2 分钟 spawn + agent
    # 送达延迟, >300 秒 alarm / >180 秒 warn); console_live 两份单独
    # 点名 (sansheng 曾因 stages.count=null 被空间 schema 静默拒收,
    # DB 停在数小时前而宿主文件新鲜)。
    space_db = paths.get("spaceDb")
    if space_db is not None:
        try:
            import sqlite3
            conn = sqlite3.connect(f"file:{space_db}?mode=ro", uri=True)
            try:
                snap = json.loads(conn.execute(
                    "select payload from snapshot where id=1").fetchone()[0])
                live = {k: json.loads(v).get("generatedAt") for k, v in
                        conn.execute("select kind,payload from console_live")}
            finally:
                conn.close()
            ts = parse_ts(snap.get("updated"))
            if ts is None:
                add("spaceDb", "alarm", "空间 DB snapshot 没有 updated, 送达状态未知")
            elif now - ts > 300:
                add("spaceDb", "alarm",
                    f"空间 DB 已 {round(now - ts)} 秒没收到新数据 "
                    f"(snapshot.updated={snap.get('updated')}), "
                    "ingest/refreshFromWorkspace 送达断了或 agent 积压",
                    ageSec=round(now - ts, 1))
            elif now - ts > 180:
                add("spaceDb", "warn",
                    f"空间 DB {round(now - ts)} 秒没更新, 送达延迟偏大",
                    ageSec=round(now - ts, 1))
            else:
                add("spaceDb", "ok",
                    f"空间 DB 新鲜, {round(now - ts)} 秒前送达",
                    ageSec=round(now - ts, 1))
            for kind in ("realtime", "sansheng"):
                kts = parse_ts(live.get(kind))
                if kts is None or now - kts > 900:
                    add(f"spaceDb.{kind}", "warn",
                        f"空间 DB console_live.{kind} "
                        + ("没有时间" if kts is None else
                           f"已停更 {round(now - kts)} 秒")
                        + " (宿主文件新鲜而 DB 旧 = 送达被拒收/没送)",
                        ageSec=None if kts is None else round(now - kts, 1))
        except Exception as e:
            add("spaceDb", "warn", f"空间 DB 读不到 ({e}), 送达状态未知")

    level = ("alarm" if any(c["level"] == "alarm" for c in checks)
             else "warn" if any(c["level"] == "warn" for c in checks) else "ok")
    return {"schema": "freshness-probe/v1",
            "at": datetime.fromtimestamp(now, timezone.utc).strftime(
                "%Y-%m-%dT%H:%M:%SZ"),
            "level": level, "maxAgeSec": max_age,
            "writers": [{"pid": p, "cmd": c} for p, c in writers],
            "checks": checks}


def selftest():
    now = time.time()
    iso = lambda t: datetime.fromtimestamp(t, timezone.utc).strftime(
        "%Y-%m-%dT%H:%M:%SZ")

    def fixture(td, *, age=10, old_format=False, feed_run=1, writers=None):
        td = Path(td)
        counts = {"sessions": 3, "running": 1, "waiting": 0}
        if not old_format:
            counts.update({"unverified": 0, "active": 2})
        files = {
            "sessions": {"generatedAt": iso(now - age), "counts": counts},
            "feed": {"updatedAt": iso(now - age),
                     "dataStatus": {"running": feed_run}},
            "mirror": {"generatedAt": iso(now - age), "counts": counts},
            "snapshot": {"generatedAt": iso(now - age),
                         "working": {"sessionsRunning": 1}},
            "published": {"generatedAt": iso(now - age)},
            "snapshotLoop": {"lastOkAt": iso(now - age), "stale": False},
            "workers": {"workers": [{"id": "a", "name": "甲",
                                     "heartbeatAt": iso(now - 60)}]},
            "quota": {"generatedAt": iso(now - age)},
            "dashboard": {"generatedAt": iso(now - age)},
            "seatBindings": {"generatedAt": iso(now - age),
                             "summary": {"verified": 7, "onboarded": 7}},
            "context": {"generatedAt": iso(now - age)},
            "botQuota": {"checkedAt": iso(now - age), "stale": False,
                         "quotaFetchedAt": iso(now - age)},
            "botQuotaPublished": {"checkedAt": iso(now - age),
                                  "stale": False},
        }
        paths = {}
        for k, doc in files.items():
            p = td / f"{k}.json"
            p.write_text(json.dumps(doc), encoding="utf-8")
            paths[k] = p
        import sqlite3
        dbp = td / "app.db"
        conn = sqlite3.connect(dbp)
        conn.execute("create table snapshot (id int, payload text)")
        conn.execute("create table console_live (kind text, payload text)")
        conn.execute("insert into snapshot values (1, ?)",
                     (json.dumps({"updated": iso(now - age)}),))
        for kind in ("realtime", "sansheng"):
            conn.execute("insert into console_live values (?, ?)",
                         (kind, json.dumps({"generatedAt": iso(now - age)})))
        conn.commit()
        conn.close()
        paths["spaceDb"] = dbp
        return paths, ([(111, "python3 backend/collector/collector.py --watch 30")]
                       if writers is None else writers)

    with tempfile.TemporaryDirectory() as td:
        p, w = fixture(td)
        r = probe(p, w, now=now)
        assert r["level"] == "ok", r
    with tempfile.TemporaryDirectory() as td:  # 过期 >2 分钟必须 alarm
        p, w = fixture(td, age=300)
        r = probe(p, w, now=now)
        assert r["level"] == "alarm", r
        assert any(c["name"] == "sessions" and c["level"] == "alarm"
                   for c in r["checks"])
    with tempfile.TemporaryDirectory() as td:  # 旧链版式时间戳新也 alarm
        p, w = fixture(td, old_format=True)
        r = probe(p, w, now=now)
        assert r["level"] == "alarm", r
        assert any(c["name"] == "sessionsFormat" and c["level"] == "alarm"
                   for c in r["checks"])
    with tempfile.TemporaryDirectory() as td:  # 双写者 alarm
        p, _ = fixture(td)
        r = probe(p, [(1, "collector.py --watch 30"),
                      (2, "collector.py --watch 30")], now=now)
        assert r["level"] == "alarm", r
    with tempfile.TemporaryDirectory() as td:  # 同轮人数对不上 alarm
        p, w = fixture(td, feed_run=0)
        r = probe(p, w, now=now)
        assert r["level"] == "alarm", r
    with tempfile.TemporaryDirectory() as td:  # 无写者 warn 不 alarm
        p, _ = fixture(td)
        r = probe(p, [], now=now)
        assert r["level"] == "warn", r
    with tempfile.TemporaryDirectory() as td:  # 登记0 vs sessions1 差 warn 点名
        p, w = fixture(td)
        p["workers"].write_text(json.dumps({"workers": []}), encoding="utf-8")
        r = probe(p, w, now=now)
        assert r["level"] == "warn", r
        c = [x for x in r["checks"] if x["name"] == "workersVsSessions"]
        assert c and c[0]["level"] == "warn" and c[0]["sessionsRunning"] == 1 \
            and c[0]["workersRunning"] == 0, r
    with tempfile.TemporaryDirectory() as td:  # 宿主新鲜但空间 DB 停更=alarm
        p, w = fixture(td)
        import sqlite3
        conn = sqlite3.connect(p["spaceDb"])
        conn.execute("update snapshot set payload=?",
                     (json.dumps({"updated": iso(now - 3600)}),))
        conn.commit()
        conn.close()
        r = probe(p, w, now=now)
        assert r["level"] == "alarm", r
        assert any(c["name"] == "spaceDb" and c["level"] == "alarm"
                   for c in r["checks"])
    with tempfile.TemporaryDirectory() as td:  # 零人在干+有活动=warn 催登记
        p, w = fixture(td, feed_run=0)
        for k in ("sessions", "mirror"):
            doc = json.loads(p[k].read_text(encoding="utf-8"))
            doc["counts"]["running"] = 0  # active=2 保留
            p[k].write_text(json.dumps(doc), encoding="utf-8")
        snap = json.loads(p["snapshot"].read_text(encoding="utf-8"))
        snap["working"]["sessionsRunning"] = 0
        p["snapshot"].write_text(json.dumps(snap), encoding="utf-8")
        p["workers"].write_text(json.dumps({"workers": []}), encoding="utf-8")
        r = probe(p, w, now=now)
        assert r["level"] == "warn", r
        c = [x for x in r["checks"] if x["name"] == "zeroRunningWithActivity"]
        assert c and c[0]["level"] == "warn" and c[0]["active"] == 2, r
    with tempfile.TemporaryDirectory() as td:  # 部分漏登记: 1登记+1未登记活动=warn
        p, w = fixture(td)  # workers: 甲 在干; sessions running=1
        doc = json.loads(p["sessions"].read_text(encoding="utf-8"))
        doc["sessions"] = [
            {"sessionId": "muse:a", "name": "甲", "title": "甲的任务",
             "state": "running"},
            {"sessionId": "activity:甲的任务", "name": "落盘活动",
             "title": "甲的任务", "state": "active"},
            {"sessionId": "activity:拉取卡住急修-工部", "name": "落盘活动",
             "title": "拉取卡住急修-工部", "state": "active"},
        ]
        p["sessions"].write_text(json.dumps(doc), encoding="utf-8")
        wdoc = json.loads(p["workers"].read_text(encoding="utf-8"))
        wdoc["workers"][0]["task"] = "甲的任务"
        wdoc["workers"][0]["startedAt"] = iso(now - 600)  # 真登记必有 startedAt
        p["workers"].write_text(json.dumps(wdoc), encoding="utf-8")
        r = probe(p, w, now=now)
        assert r["level"] == "warn", r
        c = [x for x in r["checks"] if x["name"] == "unregisteredActivity"]
        assert c and c[0]["level"] == "warn" \
            and c[0]["unmatched"] == ["拉取卡住急修-工部"], r
    def reg_fixture(td, workers, acts, s_run=1, s_age=10):
        # acts: [(标题, 活动年龄秒)]; 重写 sessions/workers, 其余夹具不变
        p, w = fixture(td, feed_run=s_run)
        counts = {"sessions": 3, "running": s_run, "waiting": 0,
                  "unverified": 0, "active": len(acts)}
        doc = json.loads(p["sessions"].read_text(encoding="utf-8"))
        doc.update({"generatedAt": iso(now - s_age), "counts": counts,
                    "sessions": [{"sessionId": f"activity:{t}",
                                  "name": "落盘活动", "title": t,
                                  "state": "active",
                                  "lastActivityAt": iso(now - age)}
                                 for t, age in acts]})
        p["sessions"].write_text(json.dumps(doc), encoding="utf-8")
        doc = json.loads(p["mirror"].read_text(encoding="utf-8"))
        doc["counts"] = counts
        p["mirror"].write_text(json.dumps(doc), encoding="utf-8")
        doc = json.loads(p["snapshot"].read_text(encoding="utf-8"))
        doc["working"]["sessionsRunning"] = s_run
        p["snapshot"].write_text(json.dumps(doc), encoding="utf-8")
        p["workers"].write_text(json.dumps({"workers": workers}),
                                encoding="utf-8")
        return p, w

    def reg_worker(wid, name, task, started=600, hb=60, fin=None):
        w = {"id": wid, "name": name, "task": task,
             "startedAt": iso(now - started), "heartbeatAt": iso(now - hb)}
        if fin is not None:
            w["finishedAt"] = iso(now - fin)
        return w

    with tempfile.TemporaryDirectory() as td:  # 已交付尾巴+标题写法差不误报
        p, w = reg_fixture(td, [
            reg_worker("accel-fe12-a-1219", "工部前端十二甲",
                       "加速前端12任务真源后端", fin=60),
            reg_worker("xu19-a-wire", "续批19A接线准备",
                       "ensure_watch接线准备", fin=60),
            reg_worker("accel-learn10-a", "学习10A路",
                       "候选职能复审A", fin=60),
            reg_worker("accel-learn11-a", "学习11A路",
                       "技能行为对照A", fin=60),
            reg_worker("accel-fe12-b-1219", "工部前端十二乙",
                       "加速前端12任务真源前端", fin=60),
            reg_worker("accel-learn11-b", "学习11B路",
                       "技能行为对照B", fin=60),
            reg_worker("stable14-a-gongbu", "稳定收口14A工部",
                       "稳定收口14 A路工部", fin=60),
            reg_worker("stable14-b-gongbu", "稳定收口14B工部",
                       "稳定收口14 B路工部", fin=60),
        ], [("加速前端12-A", 120), ("续批19-A证据", 120),
            ("加速学习10-A复审", 120), ("加速学习11-A施工", 120),
            ("加速前端12-B", 120), ("加速前端12A", 120),
            ("加速学习11-B施工", 120), ("加速学习11甲施工", 120),
            ("加速学习11-甲", 120), ("稳定收口14-A证据", 120),
            ("稳定收口14-B证据", 120)], s_run=0)
        r = probe(p, w, now=now)
        assert not [x for x in r["checks"]
                    if x["name"] == "unregisteredActivity"], r
    with tempfile.TemporaryDirectory() as td:  # 批次/路由对不上仍warn(不模糊吞)
        p, w = reg_fixture(td, [
            reg_worker("stable14-b-gongbu", "稳定收口14B工部",
                       "稳定收口14 B路工部修freshness_probe登记误报"),
            reg_worker("accel-fe12-b-1219", "工部前端十二乙",
                       "加速前端12任务真源前端"),
        ], [("稳定收口13", 30), ("加速前端12-A", 30)], s_run=2)
        r = probe(p, w, now=now)
        c = [x for x in r["checks"] if x["name"] == "unregisteredActivity"]
        assert c and c[0]["unmatched"] == ["稳定收口13", "加速前端12-A"], r
    with tempfile.TemporaryDirectory() as td:  # -A施工/裸12A/甲施工/-甲不被B/乙吞
        # 刑部审稳定收口14 封驳点1: 只有 B/乙登记时, A 路真实写法活动
        # 必须仍 warn 点名 (A 路漏登记不许被 B 路登记模糊吞掉)。
        p, w = reg_fixture(td, [
            reg_worker("accel-learn11-b", "学习11B路", "技能行为对照B"),
            reg_worker("accel-fe12-b-1219", "工部前端十二乙",
                       "加速前端12任务真源前端"),
        ], [("加速学习11-A施工", 30), ("加速学习11甲施工", 30),
            ("加速学习11-甲", 30), ("加速前端12A", 30)], s_run=2)
        r = probe(p, w, now=now)
        c = [x for x in r["checks"] if x["name"] == "unregisteredActivity"]
        assert c and c[0]["unmatched"] == [
            "加速学习11-A施工", "加速学习11甲施工",
            "加速学习11-甲", "加速前端12A"], r
    with tempfile.TemporaryDirectory() as td:  # -B施工不被A吞(反向同守)
        p, w = reg_fixture(td, [
            reg_worker("accel-learn11-a", "学习11A路", "技能行为对照A"),
        ], [("加速学习11-B施工", 30)], s_run=1)
        r = probe(p, w, now=now)
        c = [x for x in r["checks"] if x["name"] == "unregisteredActivity"]
        assert c and c[0]["unmatched"] == ["加速学习11-B施工"], r
    # 刑部复审稳定收口14 二次封驳: 路由结构判定不枚举后缀, 五种真实
    # 写法 (-B返工/-B水位/-乙返工/路B返工/返工B) 均认 b 路, 英文
    # -data 不误认; _norm_key 甲乙归一同口径 (-乙返工 = -B返工)。
    for t in ("稳定收口14-B返工", "稳定收口14-B水位", "稳定收口14-乙返工",
              "稳定收口14路B返工", "稳定收口14-返工B"):
        assert _route_of([t]) == "b", t
    assert _route_of(["稳定收口14-data"]) is None
    assert _norm_key("稳定收口14-乙返工") == _norm_key("稳定收口14-B返工")
    with tempfile.TemporaryDirectory() as td:  # 五写法 vs 只有A登记仍warn
        p, w = reg_fixture(td, [
            reg_worker("stable14-a-gongbu", "稳定收口14A工部",
                       "稳定收口14 A路工部"),
        ], [("稳定收口14-B返工", 30), ("稳定收口14-B水位", 30),
            ("稳定收口14-乙返工", 30), ("稳定收口14路B返工", 30),
            ("稳定收口14-返工B", 30)], s_run=1)
        r = probe(p, w, now=now)
        c = [x for x in r["checks"] if x["name"] == "unregisteredActivity"]
        assert c and c[0]["unmatched"] == [
            "稳定收口14-B返工", "稳定收口14-B水位", "稳定收口14-乙返工",
            "稳定收口14路B返工", "稳定收口14-返工B"], r
    with tempfile.TemporaryDirectory() as td:  # -B返工 vs B登记不误报+英文回归
        # -data 若误认 d 路会被 A/B 登记双双路由拦截而 warn; 正确不认
        # 路由时由同批登记模糊覆盖, 不误报。
        p, w = reg_fixture(td, [
            reg_worker("stable14-a-gongbu", "稳定收口14A工部",
                       "稳定收口14 A路工部"),
            reg_worker("stable14-b-gongbu", "稳定收口14B工部",
                       "稳定收口14 B路工部"),
        ], [("稳定收口14-B返工", 30), ("稳定收口14-data", 30)], s_run=2)
        r = probe(p, w, now=now)
        assert not [x for x in r["checks"]
                    if x["name"] == "unregisteredActivity"], r
    with tempfile.TemporaryDirectory() as td:  # 古代未收工/缺时间戳不永久覆盖
        # 封驳点2: 心跳一天前从未 finish、缺 startedAt、缺 heartbeatAt
        # 的登记即使名字全对也不覆盖今天活动。
        ancient = reg_worker("ancient", "古代任务", "古代任务",
                             started=90000, hb=86400)
        no_started = reg_worker("no-started", "缺开始任务", "缺开始任务")
        del no_started["startedAt"]
        no_hb = reg_worker("no-hb", "缺心跳任务", "缺心跳任务")
        del no_hb["heartbeatAt"]
        p, w = reg_fixture(td, [ancient, no_started, no_hb],
                           [("古代任务", 30), ("缺开始任务", 30),
                            ("缺心跳任务", 30)], s_run=1)
        r = probe(p, w, now=now)
        c = [x for x in r["checks"] if x["name"] == "unregisteredActivity"]
        assert c and c[0]["unmatched"] == [
            "古代任务", "缺开始任务", "缺心跳任务"], r
    with tempfile.TemporaryDirectory() as td:  # 子串同守批次/通用短名/日期前缀
        # 封驳点3: 无数字通用名不覆盖带批次标题、Muse 不吞
        # muse-strategy、日期前缀同首组不吞异批次。
        p, w = reg_fixture(td, [
            reg_worker("stable14-x", "稳定收口", "稳定收口14汇总"),
            reg_worker("muse-main", "Muse", "本体维护"),
            reg_worker("stable14-dated", "20261219稳定收口14",
                       "20261219稳定收口14汇总"),
        ], [("稳定收口13", 30), ("muse-strategy", 30),
            ("20261219稳定收口13", 30)], s_run=3)
        r = probe(p, w, now=now)
        c = [x for x in r["checks"] if x["name"] == "unregisteredActivity"]
        assert c and c[0]["unmatched"] == [
            "稳定收口13", "muse-strategy", "20261219稳定收口13"], r
    with tempfile.TemporaryDirectory() as td:  # 交付后新活动/古代登记仍warn
        p, w = reg_fixture(td, [
            reg_worker("a", "甲", "甲的任务", started=7200, hb=3660, fin=3600),
            reg_worker("old-xingbu", "刑部", "某旧审查",
                       started=90000, hb=86400, fin=86400),
        ], [("甲的任务", 60), ("刑部终复审稳定收口13", 30)], s_run=0)
        r = probe(p, w, now=now)
        c = [x for x in r["checks"] if x["name"] == "unregisteredActivity"]
        assert c and c[0]["unmatched"] == ["甲的任务", "刑部终复审稳定收口13"], r
    with tempfile.TemporaryDirectory() as td:  # 快照后finish时序差不warn
        p, w = reg_fixture(td, [
            reg_worker("a", "甲", "甲的任务", hb=60, fin=10),
        ], [("甲的任务", 40)], s_run=1, s_age=30)
        r = probe(p, w, now=now)
        assert r["level"] == "ok", r
        c = [x for x in r["checks"] if x["name"] == "workersVsSessions"]
        assert c and c[0]["level"] == "ok" and "时序差" in c[0]["detail"], r
    with tempfile.TemporaryDirectory() as td:  # 用户上传排除/真漏负控
        # 稳定收口15: workspace/user/files 上传文件不报漏登记; 同标题
        # 落工作区报告目录仍 warn; ../ 穿越出 user 不算上传; 缺
        # sourceFile 不排除。负控三条必须仍点名, 排除不掩盖真漏。
        p, w = reg_fixture(td, [
            reg_worker("stable15-a", "稳定收口15A路", "稳定收口15真漏清零"),
        ], [("Muse-______-v2_2_wn8z", 30), ("真漏任务甲", 30),
            ("穿越任务乙", 30), ("无源任务丙", 30)], s_run=1)
        doc = json.loads(p["sessions"].read_text(encoding="utf-8"))
        srcs = ["/home/demo/workspace/user/files/Muse-______-v2_2_wn8z.md",
                "/home/demo/workspace/frontend-20261218/真漏任务甲.md",
                "/home/demo/workspace/user/../frontend-20261218/穿越任务乙.md",
                None]
        for s, src in zip(doc["sessions"], srcs):
            if src:
                s["sourceFile"] = src
        p["sessions"].write_text(json.dumps(doc), encoding="utf-8")
        r = probe(p, w, now=now)
        c = [x for x in r["checks"] if x["name"] == "unregisteredActivity"]
        assert c and c[0]["unmatched"] == [
            "真漏任务甲", "穿越任务乙", "无源任务丙"], r
    # 三面供给 (高标准验收7 返工): dashboard/quota/seat-bindings
    # 对齐 120 判据, generatedAt 计龄不用 mtime。
    for face in ("dashboard", "quota", "seatBindings"):
        with tempfile.TemporaryDirectory() as td:  # 单面超120=warn点名该面
            p, w = fixture(td)
            doc = json.loads(p[face].read_text(encoding="utf-8"))
            doc["generatedAt"] = iso(now - 300)
            # 文件刚写 mtime 是新的: 拷贝刷新 mtime 不许掩盖旧 generatedAt
            p[face].write_text(json.dumps(doc), encoding="utf-8")
            r = probe(p, w, now=now)
            assert r["level"] == "warn", (face, r)
            c = [x for x in r["checks"] if x["name"] == face]
            assert c and c[0]["level"] == "warn" \
                and 299 < c[0]["ageSec"] < 301 \
                and c[0]["mtimeAgeSec"] < 120, (face, r)
            others = [x for x in r["checks"]
                      if x["name"] in ("dashboard", "quota", "seatBindings")
                      and x["name"] != face]
            assert others and all(x["level"] == "ok" for x in others), r
    with tempfile.TemporaryDirectory() as td:  # 三面新鲜=ok (恢复验绿)
        p, w = fixture(td)
        r = probe(p, w, now=now)
        c = [x for x in r["checks"]
             if x["name"] in ("dashboard", "quota", "seatBindings")]
        assert len(c) == 3 and all(x["level"] == "ok" for x in c), r
    # dashboard 分片面 (高标准验收8返工条件2): generatedAt 新鲜但
    # partial/failedShards 非空或 oldestShardAgeSec>1200 必须 warn;
    # oldest=900(正常峰值约800-900)不误报。
    for extra, want in (({"partial": True, "failedShards": [3],
                          "oldestShardAgeSec": 100}, "warn"),
                         ({"partial": False, "failedShards": [5],
                          "oldestShardAgeSec": 100}, "warn"),
                         ({"partial": False, "failedShards": [],
                          "oldestShardAgeSec": 1201}, "warn"),
                         ({"partial": False, "failedShards": [],
                          "oldestShardAgeSec": 900}, "ok")):
        with tempfile.TemporaryDirectory() as td:
            p, w = fixture(td)
            doc = json.loads(p["dashboard"].read_text(encoding="utf-8"))
            doc.update(extra)
            p["dashboard"].write_text(json.dumps(doc), encoding="utf-8")
            r = probe(p, w, now=now)
            c = [x for x in r["checks"] if x["name"] == "dashboard"]
            assert c and c[0]["level"] == want, (extra, r)
            assert c[0]["partial"] is extra["partial"] \
                and c[0]["failedShards"] == extra["failedShards"] \
                and c[0]["oldestShardAgeSec"] == extra["oldestShardAgeSec"], r
            if want == "warn":
                assert r["level"] == "warn", (extra, r)
    with tempfile.TemporaryDirectory() as td:  # generatedAt 缺失/未来不假绿
        p, w = fixture(td)
        doc = json.loads(p["dashboard"].read_text(encoding="utf-8"))
        del doc["generatedAt"]
        p["dashboard"].write_text(json.dumps(doc), encoding="utf-8")
        doc = json.loads(p["seatBindings"].read_text(encoding="utf-8"))
        doc["generatedAt"] = iso(now + 3600)
        p["seatBindings"].write_text(json.dumps(doc), encoding="utf-8")
        r = probe(p, w, now=now)
        assert r["level"] == "warn", r
        for face in ("dashboard", "seatBindings"):
            c = [x for x in r["checks"] if x["name"] == face]
            assert c and c[0]["level"] == "warn", (face, r)
    with tempfile.TemporaryDirectory() as td:  # bot-quota 停更+public未同步=warn点名
        p, w = fixture(td)
        p["botQuota"].write_text(json.dumps(
            {"checkedAt": iso(now - 5640), "stale": False}), encoding="utf-8")
        p["botQuotaPublished"].write_text(json.dumps(
            {"checkedAt": iso(now - 72000), "stale": False}), encoding="utf-8")
        r = probe(p, w, now=now)
        assert r["level"] == "warn", r
        c = [x for x in r["checks"] if x["name"] == "botQuota"]
        assert c and c[0]["level"] == "warn" and "停更" in c[0]["detail"], r
    with tempfile.TemporaryDirectory() as td:  # bot-quota 新鲜但 public 旧=warn点名
        p, w = fixture(td)
        p["botQuotaPublished"].write_text(json.dumps(
            {"checkedAt": iso(now - 72000), "stale": False}), encoding="utf-8")
        r = probe(p, w, now=now)
        assert r["level"] == "warn", r
        c = [x for x in r["checks"] if x["name"] == "botQuota"]
        assert c and c[0]["level"] == "warn" and "未跟随同步" in c[0]["detail"], r
    print("freshness_probe selftest OK: 新鲜=ok, 过期>120s=alarm, "
          "dashboard/quota/seat-bindings单面generatedAt超120=warn点名, "
          "dashboard新鲜但partial/failedShards/oldestShardAgeSec>1200=warn"
          "(900正常峰值不误报)"
          "(mtime新不掩盖), 三面新鲜=ok, generatedAt缺失/未来=warn不假绿, "
          "bot-quota停更/public未同步=warn, "
          "旧链版式=alarm, 双写者=alarm, 人数对不上=alarm, 无写者=warn, "
          "登记与会话人数差=warn, 零人在干有活动=warn, 部分漏登记活动=warn点名, "
          "已交付尾巴/标题写法差不误报, 批次/路由/交付后新活动/古代登记仍warn, "
          "-A施工/裸12A/甲施工/-甲不被B乙吞, "
          "-B返工/-B水位/-乙返工/路B返工/返工B不被A吞且-B返工对B不误报, "
          "-data英文不误认路由, 古代未收工/缺时间戳不覆盖, "
          "子串同守批次/通用短名/日期前缀仍warn, 人数快照时序差不误报")
    return 0


def main():
    ap = argparse.ArgumentParser(description="真相链新鲜度探针")
    ap.add_argument("--max-age", type=int, default=120, help="过期上限秒 (默认 120)")
    ap.add_argument("--human", action="store_true", help="人话版输出")
    ap.add_argument("--no-write", action="store_true",
                    help="不写 backend/data/freshness-live.json")
    ap.add_argument("--selftest", action="store_true")
    a = ap.parse_args()
    if a.selftest:
        return selftest()
    result = probe(default_paths(), scan_writers(), max_age=a.max_age)
    if not a.no_write:
        try:
            DATA.mkdir(parents=True, exist_ok=True)
            tmp = DATA / ".freshness-live.json.tmp"
            tmp.write_text(json.dumps(result, ensure_ascii=False, indent=1),
                           encoding="utf-8")
            os.replace(tmp, DATA / "freshness-live.json")
        except OSError as e:
            print(f"探针结果落盘失败: {e}", file=sys.stderr)
    if a.human:
        mark = {"ok": "好", "warn": "注意", "alarm": "报警"}
        print(f"真相链探针 {result['at']}: {mark[result['level']]}")
        for c in result["checks"]:
            print(f"  [{mark[c['level']]}] {c['name']}: {c['detail']}")
    else:
        print(json.dumps(result, ensure_ascii=False, indent=1))
    return {"ok": 0, "warn": 1, "alarm": 2}[result["level"]]


if __name__ == "__main__":
    sys.exit(main())
