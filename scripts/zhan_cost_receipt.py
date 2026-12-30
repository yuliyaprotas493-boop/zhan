"""绽 · OpenAI 和 Anthropic 组织成本核对。原件归因不能证明付款或实际操作者。

在安装包根目录 zhan-project 运行。将示例路径换成安装包外的私有绝对路径。
输出目录由工具新建，其上一级须已存在。源码版将 tools/ 换成 scripts/。

离线导入（按返回顺序选择全部原始 JSON 页）。默认 OpenAI，仅按项目分组。
  python3 -IB tools/zhan_cost_receipt.py --organization --start 2026-12-01 --end 2026-12-03 --input /个人目录/第1页.json /个人目录/第2页.json --output /个人目录/本次项目成本

--provider anthropic 仅接受已导出的 /v1/organizations/cost_report 日报，未分组或仅按
workspace_id 分组。金额从美分精确换算为美元。请勿混用 analytics/cost。
  python3 -IB tools/zhan_cost_receipt.py --provider anthropic --organization --start 2026-12-01 --end 2026-12-03 --input /个人目录/日报.json --output /个人目录/本次工作区成本
该报表不含 Priority Tier 费用，最近一天可能不完整。空工作区可表示默认工作区
或未分组汇总，保持未分配。请始终使用同一组织标识（UUID 或 org_ 开头）。

新版 /v1/organizations/analytics/cost 仅导入本人私有目录中的原始页。
使用 group_by[]=actor、time_bucket_width=1d、order_by=time、order=asc，
不加过滤。也接受默认的金额降序。限 2026-01-01 起连续 1 至 31 个 UTC 日，
各页须来自同一刷新时点且已覆盖结束日边界。无行日期不补零。按原页顺序导入。
  python3 -IB tools/zhan_cost_receipt.py --provider anthropic-analytics --organization --start 2026-12-01 --end 2026-12-03 --input /个人目录/第一页.json /个人目录/第二页.json --output /个人目录/本次身份成本
仅按 cost.amount 的折后、抵扣前美分换算，不能与旧版同一批费用相加。
平台用户、服务账号和密钥标识分别核对。联合身份和归属未明行不指定个人。
归属未明包括可见范围受限、平台未展示身份或无法归因等情况。

--organization 后不写值可在终端隐藏输入组织 ID。仅测试时建议直接给出样例标识。
在本机找 CSV 行号，无需联网或密钥。按提示输入组织和对应 ID。
  python3 -IB tools/zhan_cost_receipt.py --locate-project /个人目录/本次项目成本/receipt.json
  python3 -IB tools/zhan_cost_receipt.py --locate-workspace /个人目录/本次工作区成本/receipt.json
  python3 -IB tools/zhan_cost_receipt.py --locate-actor /个人目录/本次身份成本/receipt.json

仅 OpenAI 且本人获准使用组织管理密钥时，可将 --input 及其文件换为 --read-once。
密钥只通过私有终端的隐藏提示输入。只读官方成本接口，逐页一次，失败不重试。
日期按 UTC 计算，含开始日，不含结束日。输出 charges.csv 和 receipt.json。
请在私有位置保留来源原件。摘要能核对所选文件，不能证明离线文件来自平台。

Protocol only. No SDK, credentials or third-party implementation bundled.
https://developers.openai.com/api/reference/resources/admin/subresources/organization/subresources/usage/methods/costs
OpenAI Python SDK 3.76.1 (Apache-2.0), admin.organization.usage.costs.
https://platform.claude.com/docs/en/api/beta/organization/cost_report/retrieve
https://platform.claude.com/docs/en/manage-claude/usage-cost-api
https://platform.claude.com/docs/en/api/beta/organization/analytics/cost/list
https://platform.claude.com/docs/en/manage-claude/usage-cost-analytics-api
Billing-column adaptation for V9, not a FOCUS conformance claim. FOCUS 1.0
by FinOps Open Cost and Usage Specification contributors, CC BY 4.0.
https://github.com/FinOps-Open-Cost-and-Usage-Spec/FOCUS_Spec/tree/v1.0/specification
https://creativecommons.org/licenses/by/4.0/
"""
import argparse
from contextlib import closing
import csv
from datetime import date, datetime, timezone
from decimal import Decimal, Inexact, localcontext
import getpass
from hashlib import sha256
import http.client
from io import StringIO
import json
import os
from pathlib import Path
import re
import ssl
import stat
import sys
from time import monotonic
from urllib.parse import urlencode
import warnings

SOURCE = "openai-organization-costs/v1"
ANTHROPIC = "anthropic-organization-costs/v1"
ANALYTICS = "anthropic-analytics-costs/v1"
PROVIDERS = {SOURCE:"OpenAI",ANTHROPIC:"Anthropic",ANALYTICS:"Anthropic"}
_ACTORS = {"user_actor":("user_","user_id","平台用户"),
           "service_account_actor":("svac_","service_account_id","服务账号"),
           "api_actor":("apikey_","api_key_id","密钥标识")}
_DIMENSIONS = set("""actor_type agent_id api_key_id claude_project_id claude_tag_category claude_tag_user_id
    context_window cost_type deployment_id environment_id inference_geo model organization_id product
    rbac_group_id service_tier session_id slack_channel_id speed tags token_type user_profile_id workspace_id""".split())
_COST_FIELDS = {"amount","currency","workspace_id"}
_COST_DETAILS = {"context_window","cost_type","description","inference_geo","model","service_tier","speed","token_type"}
HOST = "api.openai.com"
DAY = 86400
MAX_BYTES = 12 * 1024 * 1024
# The same currency codes accepted by V9 via Intl.supportedValuesOf("currency").
_CURRENCIES = frozenset("""AED AFN ALL AMD ANG AOA ARS AUD AWG AZN BAM BBD BDT BGN BHD BIF BMD BND BOB BRL BSD BTN BWP BYN
BZD CAD CDF CHF CLP CNY COP CRC CUC CUP CVE CZK DJF DKK DOP DZD EGP ERN ETB EUR FJD FKP GBP GEL
GHS GIP GMD GNF GTQ GYD HKD HNL HRK HTG HUF IDR ILS INR IQD IRR ISK JMD JOD JPY KES KGS KHR KMF
KPW KRW KWD KYD KZT LAK LBP LKR LRD LSL LYD MAD MDL MGA MKD MMK MNT MOP MRU MUR MVR MWK MXN MYR
MZN NAD NGN NIO NOK NPR NZD OMR PAB PEN PGK PHP PKR PLN PYG QAR RON RSD RUB RWF SAR SBD SCR SDG
SEK SGD SHP SLE SLL SOS SRD SSP STN SVC SYP SZL THB TJS TMT TND TOP TRY TTD TWD TZS UAH UGX USD
UYU UZS VES VND VUV WST XAF XCD XCG XDR XOF XPF XSU YER ZAR ZMW ZWG ZWL""".split())
COLUMNS = ("BilledCost","BillingCurrency","BillingAccountId","SubAccountId",
           "BillingPeriodStart","BillingPeriodEnd","ChargePeriodStart","ChargePeriodEnd",
           "ChargeCategory","ChargeClass","ProviderName","InvoiceIssuerName",
           "x_ZhanSource","x_ZhanPage","x_ZhanBucket","x_ZhanRow")
INVALID = "成本分页不完整或格式不符，请核对原始 JSON、查询区间和分组。"


class Invalid(ValueError):
    """Only fixed descriptions, never exception messages from a provider or OS."""


def require(ok, message=INVALID):
    if not ok:
        raise Invalid(message)


class Parser(argparse.ArgumentParser):
    def error(self,message):
        raise Invalid("参数不完整或有重复，请用 --help 核对。")


class Once(argparse.Action):
    def __call__(self,parser,namespace,values,option_string=None):
        if getattr(namespace,self.dest,None) is not None:
            parser.error("")
        setattr(namespace,self.dest,values)


def options(argv):
    parser = Parser(prog="zhan_cost_receipt.py",allow_abbrev=False,description=__doc__,
                    formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--provider",action=Once,choices=("openai","anthropic","anthropic-analytics"),
                        help="默认 openai，两个 Anthropic 选项仅限本机原件")
    parser.add_argument("--start",action=Once,help="开始日 YYYY-MM-DD")
    parser.add_argument("--end",action=Once,help="结束日 YYYY-MM-DD，Analytics 最多 31 个完整 UTC 日，其他最多 366 日")
    parser.add_argument("--organization",nargs="?",const="",action=Once,help="本人指定组织，省略值则隐藏输入")
    parser.add_argument("--output",action=Once,type=Path,help="安装包外的全新目录，上一级须已存在")
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--input",action="extend",nargs="+",type=Path,help="只读本机原始 JSON 页，无需密钥")
    mode.add_argument("--read-once",action="count",default=0,help="向 OpenAI 只查询一次所选组织的项目成本，自动读完分页")
    mode.add_argument("--locate-project",action=Once,type=Path,metavar="receipt.json",help="本机核对同目录的 charges.csv 并找项目行号")
    mode.add_argument("--locate-workspace",action=Once,type=Path,metavar="receipt.json",help="本机核对同目录的 charges.csv 并找工作区行号")
    mode.add_argument("--locate-actor",action=Once,type=Path,metavar="receipt.json",help="隐藏输入平台用户、服务账号或密钥的标识，查原件归因行号")
    args = parser.parse_args(argv)
    export = (args.organization,args.start,args.end,args.output)
    for path,source in ((args.locate_project,SOURCE),(args.locate_workspace,ANTHROPIC),(args.locate_actor,ANALYTICS)):
        if path:
            require(args.provider is None and all(value is None for value in export),"查行号时只需指定定位选项和核对文件。")
            args.locate,args.source = path,source
            return args
    args.locate = None
    args.source = {"anthropic":ANTHROPIC,"anthropic-analytics":ANALYTICS}.get(args.provider,SOURCE)
    require(args.source==SOURCE or args.input,"Anthropic 仅支持 --input 导入本机成本原件。")
    require(None not in export,"导出需指定 --organization、--start、--end 及 --output。")
    require(args.read_once<=1,"一次只可指定一项查询。")
    try:
        first,last = date.fromisoformat(args.start),date.fromisoformat(args.end)
        require(first.isoformat()==args.start and last.isoformat()==args.end)
    except ValueError:
        raise Invalid("日期格式应为 YYYY-MM-DD。") from None
    require(date(1970,1,1)<=first<last<=datetime.now(timezone.utc).date()
            and (last-first).days<=366,"请指定 1 至 366 个已结束的 UTC 日。")
    if args.source==ANALYTICS:
        require(first>=date(2026,1,1) and (last-first).days<=31,
                "Analytics 原件限 2026-01-01 起的 1 至 31 个完整 UTC 日。")
    args.begin,args.stop = ((day-date(1970,1,1)).days*DAY for day in (first,last))
    args.output = args.output.absolute()
    require(args.output.name not in ("",".","..") and not os.path.lexists(args.output)
            and args.output.parent.resolve(strict=True)==args.output.parent,
            "请选择没有链接或上级跳转的全新输出目录。")
    tools = Path(__file__).resolve().parent
    require(tools.name!="tools" or not args.output.is_relative_to(tools.parent),
            "请将 --output 指向安装包外的全新目录。")
    args.organization = _organization(args.organization,args.source)
    return args


def _input(path,room,suffix=".json",*,private=False):
    path = path.absolute()
    require(path.suffix.lower()==suffix and path.resolve(strict=True)==path and stat.S_ISREG(path.lstat().st_mode),
            "请指定不含链接或上级跳转的原件。")
    if private:
        folder = path.parent.stat()
        selected = path.lstat()
        require(folder.st_uid==os.geteuid() and not folder.st_mode&0o077,
                "Analytics 原件含身份信息，请存放在仅本人可访问的私有目录。")
    with os.fdopen(os.open(path,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK),"rb") as stream:
        info = os.fstat(stream.fileno())
        require(stat.S_ISREG(info.st_mode) and 0<info.st_size<=room,"分页文件为空或合计超过 12 MiB。")
        if private:
            require(os.path.samestat(folder,path.parent.lstat()) and os.path.samestat(selected,info)
                    and info.st_uid==os.geteuid() and info.st_nlink==1 and not info.st_mode&0o7022,
                    "请选择本人所有、无硬链接且其他人不可写的原件。")
        raw = stream.read(info.st_size+1)
        require(len(raw)==info.st_size and os.fstat(stream.fileno()).st_ctime_ns==info.st_ctime_ns)
        return raw


def _hidden(message):
    require(sys.stdin.isatty() and sys.stderr.isatty(),"需要本人在私有终端输入，不可重定向。")
    with warnings.catch_warnings():
        warnings.simplefilter("error",getpass.GetPassWarning)
        return getpass.getpass(message+"（隐藏输入） ")


def _organization(value="",source=SOURCE):
    organization = value or _hidden("请输入组织 ID")
    if source in (ANTHROPIC,ANALYTICS):
        if re.fullmatch(r"[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}",organization,re.I):
            return organization.lower()
        require(re.fullmatch(r"org_[a-zA-Z0-9]{1,128}",organization),"请输入 Anthropic 组织 UUID 或 org_ 开头的组织标识。")
        return organization
    require(re.fullmatch(r"org-[a-zA-Z0-9_-]{1,128}",organization),"组织标识格式不符。")
    return organization


def _prompt():
    key = _hidden("本次只查组织成本。请输入已授权的 OpenAI 组织管理密钥")
    require(re.fullmatch(r"[!-~]{16,1024}",key),"未收到有效的管理密钥。")
    return key


def _page(args,key,cursor,room,deadline):
    query = dict(start_time=args.begin,end_time=args.stop,bucket_width="1d",group_by="project_id",
                 limit=min(180,(args.stop-args.begin)//DAY))
    if cursor is not None:
        query["page"] = cursor
    # No proxy or SDK defaults, environment token, redirect handler or automatic
    # retry. Only the cursor may change during this explicitly authorized query.
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    context.load_default_certs()
    remaining = deadline-monotonic()
    require(remaining>0,"本次查询超时。")
    with closing(http.client.HTTPSConnection(HOST,443,context=context,timeout=min(10,remaining))) as conn:
        conn.request("GET","/v1/organization/costs?"+urlencode(query),headers={
            "Authorization":"Bearer "+key,"OpenAI-Organization":args.organization,"Accept":"application/json"})
        response = conn.getresponse()
        if response.status!=200:
            if response.status in (401,403):
                raise Invalid("平台拒绝访问，请核对组织和成本读取权限。")
            raise Invalid("成本接口未成功返回，未跟随跳转或重试。")
        require(response.getheader("OpenAI-Organization",args.organization)==args.organization,
                "返回的组织与指定组织不符。")
        raw = bytearray()
        while len(raw)<=room:
            require(monotonic()<deadline,"本次查询超时。")
            block = response.read1(min(room+1-len(raw),65536))
            if not block:
                break
            raw.extend(block)
        require(0<len(raw)<=room,"成本数据为空或超过 12 MiB。")
        require(response.getheader("Content-Length",str(len(raw)))==str(len(raw)))
        return bytes(raw)


def _unique(pairs):
    obj = dict(pairs)
    require(len(obj)==len(pairs))
    return obj


def _identity(obj,kind,organization):
    require(type(obj) is dict and obj.get("object")==kind and not obj.get("error") and not obj.get("errors")
            and obj.get("success",True) is True and obj.get("ok",True) is True)
    require(obj.get("status","ok") in ("ok","success") and obj.get("code",200) in (200,"200"))
    for field in ("organization_id","org_id","organization"):
        if field in obj:
            require(obj[field]==organization,"原件中的组织与指定组织不符。")


def _tag(kind,*values,source=SOURCE):
    # Project and workspace identifiers are stable within an organization,
    # never treated as a person's identifier or displayed in the clear.
    data = json.dumps([source,kind,*values],separators=(",",":")).encode()
    return kind+"-"+sha256(data).hexdigest()[:24]


def _project(item,organization):
    require(all(item.get(k) is None for k in ("api_key_id","user_id","api_source","line_item",
            "model_family","completion_window")),"请仅按项目分组导出成本，勿混入个人、密钥或明细分组。")
    value = item.get("project_id")
    if value is None or value=="" or isinstance(value,str) and value.lower() in ("shared","unknown","null","unassigned"):
        return ""
    require(isinstance(value,str) and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,127}",value))
    return _tag("project",organization,value)


def _amount(amount):
    require(type(amount) is dict)
    value,currency = amount.get("value"),amount.get("currency")
    require(type(value) in (int,Decimal) and type(currency) is str and currency.isascii()
            and currency.upper() in _CURRENCIES and currency in (currency.upper(),currency.lower()),
            "金额或币种缺失，无法核对。")
    return _billed(Decimal(value)),currency.upper()


def _billed(value):
    require(value.is_finite() and (not value or value.adjusted()<24),"计费金额超出工作台范围。")
    # Quantize with Inexact trapped. Never round a source amount into a valid line.
    return value.quantize(Decimal("1e-30"))


def _workspace(value,organization):
    # null can be an ungrouped total or the default workspace. Never guess.
    if value is None:
        return ""
    require(isinstance(value,str) and re.fullmatch(r"wrkspc_[a-zA-Z0-9]{1,128}",value),
            "工作区标识格式不符，请核对原始工作区 ID。")
    return _tag("workspace",organization,value,source=ANTHROPIC)


def _usd(cents,currency):
    require(currency=="USD" and isinstance(cents,str)
            and re.fullmatch(r"-?[0-9]{1,26}(?:\.[0-9]{1,40})?",cents),
            "Anthropic 成本须为 USD 美分十进制字符串。")
    return _billed(Decimal(cents).scaleb(-2))


def _anthropic_result(item,organization):
    # The legacy response has no provider discriminator. Accept only the
    # documented shape and reject mixed dimensions, including subtotals.
    require(type(item) is dict and _COST_FIELDS <= item.keys() <= (_COST_FIELDS | _COST_DETAILS)
            and all(item.get(k) is None for k in _COST_DETAILS),
            "请使用 Anthropic cost_report 原件，未分组或仅按工作区分组，勿混入描述明细。")
    workspace = _workspace(item["workspace_id"],organization)
    return workspace,_usd(item["amount"],item["currency"]),item["currency"]


def _actor_tag(kind,value,organization):
    prefix = _ACTORS[kind][0]
    require(isinstance(value,str) and re.fullmatch(prefix+r"[A-Za-z0-9]{1,128}",value),
            "请核对平台归因类型与标识。不要输入邮箱、名称或密钥本身。")
    return _tag("actor",organization,kind,value,source=ANALYTICS)


def _actor(group,organization):
    require(type(group) is dict and "actor" in group and
            all(k in _DIMENSIONS and v is None for k,v in group.items() if k!="actor"),
            "仅支持 group_by[]=actor 单一维度，不能混入项目、密钥或其他分组。")
    actor = group["actor"]
    if actor is None:
        # Several different identities may be withheld as null in a single day.
        return "unknown",""
    require(type(actor) is dict and type(actor.get("type")) is str)
    kind = actor["type"]
    if kind=="federated_actor":
        # There is no tagged actor ID. Never turn a principal or email into a user.
        provider = actor.get("provider")
        fields = {"aws":{"account_id","signed_principal"},"azure":{"subscription_id"},
                  "gcp":{"project_number"},"oidc":{"issuer"}}
        require(actor.keys()=={"type","provider","subject"} and
                (actor["subject"] is None or type(actor["subject"]) is str) and type(provider) is dict
                and type(provider.get("type")) is str and provider["type"] in fields
                and provider.keys()=={"type"}|fields[provider["type"]]
                and all(type(v) is str or k=="issuer" and v is None for k,v in provider.items()))
        return kind,""
    require(kind in _ACTORS)
    field = _ACTORS[kind][1]
    if kind=="user_actor":
        require(actor.keys()=={"type",field,"name","email_address","deleted"} and type(actor["deleted"]) is bool
                and all(actor[k] is None or type(actor[k]) is str for k in ("name","email_address")))
    else:
        require(actor.keys()=={"type",field})
    return kind,_actor_tag(kind,actor[field],organization)


def _analytics_usd(cents,currency):
    require(type(cents) is str and re.fullmatch(r"[0-9]{1,26}\.[0-9]{6}",cents),
            "Analytics 美分须为六位小数的 USD 字符串，请勿混用美元或旧报表。")
    return _usd(cents,currency)


def _analytics_result(item,organization):
    require(type(item) is dict and item.keys()=={"starting_at","ending_at","group","cost"})
    cost = item["cost"]
    require(type(cost) is dict and cost.keys()=={"amount","list_amount","currency","requests"}
            and type(cost["requests"]) is int and cost["requests"]>=0)
    _analytics_usd(cost["list_amount"],cost["currency"])  # List price never enters the total.
    amount = _analytics_usd(cost["amount"],cost["currency"])
    kind,sub = _actor(item["group"],organization)
    extra = dict(actorTag=sub or None,actorType=kind,amountCents=cost["amount"])
    return _day(item["starting_at"]),_day(item["ending_at"]),sub,amount,"USD",extra


def _day(stamp):
    require(type(stamp) is str and re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T00:00:00(?:\.0+)?(?:Z|\+00:00)",stamp),
            "Analytics 请按 time_bucket_width=1d 导出 UTC 整日原件。")
    return (date.fromisoformat(stamp[:10])-date(1970,1,1)).days*DAY


class _Analytics:
    """Rows may span pages and are sparse. Recheck the same invariants on local lookup."""

    def __init__(self,begin,stop):
        require(0<stop-begin<=31*DAY and begin>=_day("2026-01-01T00:00:00Z"))
        self.begin,self.stop = begin,stop
        self.refreshed = None
        self.missing = set(range(begin,stop,DAY))
        self.seen = set()
        self.kinds = {}
        self.previous = None
        self.by_time = self.by_amount = True
        self.total = Decimal(0)

    def refresh(self,stamp):
        require(type(stamp) is str and re.fullmatch(
            r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}(?:\.[0-9]{1,9})?(?:Z|\+00:00)",stamp)
            and datetime.fromtimestamp(self.stop,timezone.utc)<=datetime.fromisoformat(stamp)<=datetime.now(timezone.utc)
            and self.refreshed in (None,stamp),"请使用同一批次、已刷新到查询结束边界的 Analytics 原页。")
        self.refreshed = stamp

    def record(self,start,end,sub,kind,amount):
        require(self.begin<=start<end<=self.stop and end==start+DAY,"Analytics 必须是所选范围内的 UTC 整日。")
        if kind in _ACTORS:
            require(re.fullmatch(r"actor-[0-9a-f]{24}",sub) and (start,sub) not in self.seen
                    and self.kinds.setdefault(sub,kind)==kind,
                    "归因标识缺失、类型冲突或同一身份同日重复，请检查原件和分页。")
            self.seen.add((start,sub))
        else:
            require(kind in ("unknown","federated_actor") and sub=="")
        if self.previous is not None:
            day,cost = self.previous
            self.by_time &= day<start or day==start and cost>=amount
            self.by_amount &= cost>=amount
            require(self.by_time or self.by_amount,"请按原始分页顺序导入。建议按日期升序、同日金额降序导出。")
        self.previous = start,amount
        self.missing.discard(start)
        self.total += amount

    def absent_days(self):
        return [_instant(day)[:10] for day in sorted(self.missing)]


def _money(n):
    text = format(n,"f") if n else "0"
    return text.rstrip("0").rstrip(".") if "." in text else text


def _instant(seconds):
    return datetime.fromtimestamp(seconds,timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _anthropic_day(bucket,expected):
    require(type(bucket) is dict and bucket.keys()=={"starting_at","ending_at","results"})
    for key,day in (("starting_at",expected),("ending_at",expected+DAY)):
        # Only accept exact UTC midnight. Do not truncate fractional seconds.
        stamp = bucket[key]
        require(isinstance(stamp,str) and re.fullmatch(_instant(day)[:-1]+r"(?:\.0+)?(?:Z|\+00:00)",stamp),
                "Anthropic 日报须按 UTC 整日连续排列，请核对缺页、重复或乱序。")
    return expected,expected+DAY


def _columns(source):
    return COLUMNS+("x_ZhanActorType",) if source==ANALYTICS else COLUMNS


def _build(args):
    stream = StringIO(newline="")
    writer = csv.writer(stream)
    writer.writerow(_columns(args.source))
    anthropic = args.source==ANTHROPIC
    analytics = _Analytics(args.begin,args.stop) if args.source==ANALYTICS else None
    provider = PROVIDERS[args.source]
    account = _tag("account",args.organization,source=args.source)
    interval = (_instant(args.begin),_instant(args.stop))
    lines,pages,totals = [],[],{}

    def record(page,bucket_no,row,start,end,sub,amount,currency,extra):
        require(len(lines)<10000,"单次最多核对 10,000 行，请缩小日期范围。")
        if analytics:
            analytics.record(start,end,sub,extra["actorType"],amount)
        totals[currency] = totals.get(currency,Decimal(0))+amount
        # Compatibility columns describe the selected cost interval.
        # The API does not establish invoice dates, payment or ownership.
        writer.writerow((_money(amount),currency,account,sub,*interval,
            _instant(start),_instant(end),"Usage","",provider,provider,args.source,page,bucket_no,row)
            + ((extra["actorType"],) if analytics else ()))
        lines.append(dict(csvLine=len(lines)+2,page=page,bucket=bucket_no,result=row,
                          **extra,currency=currency,amount=_money(amount)))

    expected,room = args.begin,MAX_BYTES
    cursor,seen = None,set()
    key = _prompt() if args.read_once else None
    deadline = monotonic()+60
    page,more = 0,True
    while more:
        page += 1
        require(room>0 and (analytics is not None or expected<args.stop))
        if args.input:
            require(page<=len(args.input),"原件标记还有下一页，请补齐分页。")
            raw = _input(args.input[page-1],room,private=bool(analytics))
        else:
            raw = _page(args,key,cursor,room,deadline)
        room -= len(raw)
        doc = json.loads(raw.decode("utf-8"),object_pairs_hook=_unique,parse_float=Decimal,
                         parse_constant=lambda _:require(False))
        if analytics:
            require(type(doc) is dict and doc.keys()=={"data","has_more","next_page","data_refreshed_at"},
                    "请使用完整的 Anthropic analytics/cost 原页，不能混入旧版成本或用量报表。")
            analytics.refresh(doc["data_refreshed_at"])
        elif anthropic:
            require(type(doc) is dict and doc.keys()=={"data","has_more","next_page"},
                    "请选择完整的 Anthropic cost_report 页，不能混用 analytics/cost 或其他来源。")
        else:
            _identity(doc,"page",args.organization)
        buckets,more,cursor = doc.get("data"),doc.get("has_more"),doc.get("next_page")
        limit = 1000 if analytics else 31 if anthropic else 180
        require(type(buckets) is list and 1<=len(buckets)<=limit and type(more) is bool)
        if more:
            require(isinstance(cursor,str) and re.fullmatch(r"[!-~]{1,2048}",cursor) and cursor not in seen)
            seen.add(cursor)
        else:
            require(cursor is None)
        digest = sha256(raw).hexdigest()
        if analytics:
            # Analytics paginates individual rows. There is no enclosing daily bucket.
            pages.append(dict(page=page,sha256=digest,buckets=1,rows=len(buckets)))
            for row,item in enumerate(buckets,1):
                record(page,1,row,*_analytics_result(item,args.organization))
            continue
        pages.append(dict(page=page,sha256=digest,buckets=len(buckets)))
        for bucket_no,bucket in enumerate(buckets,1):
            if anthropic:
                start,end = _anthropic_day(bucket,expected)
            else:
                _identity(bucket,"bucket",args.organization)
                start,end = bucket.get("start_time"),bucket.get("end_time")
            results = bucket.get("results")
            require(type(start) is int and type(end) is int and type(results) is list
                    and start==expected and end==start+DAY and end<=args.stop,
                    "每日区间与查询范围不符，存在缺页、重复或乱序。")
            expected = end
            grouped = set()
            for row,item in enumerate(results,1):
                if anthropic:
                    sub,amount,currency = _anthropic_result(item,args.organization)
                    extra = dict(workspaceTag=sub or None,amountCents=item["amount"])
                else:
                    _identity(item,"organization.costs.result",args.organization)
                    sub = _project(item,args.organization)
                    amount,currency = _amount(item.get("amount"))
                    extra = dict(projectTag=sub or None)
                if anthropic or sub:
                    require((sub,currency) not in grouped,"同一天的同一分组和币种出现多次，请核对分组。")
                    grouped.add((sub,currency))
                record(page,bucket_no,row,start,end,sub,amount,currency,extra)
    require((analytics is not None or expected==args.stop) and (not args.input or page==len(args.input)))
    require(lines,"区间内未返回成本明细，不生成零额账单。")
    data = stream.getvalue().encode("utf-8")
    require(len(data)<=MAX_BYTES)
    receipt = dict(source=args.source,mode="offline" if args.input else "api",organizationTag=account,
                   organizationEvidence="declared" if args.input else "request-header",
                   queryStart=interval[0],queryEndExclusive=interval[1],pages=pages,lines=lines,
                   totals={currency:_money(cost) for currency,cost in sorted(totals.items())},
                   csvSha256=sha256(data).hexdigest(),
                   note="组织记录成本。账期列表示查询区间，类别和开票方列仅供导入兼容。无法证明付款、发票或成员归属。离线组织由本人指定。")
    if anthropic:
        receipt["note"] += ("Anthropic cost_report 按 UTC 日列示，原件美分换算为美元。"
                            "空工作区可能为默认工作区或未分组汇总。不含 Priority Tier 费用，最近一天可能不完整。")
    if analytics:
        receipt.update(dataRefreshedAt=analytics.refreshed,daysWithoutRows=analytics.absent_days())
        receipt["note"] += ("Analytics 按平台身份归因。仅将折后、抵扣前的 amount 从美分换算为美元。"
                            "不含另计的 Priority Tier 承诺费。无行日不补零，金额仍可能修订。"
                            "分页按原文件顺序，桶固定为 1。响应不回显请求条件，不能独立排除筛选或漏页。"
                            "服务账号、密钥、联合身份和归属未明的费用不能据此分给个人。"
                            "归属未明包括可见范围受限、平台未展示身份或无法归因等情况。")
    return data,receipt


def _analytics_positions(receipt,count,invalid):
    pages = receipt.get("pages")
    require(type(pages) is list and 1<=len(pages)<=count and receipt.get("mode")=="offline"
            and receipt.get("organizationEvidence")=="declared",invalid)
    positions = []
    for number,item in enumerate(pages,1):
        require(type(item) is dict and item.keys()=={"page","buckets","rows","sha256"}
                and type(item["page"]) is int and item["page"]==number
                and type(item["buckets"]) is int and item["buckets"]==1
                and type(item["sha256"]) is str and re.fullmatch(r"[0-9a-f]{64}",item["sha256"])
                and type(item["rows"]) is int and 1<=item["rows"]<=min(1000,count-len(positions)),invalid)
        positions.extend((number,1,row) for row in range(1,item["rows"]+1))
    require(len(positions)==count,invalid)
    return positions


def _locate(path,source):
    # No credentials or online lookup. Check the exact exported byte stream
    # and physical line indexes before asking about an identity.
    anthropic = source==ANTHROPIC
    analytics = source==ANALYTICS
    tag_key = "actorTag" if analytics else "workspaceTag" if anthropic else "projectTag"
    invalid = "核对文件与 CSV 的摘要、组织或行号不符，未提供定位。"
    require(path.name=="receipt.json","请选择原导出目录中的 receipt.json。")
    receipt = json.loads(_input(path,MAX_BYTES,private=analytics).decode("utf-8"),object_pairs_hook=_unique)
    data = _input(path.with_name("charges.csv"),MAX_BYTES,".csv",private=analytics)
    require(type(receipt) is dict and receipt.get("source")==source and
            receipt.get("csvSha256")==sha256(data).hexdigest(),invalid)
    lines = receipt.get("lines")
    require(type(lines) is list and 1<=len(lines)<=10000,invalid)
    if analytics:
        positions = _analytics_positions(receipt,len(lines),invalid)
        state = _Analytics(_day(receipt.get("queryStart")),_day(receipt.get("queryEndExclusive")))
        state.refresh(receipt.get("dataRefreshedAt"))
    columns = _columns(source)
    reader = csv.reader(StringIO(data.decode("utf-8"),newline=""),strict=True)
    require(next(reader,None)==list(columns) and reader.line_num==1,invalid)
    tags = []
    for number,index in enumerate(lines,2):
        cells = next(reader,None)
        require(cells and len(cells)==len(columns) and reader.line_num==number and type(index) is dict,invalid)
        row = dict(zip(columns,cells))
        require(row["x_ZhanSource"]==source and row["BillingAccountId"]==receipt.get("organizationTag")
                and row["ProviderName"]==row["InvoiceIssuerName"]==PROVIDERS[source]
                and type(index.get("csvLine")) is int and index["csvLine"]==number
                and tag_key in index and index[tag_key]==(row["SubAccountId"] or None)
                and index.get("currency")==row["BillingCurrency"] and index.get("amount")==row["BilledCost"]
                and all(type(index.get(k)) is int and index[k]>0 and str(index[k])==row[field]
                        for k,field in (("page","x_ZhanPage"),("bucket","x_ZhanBucket"),("result","x_ZhanRow"))),invalid)
        if analytics:
            amount = _analytics_usd(index.get("amountCents"),row["BillingCurrency"])
            require(_money(amount)==row["BilledCost"] and row["x_ZhanActorType"]==index.get("actorType")
                    and row["ChargeCategory"]=="Usage" and row["ChargeClass"]==""
                    and row["BillingPeriodStart"]==receipt["queryStart"]
                    and row["BillingPeriodEnd"]==receipt["queryEndExclusive"]
                    and positions[number-2]==(index["page"],index["bucket"],index["result"]),invalid)
            state.record(_day(row["ChargePeriodStart"]),_day(row["ChargePeriodEnd"]),
                         row["SubAccountId"],row["x_ZhanActorType"],amount)
        elif anthropic:
            require(_money(_usd(index.get("amountCents"),row["BillingCurrency"]))==row["BilledCost"],invalid)
        tags.append((row["SubAccountId"],row.get("x_ZhanActorType")))
    require(next(reader,None) is None,invalid)
    if analytics:
        require(receipt.get("daysWithoutRows")==state.absent_days()
                and receipt.get("totals")=={"USD":_money(state.total)},invalid)
    organization = _organization(source=source)
    require(receipt.get("organizationTag")==_tag("account",organization,source=source),invalid)
    kind = None
    if analytics:
        value = _hidden("请输入 user_、svac_ 或 apikey_ 开头的原始归因 ID，勿输入密钥本身")
        kind = next((k for k,v in _ACTORS.items() if value.startswith(v[0])),None)
        require(kind,"请提供平台用户、服务账号或密钥的标识。联合身份及归属未明行不能定位。")
        label,tag = _ACTORS[kind][2],_actor_tag(kind,value,organization)
    else:
        label = "工作区" if anthropic else "项目"
        value = _hidden(f"请输入{label} ID，无需管理密钥")
        tag = _workspace(value or None,organization) if anthropic else _project({"project_id":value},organization)
        require(tag,f"共享或缺少{label}的行不自动归属。")
    found = [str(number) for number,pair in enumerate(tags,2) if pair==(tag,kind)]
    if found:
        print("CSV 行号　"+"、".join(found))
        print(f"仅对应此{label}，请另行核对实际操作者及成员归属。")
    else:
        print(f"原表中未找到该{label}。无{label}标识的行不参与匹配。")


def _save(path,data,receipt):
    path.mkdir(mode=0o700)
    folder = os.open(path,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW)
    try:
        info = os.fstat(folder)
        require(info.st_uid==os.geteuid() and not info.st_mode&0o077 and os.path.samestat(path.lstat(),info))
        for name,content in (("receipt.json",json.dumps(receipt,ensure_ascii=False,indent=2).encode()+b"\n"),
                             ("charges.csv",data)):
            # Publish only complete files, and publish the importable CSV last.
            temporary = "."+name+".partial"
            fd = os.open(temporary,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600,dir_fd=folder)
            with os.fdopen(fd,"wb") as f:
                f.write(content)
                f.flush()
                os.fsync(fd)
            os.link(temporary,name,src_dir_fd=folder,dst_dir_fd=folder,follow_symlinks=False)
            os.unlink(temporary,dir_fd=folder)
    finally:
        os.close(folder)


def main(argv=None):
    try:
        args = options(argv)
        with localcontext() as context:
            context.prec = 64  # 24 integral + 30 fractional + at most four carry digits.
            context.traps[Inexact] = True
            if args.locate:
                _locate(args.locate,args.source)
                return 0
            data,receipt = _build(args)
        _save(args.output,data,receipt)
    except Invalid as exc:
        print(str(exc),file=sys.stderr)
        return 2
    except (KeyboardInterrupt,EOFError,getpass.GetPassWarning):
        print("输入已取消或私有终端不可用。",file=sys.stderr)
        return 2
    except (ValueError,OSError,ArithmeticError,RecursionError,RuntimeError,http.client.HTTPException,csv.Error):
        print("未完成。请核对原件、金额精度、目录权限及连接。勿使用残缺输出。",file=sys.stderr)
        return 2
    label = "本机原件" if args.input else "组织接口"
    print(f"{label}共 {len(receipt['pages'])} 页，{len(receipt['lines'])} 行。已生成 charges.csv 和 receipt.json。")
    if args.source==ANTHROPIC:
        print("Anthropic 美分已换算为美元。不含 Priority Tier 费用，最近一天可能不完整。")
    if args.source==ANALYTICS:
        print("Analytics 折后、抵扣前美分已换算为美元。只按原件身份归因，不能独立排除筛选或漏页。")
        print("无行日期（UTC，不补零）　"+("、".join(receipt["daysWithoutRows"]) or "无"))
        if any(line["actorType"]=="unknown" for line in receipt["lines"]):
            print("含归属未明的费用，可能与可见范围受限或平台未展示身份有关。")
        print("平台归因不能证明实际操作者、付款或发票。")
    else:
        print("仅核对组织记录成本，不能证明付款、发票或个人归属。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
