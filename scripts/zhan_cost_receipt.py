"""绽 · OpenAI 和 Anthropic 组织成本核对。不能证明付款、发票或个人归属。

在安装包根目录 zhan-project 运行。将示例路径换成安装包外的私有绝对路径。
输出目录由工具新建，其上一级须已存在。源码版将 tools/ 换成 scripts/。

离线导入（按返回顺序选择全部原始 JSON 页）。默认 OpenAI，仅按项目分组。
  python3 -IB tools/zhan_cost_receipt.py --organization --start 2026-12-01 --end 2026-12-03 --input /个人目录/第1页.json /个人目录/第2页.json --output /个人目录/本次项目成本

Anthropic 仅接受已导出的 /v1/organizations/cost_report 日报，未分组或仅按
workspace_id 分组。金额从美分精确换算为美元。请勿混用 analytics/cost。
  python3 -IB tools/zhan_cost_receipt.py --provider anthropic --organization --start 2026-12-01 --end 2026-12-03 --input /个人目录/日报.json --output /个人目录/本次工作区成本
该报表不含 Priority Tier 费用，最近一天可能不完整。空工作区可表示默认工作区
或未分组汇总，保持未分配。请始终使用同一组织标识（UUID 或 org_ 开头）。

--organization 后不写值可在终端隐藏输入组织 ID。仅测试时建议直接给出样例标识。
在本机找 CSV 行号，无需联网或密钥。按提示输入组织和项目或工作区 ID。
  python3 -IB tools/zhan_cost_receipt.py --locate-project /个人目录/本次项目成本/receipt.json
  python3 -IB tools/zhan_cost_receipt.py --locate-workspace /个人目录/本次工作区成本/receipt.json

仅 OpenAI 且本人获准使用组织管理密钥时，可将 --input 及其文件换为 --read-once。
密钥只通过私有终端的隐藏提示输入。只读官方成本接口，逐页一次，失败不重试。
日期按 UTC 计算，含开始日，不含结束日。输出 charges.csv 和 receipt.json。
请在私有位置保留来源原件。摘要能核对所选文件，不能证明离线文件来自平台。

Protocol only. No SDK, credentials or third-party implementation bundled.
https://developers.openai.com/api/reference/resources/admin/subresources/organization/subresources/usage/methods/costs
OpenAI Python SDK 3.76.1 (Apache-2.0), admin.organization.usage.costs.
https://platform.claude.com/docs/en/api/beta/organization/cost_report/retrieve
https://platform.claude.com/docs/en/manage-claude/usage-cost-api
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
PROVIDERS = {SOURCE:"OpenAI",ANTHROPIC:"Anthropic"}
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
    parser.add_argument("--provider",action=Once,choices=("openai","anthropic"),help="默认 openai，anthropic 仅限本机原件")
    parser.add_argument("--start",action=Once,help="开始日 YYYY-MM-DD")
    parser.add_argument("--end",action=Once,help="结束日 YYYY-MM-DD，最多 366 个完整 UTC 日")
    parser.add_argument("--organization",nargs="?",const="",action=Once,help="本人指定组织，省略值则隐藏输入")
    parser.add_argument("--output",action=Once,type=Path,help="安装包外的全新目录，上一级须已存在")
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--input",action="extend",nargs="+",type=Path,help="只读本机原始 JSON 页，无需密钥")
    mode.add_argument("--read-once",action="count",default=0,help="向 OpenAI 只查询一次所选组织的项目成本，自动读完分页")
    mode.add_argument("--locate-project",action=Once,type=Path,metavar="receipt.json",help="本机核对同目录的 charges.csv 并找项目行号")
    mode.add_argument("--locate-workspace",action=Once,type=Path,metavar="receipt.json",help="本机核对同目录的 charges.csv 并找工作区行号")
    args = parser.parse_args(argv)
    export = (args.organization,args.start,args.end,args.output)
    if args.locate_project or args.locate_workspace:
        require(args.provider is None and all(value is None for value in export),"查行号时只需指定定位选项和核对文件。")
        return args
    args.source = ANTHROPIC if args.provider=="anthropic" else SOURCE
    require(args.source!=ANTHROPIC or args.input,"Anthropic 仅支持 --input 导入本机成本原件。")
    require(None not in export,"导出需指定 --organization、--start、--end 及 --output。")
    require(args.read_once<=1,"一次只可指定一项查询。")
    try:
        first,last = date.fromisoformat(args.start),date.fromisoformat(args.end)
        require(first.isoformat()==args.start and last.isoformat()==args.end)
    except ValueError:
        raise Invalid("日期格式应为 YYYY-MM-DD。") from None
    require(date(1970,1,1)<=first<last<=datetime.now(timezone.utc).date()
            and (last-first).days<=366,"请指定 1 至 366 个已结束的 UTC 日。")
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


def _input(path,room,suffix=".json"):
    path = path.absolute()
    require(path.suffix.lower()==suffix and path.resolve(strict=True)==path and stat.S_ISREG(path.lstat().st_mode),
            "请指定不含链接或上级跳转的原件。")
    with os.fdopen(os.open(path,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK),"rb") as stream:
        info = os.fstat(stream.fileno())
        require(stat.S_ISREG(info.st_mode) and 0<info.st_size<=room,"分页文件为空或合计超过 12 MiB。")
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
    if source==ANTHROPIC:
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


def _build(args):
    stream = StringIO(newline="")
    writer = csv.writer(stream)
    writer.writerow(COLUMNS)
    anthropic = args.source==ANTHROPIC
    provider = PROVIDERS[args.source]
    account = _tag("account",args.organization,source=args.source)
    interval = (_instant(args.begin),_instant(args.stop))
    lines,pages,totals = [],[],{}
    expected,room = args.begin,MAX_BYTES
    cursor,seen = None,set()
    key = _prompt() if args.read_once else None
    deadline = monotonic()+60
    page = 0
    while True:
        page += 1
        require(room>0 and expected<args.stop)
        if args.input:
            require(page<=len(args.input),"原件标记还有下一页，请补齐分页。")
            raw = _input(args.input[page-1],room)
        else:
            raw = _page(args,key,cursor,room,deadline)
        room -= len(raw)
        doc = json.loads(raw.decode("utf-8"),object_pairs_hook=_unique,parse_float=Decimal,
                         parse_constant=lambda _:require(False))
        if anthropic:
            require(type(doc) is dict and doc.keys()=={"data","has_more","next_page"},
                    "请选择完整的 Anthropic cost_report 页，不能混用 analytics/cost 或其他来源。")
        else:
            _identity(doc,"page",args.organization)
        buckets,more,cursor = doc.get("data"),doc.get("has_more"),doc.get("next_page")
        require(type(buckets) is list and 1<=len(buckets)<=(31 if anthropic else 180) and type(more) is bool)
        if more:
            require(isinstance(cursor,str) and re.fullmatch(r"[!-~]{1,2048}",cursor) and cursor not in seen)
            seen.add(cursor)
        else:
            require(cursor is None)
        pages.append(dict(page=page,sha256=sha256(raw).hexdigest(),buckets=len(buckets)))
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
            require(len(lines)+len(results)<=10000,"单次最多核对 10,000 行，请缩小日期范围。")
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
                totals[currency] = totals.get(currency,Decimal(0))+amount
                # Compatibility columns describe the selected cost interval.
                # The API does not establish invoice dates, payment or ownership.
                writer.writerow((_money(amount),currency,account,sub,*interval,
                    _instant(start),_instant(end),"Usage","",provider,provider,args.source,page,bucket_no,row))
                lines.append(dict(csvLine=len(lines)+2,page=page,bucket=bucket_no,result=row,
                                  **extra,currency=currency,amount=_money(amount)))
        if not more:
            break
    require(expected==args.stop and (not args.input or page==len(args.input)))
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
    return data,receipt


def _locate(path,source):
    # No credentials or online lookup. Check the exact exported byte stream
    # and physical line indexes before matching a project or workspace.
    anthropic = source==ANTHROPIC
    tag_key = "workspaceTag" if anthropic else "projectTag"
    invalid = "核对文件与 CSV 的摘要、组织或行号不符，未提供定位。"
    require(path.name=="receipt.json","请选择原导出目录中的 receipt.json。")
    receipt = json.loads(_input(path,MAX_BYTES).decode("utf-8"),object_pairs_hook=_unique)
    data = _input(path.with_name("charges.csv"),MAX_BYTES,".csv")
    require(type(receipt) is dict and receipt.get("source")==source and
            receipt.get("csvSha256")==sha256(data).hexdigest(),invalid)
    lines = receipt.get("lines")
    require(type(lines) is list and 1<=len(lines)<=10000,invalid)
    reader = csv.reader(StringIO(data.decode("utf-8"),newline=""),strict=True)
    require(next(reader,None)==list(COLUMNS) and reader.line_num==1,invalid)
    tags = []
    for number,index in enumerate(lines,2):
        cells = next(reader,None)
        require(cells and len(cells)==len(COLUMNS) and reader.line_num==number and type(index) is dict,invalid)
        row = dict(zip(COLUMNS,cells))
        require(row["x_ZhanSource"]==source and row["BillingAccountId"]==receipt.get("organizationTag")
                and row["ProviderName"]==row["InvoiceIssuerName"]==PROVIDERS[source]
                and index.get("csvLine")==number and tag_key in index and index[tag_key]==(row["SubAccountId"] or None)
                and index.get("currency")==row["BillingCurrency"] and index.get("amount")==row["BilledCost"]
                and all(type(index.get(k)) is int and index[k]>0 and str(index[k])==row[field]
                        for k,field in (("page","x_ZhanPage"),("bucket","x_ZhanBucket"),("result","x_ZhanRow"))),invalid)
        if anthropic:
            require(_money(_usd(index.get("amountCents"),row["BillingCurrency"]))==row["BilledCost"],invalid)
        tags.append(row["SubAccountId"])
    require(next(reader,None) is None,invalid)
    organization = _organization(source=source)
    require(receipt.get("organizationTag")==_tag("account",organization,source=source),invalid)
    label = "工作区" if anthropic else "项目"
    value = _hidden(f"请输入{label} ID，无需管理密钥")
    tag = _workspace(value or None,organization) if anthropic else _project({"project_id":value},organization)
    require(tag,f"共享或缺少{label}的行不自动归属。")
    found = [str(number) for number,value in enumerate(tags,2) if value==tag]
    if found:
        print("CSV 行号　"+"、".join(found))
        print(f"仅对应此{label}，请另行核对成员归属。")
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
            if args.locate_project or args.locate_workspace:
                _locate(args.locate_project or args.locate_workspace,ANTHROPIC if args.locate_workspace else SOURCE)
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
    print("仅核对组织记录成本，不能证明付款、发票或个人归属。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
