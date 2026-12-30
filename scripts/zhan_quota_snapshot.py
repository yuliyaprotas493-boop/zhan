"""绽 · 一次读取本人套餐额度或离线核对组织成员用量。默认离线，不登录、不换令牌、不自动重试。

在安装包根目录 zhan-project 运行。将示例路径换成安装包外的私有绝对路径。
输出文件放入全新目录，目录由工具创建，其上一级须已存在。源码版将 tools/ 换成 scripts/。

使用已登记的 Muse 连接器，可同时选择多家。MiniMax、GLM 各选一个地区，
Qoder 国内与国际各自独立。缺少连接器不会改用其他授权。
也可在 Linux 私有终端明确指定 --prompt-key，隐藏输入所选平台本区套餐 API 密钥。
只向提示中列出的官方主机读取一次。不要提供浏览器会话、Cookie 或登录令牌。

  python3 -IB tools/zhan_quota_snapshot.py --read-once --prompt-key --provider minimax --output /个人目录/本次额度/quota-live.json

手工模式限一个来源。MiniMax 国内 minimax、国际 minimax-io，GLM 国际 glm、
国内 glm-cn，另有 opencode-go 和 kimi（Kimi Code）。只把生成的 quota-live.json
作为本机快照导入绽。更新读数请另选新目录重新运行。

已有经授权保存的 Qoder OpenAPI 单个组织成员额度 JSON 时，可在本机单独转换。
只接受 Get member quota 原始响应，不读取登录态。请只导入生成的 qoder-team.json。
原件没有采集时间，只供核对账期和用量，无法证明当前余额。

  python3 -IB tools/zhan_quota_snapshot.py --input-qoder-team /个人目录/成员原件.json --output /个人目录/本次成员额度/qoder-team.json
"""
import argparse
from contextlib import redirect_stderr, redirect_stdout
from datetime import datetime, timezone
from decimal import Decimal, Inexact, localcontext
import getpass
import importlib.util
import json
import os
from pathlib import Path
import re
import signal
import ssl
import stat
import sys
import urllib.error
import urllib.request
import warnings

_PROXY = "/opt/muse/skills/custom-connector-setup/bin"
_READERS = {"minimax":"minimax", "glm":"glm", "opencode-go":"opencode_go",
            "qoder":"qoder", "qoder-cn":"qoder_cn", "kimi":"kimi"}
# No endpoint, region or credential lookup is supplied by a browser. Each region
# is a separate opt-in and a different registration. Never fall through to another.
_REGIONS = {"minimax-io":"minimax", "glm-cn":"glm"}
_MINIMAX = "/backend/account/token_plan/remains_percent"
_GLM = "/api/monitor/usage/quota/limit"
_ACCESS = {
    "minimax": ("api.minimax.cn", _MINIMAX, "custom.minimax"),
    "minimax-io": ("api.minimax.io", _MINIMAX, "custom.minimax-io"),
    "glm": ("api.z.ai", _GLM, "custom.zai-glm"),
    "glm-cn": ("open.bigmodel.cn", _GLM, "custom.glm-cn"),
    "opencode-go": ("opencode.ai", "/inference/go/v1/usage", "custom.opencode-go"),
    "kimi": ("api.kimi.com", "/coding/v1/usages", "custom.kimi"),
    # Legacy direct reads only. A failed PAT is never exchanged for a token.
    "qoder": ("openapi.qoder.sh", "/api/v2/quota/usage", "custom.qoder"),
    "qoder-cn": ("openapi.qoder.com.cn", "/api/v2/quota/usage", "custom.qoder-cn"),
}
# Only published API key headers are allowed. The Z.ai GLM plan plugin sends
# the unprefixed token on both hosts. No alternative header is tried on failure.
_PROMPT_KEYS = {"minimax":"MiniMax M Plan", "minimax-io":"MiniMax M Plan",
                "glm":"GLM Coding Plan", "glm-cn":"GLM Coding Plan",
                "opencode-go":"OpenCode Go", "kimi":"Kimi Code"}
_STATUS = {"pending_registration":"连接器提示此来源尚未登记",
           "unavailable":"本机 Muse 连接器或读取组件不可用",
           "read_failed":"读取失败或数据无法核对，未重试",
           "denied":"平台拒绝访问，请核对套餐、地区和授权",
           "limited":"平台暂时限制查询次数，未重试",
           "timeout":"等待额度超时，未重试",
           "unsupported":"没有可确认的独立余额查询方式，请在原客户端核对",
           "skipped":"已跳过，此来源需要运行外部程序",
           "ok":"已读取额度"}


def _adapter():
    # Parsing a reply must work without importing or locating a connector.
    path = Path(__file__).resolve().parents[1]/"backend/hud/quota.py"
    spec = importlib.util.spec_from_file_location("_zhan_quota_reader", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _reader():
    # Never substitute a connector from the work directory or a user path.
    if (os.environ.get("CONNECTOR_PROXY_BIN", _PROXY) != _PROXY or
            not (Path(_PROXY)/"dynamic_credentials.py").is_file() or
            "dynamic_credentials" in sys.modules):
        return None
    module = _adapter()
    module._connector()
    return module


def _number(n, limit=2**53-1):
    if type(n) not in (int,float) or not 0<=n<=limit:
        raise ValueError
    return n


def _checked(obj):
    # Check both the response envelope and the payload actually used by the
    # legacy parser. An HTTP success alone does not establish usable numbers.
    if not isinstance(obj,dict) or any(obj.get(k) for k in ("error","errors","err","refreshFailed")):
        raise ValueError
    for key in ("ok","success","isSuccess","is_success"):
        if key in obj and obj[key] is not True:
            raise ValueError
    for key in ("code","status","status_code","statusCode","error_code","errorCode","errcode"):
        if key in obj:
            value = obj[key]
            allowed = ("0",) if key.startswith("err") else ("0","200","ok","success")
            if type(value) not in (int,str) or str(value).lower() not in allowed:
                raise ValueError
    if "base_resp" in obj:
        base = _checked(obj["base_resp"])
        if str(base.get("status_code"))!="0":
            raise ValueError
    return obj


def _alias(row, *keys):
    values = [row[k] for k in keys if row.get(k) is not None]
    if not values:
        return None
    if len(values)>1 and len({json.dumps(v,sort_keys=True,allow_nan=False) for v in values})!=1:
        raise ValueError
    return values[0]


def _percent(value):
    # MiniMax M Plan documents percent strings, unlike the older numeric fields.
    if isinstance(value,str) and re.fullmatch(r"(?:0|[1-9]\d?|100)(?:\.\d{1,6})?%",value,re.ASCII):
        value = float(value[:-1])
    return _number(value,100)


def _stamp(value, *, milliseconds=False):
    try:
        if milliseconds and type(value) is int and 10**12<=value<10**13:
            return datetime.fromtimestamp(value/1000,timezone.utc).isoformat()
        parsed = datetime.fromisoformat(value)
        return parsed.astimezone(timezone.utc).isoformat() if parsed.tzinfo else "unknown"
    except (TypeError,ValueError,OverflowError):
        return "unknown"


def _minimax(row):
    # https://platform.minimax.cn/docs/m-plan/usage-rules.md and the .io edition.
    # A window absent from a plan is not an empty window.
    normalized, extra = {"model_name":row.get("model_name")}, {}
    for window, title, end in (("interval","5h","end_time"),("weekly","week","weekly_end_time")):
        prefix = "current_"+window+"_"
        key = prefix+"remaining_percent"
        state = row.get(prefix+"status")
        if state is not None and (type(state) is not int or state not in (1,2,3)):
            raise ValueError
        if state==3:
            extra["unlimited_"+title] = True
            continue
        left = _percent(row[key]) if row.get(key) is not None else None
        if row.get(prefix+"used_percent") is not None:
            total = _percent(row[prefix+"total_percent"])
            used = _percent(row[prefix+"used_percent"])
            if total!=100 or left is not None and Decimal(str(used))+Decimal(str(left))!=100:
                raise ValueError
            left = float(100-Decimal(str(used)))
        if left is None:
            if state is not None:
                raise ValueError
            continue
        if state==2 and left!=0:
            raise ValueError
        normalized[key] = left
        if row.get(end) is not None:
            extra["reset_"+title] = _stamp(row[end],milliseconds=True)
    return normalized,extra


def _counts(detail):
    def count(key):
        value = detail.get(key)
        if isinstance(value,str) and re.fullmatch("[0-9]{1,16}",value):
            value = int(value)
        if type(value) is not int:
            raise ValueError
        return _number(value)
    total = count("limit")
    used = count("used") if detail.get("used") is not None else total-count("remaining")
    if (not 0<=used<=total or not total or
            detail.get("remaining") is not None and count("remaining")!=total-used):
        raise ValueError
    return dict(used_ratio=used/total,reset_time=_alias(detail,"reset_at","resetAt","reset_time","resetTime"),
                counts=dict(used=used,total=total,remaining=total-used))


def _kimi(body):
    # Kimi CLI 1.52.0, kimi_cli/ui/shell/usage.py: usage plus limits[].detail.
    # Normalize documented units only. Never pass through a response label.
    results = {}
    if "usage" in body:
        results["limit_7d"] = _counts(_checked(body["usage"]))
    limits = body.get("limits",[])
    if type(limits) is not list or len(limits)>16:
        raise ValueError
    for item in limits:
        detail = _checked(_checked(item).get("detail",item))
        window = _checked(item.get("window",{}))
        duration = window.get("duration",item.get("duration",detail.get("duration")))
        if isinstance(duration,str) and re.fullmatch("[0-9]{1,5}",duration):
            duration = int(duration)
        unit = window.get("timeUnit",item.get("timeUnit",detail.get("timeUnit")))
        if type(duration) is not int or not isinstance(unit,str):
            raise ValueError
        minutes = {"MINUTE":1,"HOUR":60,"DAY":1440,"WEEK":10080}.get(unit.removeprefix("TIME_UNIT_"))
        key = ("limit_month_total" if unit in ("MONTH","TIME_UNIT_MONTH") and duration==1
               else {300:"limit_5h",10080:"limit_7d"}.get(duration*(minutes or 0)))
        value = _counts(detail)
        if not key or key in results and results[key]!=value:
            raise ValueError
        results[key] = value
    return results


def _payload(provider, body):
    _checked(body)
    if provider in ("qoder","qoder-cn"):
        root = _alias(body,"result","data")
        root = body if root is None else _checked(root)
        return {"userQuota":_checked(_alias(root,"userQuota","user_quota")),
                "expires_at":_alias(root,"expiresAt","expires_at")}, []
    if provider=="opencode-go":
        root = _checked(body.get("usage",body))
        meters = {}
        for name in ("rolling","weekly","monthly"):
            if name in root:
                meter = root[name]
                # https://opencode.ai/docs/console/go/ documents this as a
                # successful reading of an exhausted window, not an HTTP 429.
                if isinstance(meter,dict) and meter.get("status")=="rate-limited" and meter.get("percent")==100:
                    meter = dict(meter,status="ok")
                meters[name] = _checked(meter)
        return {"usage":meters}, []
    if provider=="kimi":
        windows = ("limit_5h","limit_7d","limit_month_total")
        if "usages" in body:
            if "usage" in body or "limits" in body:
                raise ValueError
            root = _checked(body["usages"])
            return {"usages":{k:_checked(root[k]) for k in windows if k in root}}, []
        root = _kimi(body)
        return {"usages":root}, [root[k]["counts"] for k in windows if k in root]
    root = _checked(body.get("data",body))
    key = {"minimax":"model_remains","glm":"limits"}[provider]
    items = root.get(key)
    if not isinstance(items,list) or not 1<=len(items)<=16:
        raise ValueError
    rows = [_checked(item) for item in items]
    if provider=="minimax":
        parsed = [_minimax(row) for row in rows]
        return {key:[v for v,_ in parsed]}, [extra for _,extra in parsed]
    for row in rows:
        if row.get("remain_pct") is not None:
            left = _number(row["remain_pct"],100)
            used = _number(row.get("percentage"),100)
            if Decimal(str(used))+Decimal(str(left))!=100:
                raise ValueError
    return {key:rows}, []


def _lane(provider, src, extra):
    # Never copy arbitrary metadata, even from HTTP 200 responses.
    out = dict(extra)
    reset = None
    if provider=="minimax":
        for key in ("remain_5h_pct","remain_week_pct"):
            if src.get(key) is not None:
                out[key] = _number(src[key],100)
        model = src.get("model")
        if out and isinstance(model,str) and re.fullmatch(r"MiniMax-M[0-9]{1,2}(?:\.[0-9]{1,2})?(?:-highspeed)?",model):
            out["model"] = model
    elif provider=="glm":
        out["percentage"] = _number(src.get("percentage"),100)
        if type(src.get("unit")) is int:
            out["unit"] = _number(src["unit"],100)
        if src.get("type") in ("TOKENS_LIMIT","TIME_LIMIT"):
            out["type"] = src["type"]
            if type(src.get("number")) is int:
                out["number"] = _number(src["number"],1000)
        reset = "next_reset_time"
    elif provider in ("opencode-go","kimi"):
        key, limit, windows = (("used_pct",100,("rolling","weekly","monthly")) if provider=="opencode-go"
                               else ("used_ratio",1,("limit_5h","limit_7d","limit_month_total")))
        if src.get("window") not in windows:
            raise ValueError
        out.update({"window":src["window"],key:_number(src.get(key),limit)})
        reset = "resets_at"
    else:
        for key in ("total","remaining","used"):
            if src.get(key) is not None:
                out[key] = _number(src[key])
        if "total" in out and (any(v>out["total"] for v in out.values()) or
                len(out)==3 and Decimal(str(out["remaining"]))+Decimal(str(out["used"]))!=Decimal(str(out["total"]))):
            raise ValueError
        if out:
            out["window"] = "credits"
        reset = "expires_at"
    if not out:
        raise ValueError
    if reset and src.get(reset) is not None:
        out[reset] = _stamp(src[reset],milliseconds=provider=="glm")
    return out


def _unique(pairs):
    obj = dict(pairs)
    if len(obj)!=len(pairs):
        raise ValueError
    return obj


def _team_period(value):
    if not isinstance(value,str) or not re.fullmatch(
            r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(?:\.\d{1,6})?(?:Z|[+-]\d\d:[0-5]\d)",value,re.ASCII):
        raise ValueError
    return datetime.fromisoformat(value.replace("Z","+00:00")).astimezone(timezone.utc)


def _team_lane(name, item):
    if type(item) is not dict or set(item)!={"quotaSummary"}:
        raise ValueError
    summary = item["quotaSummary"]
    if (type(summary) is not dict or set(summary)!={"usedValue","limitValue","unit"}
            or summary["unit"]!="credits"):
        raise ValueError
    used, limit = summary["usedValue"], summary["limitValue"]
    for value in (used,limit):
        if (type(value) not in (int,Decimal) or not -1<=value<=2**53-1
                or Decimal(str(float(value)))!=value):
            raise ValueError
    if used<0:
        raise ValueError
    if name=="shared" and limit==-1:
        return dict(window=name,used=float(used),unlimited=True)
    if limit<used:
        raise ValueError
    return dict(window=name,used=float(used),total=float(limit))


def _team_snapshot(filename):
    # https://docs.qoder.com/account/teams/openapi/members.md §6.
    # An organization member's plan and resource pack make up totalQuota.
    # sharedQuota is an independent cap, never another contribution to total.
    path = Path(filename).absolute()
    if path.suffix.lower()!=".json" or path.resolve(strict=True)!=path or not path.is_file():
        raise ValueError
    with os.fdopen(os.open(path,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK),"rb") as stream:
        info = os.fstat(stream.fileno())
        if not stat.S_ISREG(info.st_mode) or not 0<info.st_size<=65536:
            raise ValueError
        raw = stream.read(65537)
        if len(raw)!=info.st_size:
            raise ValueError
    body = json.loads(raw.decode("utf-8"),object_pairs_hook=_unique,parse_float=Decimal)
    required = {"userId","status","lastResetAt","nextResetAt","planQuota","totalQuota"}
    if (type(body) is not dict or not required<=body.keys()<=required|{"resourcePackageQuota","sharedQuota"}
            or not isinstance(body["userId"],str) or not body["userId"].strip()
            or body["status"] not in ("active","restricted")):
        raise ValueError
    start,end = (_team_period(body[k]) for k in ("lastResetAt","nextResetAt"))
    if start>=end:
        raise ValueError
    active = body["status"]=="active"
    lanes = []
    if active:
        plan = _team_lane("plan",body["planQuota"])
        total = _team_lane("total",body["totalQuota"])
        lanes.append(plan)
        if "resourcePackageQuota" in body:
            lanes.append(_team_lane("resource",body["resourcePackageQuota"]))
        with localcontext() as context:
            context.traps[Inexact] = True
            for key in ("used","total"):
                if sum(Decimal(str(row[key])) for row in lanes)!=Decimal(str(total[key])):
                    raise ValueError
        lanes.append(total)
        if body.get("sharedQuota") is not None:
            lanes.append(_team_lane("shared",body["sharedQuota"]))
    # The API has no observation timestamp. File mtime, conversion time and
    # period boundaries must never confer freshness on this historical record.
    row = dict(provider="qoder-team",ok=active,status="ok" if active else "restricted",
               period_start=start.isoformat(),period_end=end.isoformat(),lanes=lanes)
    return dict(schema="zhan.qoder-team/v1",fetched_at=None,stale=True,providers=[row],
                pending={} if active else {"qoder-team":"组织已限制该成员使用服务"})


class _PromptError(Exception):
    pass


def _prompted_request(source):
    if source not in _PROMPT_KEYS or not sys.stdin.isatty() or not sys.stderr.isatty():
        raise _PromptError
    host, path, _ = _ACCESS[source]
    with warnings.catch_warnings():
        # getpass otherwise falls back to visible stdin when termios fails.
        warnings.simplefilter("error",getpass.GetPassWarning)
        key = getpass.getpass(f"仅向 {host} 读取一次。请输入本人获准使用的 {_PROMPT_KEYS[source]} 套餐 API 密钥（隐藏输入） ")
    if not re.fullmatch(r"[A-Za-z0-9_.~+/-]{16,1024}={0,2}",key) or key.count(".")>1:
        raise _PromptError
    header = key if source in ("glm","glm-cn") else "Bearer "+key
    request = urllib.request.Request("https://"+host+path,headers={"Accept":"application/json"},method="GET")
    request.add_unredirected_header("Authorization",header)
    return request


def _manual_read(module,url,request):
    def expire(*_):
        raise TimeoutError
    # Linux CLI only. The UI has a separate subprocess deadline and cannot
    # request this mode. Keep system proxy policy and certificate validation,
    # but never enable TLS session-key logging through the environment.
    previous = signal.signal(signal.SIGALRM,expire)
    try:
        signal.alarm(8)
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        context.load_default_certs()
        result = _open(module,url,request,urllib.request.HTTPSHandler(context=context))
        # Never offer an echoed key to a provider parser, even in a plausible
        # model label or other normally safe field.
        if request.get_header("Authorization").removeprefix("Bearer ") in json.dumps(result):
            raise ValueError
        return result
    finally:
        signal.alarm(0)
        signal.signal(signal.SIGALRM,previous)
        request.remove_header("Authorization")


def _open(module, url, request, *handlers):
    # Keep the Muse transport (including its system proxy) and never follow
    # redirects. Inspect the final request *after* the connector prepared it.
    if (request.full_url!=url or request.get_method()!="GET" or request.data is not None or
            request.get_header("Host",request.host)!=request.host):
        raise ValueError
    try:
        with urllib.request.build_opener(module.NoRedirect(),*handlers).open(request,timeout=6) as response:
            if response.status!=200:
                return response.status,None
            raw = response.read(65537)
            if len(raw)>65536:
                raise ValueError
            return 200,json.loads(raw.decode("utf-8"),object_pairs_hook=_unique)
    except urllib.error.HTTPError as e:
        e.close()
        return e.code,None


def _one(module, source, *, manual=None):
    if source=="zcode":
        return "unsupported", []
    if source not in _ACCESS:
        return "skipped", []
    if module is None:
        return "unavailable", []
    provider = _REGIONS.get(source,source)
    host, path, connector = _ACCESS[source]
    url = "https://"+host+path
    original, original_open = module.get_via_connector,module._open
    attempted, extras, failure = False, [], "read_failed"

    def once(*args, **kwargs):
        nonlocal attempted, extras, failure
        if attempted:
            raise ValueError
        attempted = True
        status, body = original(url,connector,[host]) if manual is None else reply
        # Stop before the old code can try another URL or exchange a token.
        if status!=200:
            failure = {401:"denied",403:"denied",429:"limited"}.get(status,failure)
            raise ValueError
        if provider=="minimax" and isinstance(body,dict):
            base = body.get("base_resp")
            if isinstance(base,dict) and base.get("status_code") in (1003,1016):
                failure = "denied"
                raise ValueError
        payload, extras = _payload(provider,body)
        return status,payload

    def via_proxy(req):
        if manual is not None:
            raise ValueError
        return _open(module,url,req)

    module._open = via_proxy
    module.get_via_connector = once
    try:
        if manual is not None:
            if source not in _PROMPT_KEYS:
                raise ValueError
            # End credential use before the old provider code sees the reply.
            reply = _manual_read(module,url,manual)
        row = getattr(module,_READERS[provider])()
        if row.get("status")=="pending_registration" and failure=="read_failed":
            return "pending_registration", []
        lanes = row.get("lanes")
        if (not attempted or row.get("provider")!=provider or row.get("ok") is not True or
                not isinstance(lanes,list) or not 1<=len(lanes)<=16 or extras and len(extras)!=len(lanes)):
            raise ValueError
        return "ok", [_lane(provider,lane,extras[i] if extras else {}) for i,lane in enumerate(lanes)]
    except (ImportError,FileNotFoundError):
        return "unavailable", []
    except (TimeoutError,urllib.error.URLError) as exc:
        return ("timeout" if isinstance(getattr(exc,"reason",exc),TimeoutError) else "read_failed"), []
    except (Exception,SystemExit):
        return failure, []
    finally:
        module.get_via_connector, module._open = original, original_open


def _snapshot(providers, *, manual=None):
    at = datetime.now(timezone.utc).isoformat()
    rows, pending = [], {}
    with open(os.devnull,"w") as sink, redirect_stdout(sink), redirect_stderr(sink):
        try:
            if manual is not None:
                module = _adapter()
            else:
                module = _reader() if any(p in _ACCESS for p in providers) else None
        except (Exception,SystemExit):
            module = None
        for source in providers:
            provider = _REGIONS.get(source,source)
            status, lanes = _one(module,source,manual=manual)
            rows.append(dict(provider=provider,ok=status=="ok",status=status,lanes=lanes,
                             **({"source":source} if source!=provider else {})))
            if status!="ok":
                pending[provider] = _STATUS[status]
    return dict(fetched_at=at,providers=rows,pending=pending)


class _Parser(argparse.ArgumentParser):
    def error(self, message):
        raise ValueError  # argparse normally echoes the rejected input


def main(argv=None):
    parser = _Parser(prog="zhan_quota_snapshot.py",allow_abbrev=False,
                     description=__doc__,formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--prompt-key",action="count",default=0,help="单平台私有终端模式，参数里不要写密钥")
    parser.add_argument("--read-once",action="count",default=0,help="明确请求本次读取，任何失败都不自动重试")
    parser.add_argument("--provider",action="append",choices=[*_ACCESS,"zcode","antigravity"],help="可重复指定不同来源。ZCode 和 Antigravity 不发起请求")
    parser.add_argument("--input-qoder-team",action="append",metavar="FILE",help="仅离线转换单个组织成员额度 JSON，不能与查询选项合用")
    parser.add_argument("--output",action="append",help="安装包外全新目录中的 quota-live.json 或 qoder-team.json，上一级须已存在")
    parser.add_argument("--json",action="store_true",help="仅向本机进程输出单个来源的脱敏 JSON，不建文件")
    args = sys.argv[1:] if argv is None else argv
    if not args:
        parser.print_help()
        return 0
    try:
        opt = parser.parse_args(args)
        if opt.input_qoder_team:
            if (len(opt.input_qoder_team)!=1 or len(opt.output or [])!=1 or opt.provider
                    or opt.read_once or opt.prompt_key or opt.json):
                raise ValueError
        elif (opt.read_once!=1 or not opt.provider or opt.prompt_key>1
                or opt.prompt_key and (opt.json or len(opt.provider)!=1 or opt.provider[0] not in _PROMPT_KEYS)
                or len({_REGIONS.get(p,p) for p in opt.provider})!=len(opt.provider)
                or ((len(opt.provider)!=1 or opt.output) if opt.json else len(opt.output or [])!=1)):
            raise ValueError
        if opt.json:
            doc = _snapshot(opt.provider)
            print(json.dumps(doc,allow_nan=False))
            return 1 if doc["pending"] else 0
        path = Path(opt.output[0]).absolute()
        filename = "qoder-team.json" if opt.input_qoder_team else "quota-live.json"
        if (path.name!=filename or path.parent.parent.resolve(strict=True)!=path.parent.parent
                or os.path.lexists(path.parent)):
            raise ValueError
        tools = Path(__file__).resolve().parent
        if tools.name=="tools" and path.is_relative_to(tools.parent):
            print("未读取。请将 --output 指向安装包外全新目录中的文件。",file=sys.stderr)
            return 2
        if opt.input_qoder_team:
            try:
                doc = _team_snapshot(opt.input_qoder_team[0])
            except (OSError,ValueError,RuntimeError,ArithmeticError):
                print("未转换。请核对 Qoder 单个组织成员的额度 JSON 原件、账期和积分合计。",file=sys.stderr)
                return 2
        manual = _prompted_request(opt.provider[0]) if opt.prompt_key else None
        path.parent.mkdir(mode=0o700)
        folder = os.open(path.parent,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW)
        try:
            fd = os.open(path.name,os.O_CREAT|os.O_EXCL|os.O_WRONLY|os.O_NOFOLLOW,0o600,dir_fd=folder)
        finally:
            os.close(folder)
    except (KeyboardInterrupt,EOFError,getpass.GetPassWarning,_PromptError):
        print("未读取。请在私有终端隐藏输入本区套餐 API 密钥，不接受管道或登录会话。",file=sys.stderr)
        return 2
    except (OSError,ValueError,RuntimeError):
        print("未读取。请指定 --read-once、--provider 和 --output，或单独使用 --input-qoder-team 和 --output。输出文件须放在安装包外的全新目录中。详见 --help。",file=sys.stderr)
        return 2
    try:
        with os.fdopen(fd,"w",encoding="utf-8") as out:
            if not opt.input_qoder_team:
                doc = _snapshot(opt.provider,manual=manual)
            json.dump(doc,out,ensure_ascii=False,allow_nan=False)
            out.write("\n")
    except (Exception,SystemExit,KeyboardInterrupt):
        print("无法完成快照，请勿使用本次文件。",file=sys.stderr)
        return 2
    if opt.input_qoder_team:
        print("已转换组织成员记录。原件未标采集时间，仅供历史核对。" if not doc["pending"]
              else "原件显示该成员已受限，未导出额度数值。")
        return 1 if doc["pending"] else 0
    for item in doc["providers"]:
        print(item["provider"],_STATUS[item["status"]])
    if opt.prompt_key and not doc["pending"]:
        print("请在绽的「额度与费用」中选择新目录里的 quota-live.json 快照。")
    return 1 if doc["pending"] else 0


if __name__ == "__main__":
    # Reading the optional adapter must not change the signed installation.
    sys.dont_write_bytecode = True
    raise SystemExit(main())
