/**
 * Offline reader for the billing columns of FOCUS 1.0. No vendor, payment or identity API.
 * Column definitions: FinOps Open Cost and Usage Specification contributors, CC BY 4.0
 * https://github.com/FinOps-Open-Cost-and-Usage-Spec/FOCUS_Spec/tree/v1.0/specification
 * https://github.com/FinOps-Open-Cost-and-Usage-Spec/FOCUS_Spec/blob/v1.0/license.md
 * CSV conventions checked against FinOps Foundation's FOCUS 1.0 anonymized sample (CC BY 4.0):
 * https://github.com/FinOps-Open-Cost-and-Usage-Spec/FOCUS-Sample-Data/blob/adbdd17a132984d6e8583c149c236d2199c3f5bc/FOCUS-1.0/focus_sample.csv
 * https://creativecommons.org/licenses/by/4.0/  Original parser, no upstream implementation or data bundled.
 */
export class BillError extends Error {}
const categories = {Usage:"用量", Purchase:"购买", Tax:"税费", Credit:"抵扣", Adjustment:"调整"};
type Line = {origin?:number[]; actorType?:string; line:number; amount:bigint; type:string; correction:boolean; start:string; end:string};
export type BillGroup = {canGroup?:boolean;issuer?:number;source:string; period:string; currency:string; amount:bigint; rows:Line[]};
export type FocusBill = {groups:BillGroup[]; count:number; identical:number; sha256:string; costs:boolean; costProvider?:string; byActor?:boolean; references?:string};

/** Compare the paired files from the local converter. Never infer the completeness of the upstream report. */
export async function checkCostReceipt(file:File,bill:FocusBill):Promise<number> {
  const error=new BillError("核对文件与当前成本明细不符或内容不全，请重新选择同批次的原件。");
  try {
    if(!bill.costs||!file.size||file.size>limit||!file.name.endsWith(".json"))throw error;
    const text=new TextDecoder("utf-8",{fatal:true}).decode(await file.arrayBuffer());
    const doc=JSON.parse(text);
    const source=bill.byActor?"anthropic-analytics-costs/v1":bill.costProvider==="Anthropic"?
      "anthropic-organization-costs/v1":"openai-organization-costs/v1";
    const [start,end]=bill.groups[0].period.split(" 至 ");
    if(JSON.stringify(doc,null,2)+"\n"!==text||doc.source!==source||doc.csvSha256!==bill.sha256||
       doc.queryStart!==start+"T00:00:00Z"||doc.queryEndExclusive!==end+"T00:00:00Z"||
       !Array.isArray(doc.lines)||!Array.isArray(doc.pages)||doc.pages.length<1||
       doc.lines.length!==bill.count||!doc.totals||Array.isArray(doc.totals))throw error;
    let buckets=0;
    const offset:number[]=[];
    const perPage:number[]=doc.pages.map((p:Record<string,unknown>,i:number)=>{
      if(p.page!==i+1||typeof p.sha256!=="string"||!/^[0-9a-f]{64}$/.test(p.sha256)||
         !Number.isSafeInteger(p.buckets)||Number(p.buckets)<1||bill.byActor&&p.buckets!==1)throw error;
      if(Number(p.buckets)>(bill.costProvider==="Anthropic"?31:180))throw error;
      offset.push(buckets);buckets+=Number(p.buckets);
      return 0;
    });
    if(!bill.byActor && Date.parse(end)-Date.parse(start)!==buckets*86400000)throw error;
    const key=bill.byActor?"actorTag":bill.costProvider==="Anthropic"?"workspaceTag":"projectTag";
    const ids=doc.lines.map((l:Record<string,unknown>)=>l[key]);
    if(!bill.references||ids.some((v:unknown)=>v!==null&&typeof v!=="string")||
       await refDigest(doc.organizationTag,ids)!==bill.references)throw error;
    if(bill.byActor) {
      const refreshed=doc.dataRefreshedAt;
      const days=new Set(bill.groups.flatMap(group=>group.rows.map(r=>r.start)));
      const missing=[];
      for(let day=Date.parse(start);day<Date.parse(end);day+=86400000) {
        const stamp=new Date(day).toISOString().slice(0,10);
        if(!days.has(stamp))missing.push(stamp);
      }
      if(doc.mode!=="offline"||doc.organizationEvidence!=="declared"||typeof refreshed!=="string"||
         !/^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(?:\.\d{1,9})?(?:Z|\+00:00)$/.test(refreshed)||
         !(Date.parse(end)<=Date.parse(refreshed)&&Date.parse(refreshed)<=Date.now())||
         new Date(refreshed).toISOString().slice(0,19)!==refreshed.slice(0,19)||
         JSON.stringify(doc.daysWithoutRows)!==JSON.stringify(missing))throw error;
    }
    const totals=new Map<string,bigint>();
    for(const group of bill.groups) {
      const {currency}=group;
      totals.set(currency,(totals.get(currency)??0n)+group.amount);
      for(const row of group.rows) {
        const l=doc.lines[row.line-2],page=doc.pages[l.page-1];
        if(!page||!row.origin||l.csvLine!==row.line||l.amount!==money(currency,row.amount).split(" ")[1]||
           l.currency!==currency||l.page!==row.origin[0]||l.bucket!==row.origin[1]||
           l.result!==row.origin[2]||l.bucket>page.buckets)throw error;
        if(!bill.byActor&&(Date.parse(row.end)-Date.parse(row.start)!==86400000||
            Date.parse(row.start)!==Date.parse(start)+(offset[l.page-1]+l.bucket-1)*86400000))throw error;
        perPage[l.page-1]++;
        if(bill.byActor&&l.actorType!==row.actorType)throw error;
        if(bill.costProvider==="Anthropic") {
          const cents=bill.byActor?/^\d{1,26}\.\d{6}$/:/^-?\d{1,26}(?:\.\d{1,40})?$/;
          if(typeof l.amountCents!=="string"||!cents.test(l.amountCents)||
             amount(l.amountCents+"e-2",row.line)!==row.amount)throw error;
        }
      }
    }
    if(bill.byActor&&perPage.some((n,i)=>!n||doc.pages[i].rows!==n))throw error;
    if(Object.keys(doc.totals).length!==totals.size)throw error;
    for(const [code,value] of totals)if(doc.totals[code]!==money(code,value).split(" ")[1])throw error;
    return perPage.length;
  } catch {throw error;}
}

async function refDigest(account:string,ids:Array<string|null>) {
  return fingerprint(new TextEncoder().encode(JSON.stringify([account,ids])).buffer);
}

export async function fingerprint(bytes:ArrayBuffer) {
  return Array.from(new Uint8Array(await crypto.subtle.digest("SHA-256",bytes)),v=>v.toString(16).padStart(2,"0")).join("");
}
const limit = 12 * 1024 * 1024;

// Physical start lines are unique even when one quoted cell spans several lines.
export function locateCharge(bill:FocusBill, input:string) {
  if (!/^[0-9]{1,8}$/.test(input)) return;
  const line=Number(input);
  for (const [index,group] of bill.groups.entries()) {
    const row=group.rows.find(r=>r.line===line);
    if (row) return {index,row};
  }
}

type Counts = Record<"queued"|"running"|"answered"|"cancelled"|"unknown"|"measured",number> &
  {prompt:number|null; completion:number|null; elapsedMs:number|null};
export type LocalActivity = {actor:string; date:string; topic:boolean; summary:Counts};

// Same read-only dialogue/activity summary as the member filter. Never derive a cost from it.
export function activityHint({date,topic,summary:s}:LocalActivity) {
  const scope=(date || "近七天")+" · "+(topic ? "所选话题" : "全部话题");
  const states=[s.queued,s.running,s.answered,s.cancelled,s.unknown];
  const total=states.reduce((n,v)=>n+v,0);
  if (![...states,total,s.measured].every(v=>Number.isSafeInteger(v) && v>=0) || s.measured>s.answered)
    return scope+" · 本机用量待核。";
  if (!total) return scope+" · 没有分配给这位成员的回复。";
  const parts=["排队预留 "+s.queued,"回复中 "+s.running,"已答 "+s.answered];
  if (s.unknown) parts.push("结果待核 "+s.unknown);
  if (s.cancelled) parts.push("已取消 "+s.cancelled);
  const measured=s.measured && [s.prompt,s.completion].every(v=>v!==null && Number.isSafeInteger(v) && v>0)
    && s.elapsedMs!==null && Number.isSafeInteger(s.elapsedMs) && s.elapsedMs>=0 ? s.measured : 0;
  if (measured) parts.push("已核 "+measured+" 次回复，输入 "+s.prompt+"、输出 "+s.completion+" 词元");
  if (s.answered>measured) parts.push((s.answered-measured)+" 次回复用量待核");
  return scope+" · "+parts.join("，")+"。";
}

function fail(line:number, reason:string):never {
  throw new BillError("原件第 "+line+" 行"+reason+"，本次未计入任何金额。");
}

// Track physical file lines across quoted commas, escaped quotes and embedded CR/LF.
export function* records(text:string) {
  let i=0, line=1;
  while (i<text.length) {
    const start=line, cells:string[]=[];
    for (;;) {
      let value="";
      if (text[i]==='"') {
        let begin=++i;
        for (;;) {
          const quote=text.indexOf('"',begin);
          if (quote<0) fail(start,"的引号未闭合");
          const part=text.slice(begin,quote);
          line+=part.match(/\r\n?|\n/g)?.length??0;
          value+=part;
          i=quote+1;
          if (text[i]!=='"') break;
          value+='"'; begin=++i;
        }
        if (i<text.length && !",\r\n".includes(text[i])) fail(start,"的引号后有多余内容");
      } else {
        const begin=i;
        while (i<text.length && !",\r\n".includes(text[i])) {
          if (text[i]==='"') fail(start,"的引号位置不正确");
          i++;
        }
        value=text.slice(begin,i);
      }
      if (cells.length>=192 || value.length>65536) fail(start,"的字段过多或过长");
      cells.push(value);
      if (text[i]!==",") break;
      i++;
    }
    if (i<text.length) {
      if (text[i]==="\r" && text[i+1]==="\n") i++;
      i++; line++;
    }
    if (cells.length>1 || cells[0]) yield {line:start,cells};
  }
}

// FOCUS permits decimal and E notation. Never round via a binary floating-point amount.
const places=30;
export function amount(value:string,line:number) {
  const hit=/^(-?)(\d{1,40})(?:\.(\d{1,40}))?(?:[Ee](-?\d{1,2}))?$/.exec(value);
  if (!hit) fail(line,"的 BilledCost 不是有效十进制数");
  const fraction=hit[3]??"";
  const n=BigInt(hit[1]+hit[2]+fraction);
  const exponent=places-fraction.length+Number(hit[4]??0);
  if (exponent<0 && n%10n**BigInt(-exponent)!==0n) fail(line,"的计费精度超过小数点后 30 位");
  const scaled=exponent<0 ? n/10n**BigInt(-exponent) : n*10n**BigInt(exponent);
  if (scaled<=-(10n**54n) || scaled>=10n**54n) fail(line,"的计费金额过大");
  return scaled;
}

export function money(currency:string, value:bigint) {
  const digits=(value<0n ? -value : value).toString().padStart(places+1,"0");
  const fraction=digits.slice(-places).replace(/0+$/,"");
  return currency+" "+(value<0n?"-":"")+digits.slice(0,-places)+(fraction?"."+fraction:"");
}

// The official CSV sample uses UTC database timestamps in addition to the normative ISO format.
function instant(raw:string,line:number) {
  const m=/^(\d{4}-\d\d-\d\d)(?:T(\d\d:\d\d:\d\d)Z| (\d\d:\d\d:\d\d))$/.exec(raw);
  if (!m) fail(line,"的日期格式无法核对");
  const normalized=m[1]+"T"+(m[2]??m[3])+"Z";
  if (!Number.isFinite(Date.parse(normalized)) || new Date(normalized).toISOString()!==normalized.slice(0,-1)+".000Z")
    fail(line,"的日期无效");
  return normalized.replace("T"," ").replace(/ 00:00:00Z$|Z$/,"");
}
function ordinal(index:Map<string,number>,key:string) {
  if (!index.has(key)) index.set(key,index.size+1);
  return index.get(key)!;
}
const required=["BilledCost","BillingCurrency","BillingAccountId","BillingPeriodStart","BillingPeriodEnd",
  "ChargePeriodStart","ChargePeriodEnd","ChargeCategory","ChargeClass","ProviderName","InvoiceIssuerName"];
const providers=new Set(["AWS","Microsoft","Oracle","Google","Google Cloud","Alibaba Cloud","IBM","Tencent Cloud","OpenAI","Anthropic"]);
const actors=new Map([
  ["user_actor","平台用户"],["service_account_actor","服务账号"],["api_actor","密钥归属"],
  ["federated_actor","联合身份未定位"],["unknown","归属未明"]
]);

const mixed=/estimat|actualpaid|actualcost|costusd|costsource|paidamount|password|secret|apikey|accesskey|bearer|accesstoken|credential/i;

export async function readFocus(file:File,signal?:AbortSignal):Promise<FocusBill> {
  if (!/\.csv$/i.test(file.name) || !file.size || file.size>limit)
    throw new BillError("请选择未压缩的 FOCUS CSV，限 12 MiB。");
  if (typeof Intl.supportedValuesOf!=="function") throw new BillError("当前浏览器无法核对币种，请更新浏览器。");
  const currencies=new Set(Intl.supportedValuesOf("currency"));
  let text:string,bytes:ArrayBuffer;
  try {bytes=await file.arrayBuffer();text=new TextDecoder("utf-8",{fatal:true}).decode(bytes);}
  catch {throw new BillError("无法按 UTF-8 读取账单。");}
  if (text.includes("\0")) throw new BillError("账单包含无效字符。");
  const input=records(text);
  const first=input.next();
  const header=first.done===false ? first.value.cells : undefined;
  if (!header || !required.every(k=>header.includes(k))) throw new BillError("缺少 FOCUS 1.0 计费列，请选含 BilledCost 和 BillingCurrency 的原始 CSV。");
  if (new Set(header.map(k=>k.trim().toLowerCase())).size!==header.length || header.some(k=>!k.trim()))
    throw new BillError("账单列名为空或重复，无法核对。");
  if (header.some(k=>mixed.test(k.replace(/[^a-z]/gi,""))))
    throw new BillError("账单包含估算、实付或凭据字段，请另选原始 FOCUS 导出。");
  const indexes=new Map(header.map((k,i)=>[k,i]));
  const costs=indexes.has("x_ZhanSource");
  const byActor=indexes.has("x_ZhanActorType");
  if (!costs && ["x_ZhanActorType","x_ZhanPage","x_ZhanBucket","x_ZhanRow"].some(name=>indexes.has(name)))
    throw new BillError("缺少成本来源，请重新导出原件。");
  const tags:(string|null)[]=[];
  let organization="";
  const actorKinds=new Map<string,string>();
  const actorDays=new Set<string>();
  let page=0,row=0,priorDay="",priorCost=0n,byTime=true,byAmount=true;
  let costProvider:string|undefined;
  const costLines=new Set<string>();
  let costAccount:string|undefined;
  const groups=new Map<string,BillGroup>(), providersSeen=new Map<string,number>();
  const accounts=new Map<string,number>(), children=new Map<string,number>(), issuers=new Map<string,number>();
  const seen=new Set<string>();
  let count=0, identical=0;
  for (const {cells,line} of input) {
    if (count>0 && count%300===0) await new Promise(resolve=>setTimeout(resolve,0));
    if (signal?.aborted) throw new BillError("已取消读取。");
    if (++count>10000) throw new BillError("一次最多核对 10,000 条明细，请按账期分别导出。");
    if (cells.length!==header.length) fail(line,"的列数不符");
    const get=(key:string)=>cells[indexes.get(key)??-1]??"";
    const identifier=(key:string,optional=false)=>{
      const v=get(key);
      if (optional && (!v || v==="NULL")) return "";
      if (!v.trim() || v==="NULL" || v.trim()!==v || v.length>512 || /[\p{Cc}\p{Cf}]/u.test(v))
        fail(line,"的账单来源标识无法核对");
      return v;
    };
    const category=get("ChargeCategory");
    if (!Object.hasOwn(categories,category) || !["","NULL","Correction"].includes(get("ChargeClass")))
      fail(line,"的计费类别或更正标记无效");
    const currency=get("BillingCurrency");
    if (!currencies.has(currency)) fail(line,"的币种无法核对");
    const from=instant(get("BillingPeriodStart"),line), to=instant(get("BillingPeriodEnd"),line);
    const start=instant(get("ChargePeriodStart"),line), end=instant(get("ChargePeriodEnd"),line);
    if (from>=to || start>=end) fail(line,"的账期或计费区间无效");
    const billed=amount(get("BilledCost"),line);
    const provider=identifier("ProviderName");
    const billingId=identifier("BillingAccountId");
    const account=JSON.stringify([provider,billingId]);
    const sub=identifier("SubAccountId",true);
    const kind=get("x_ZhanActorType");
    if (costs) {
      const anthropic=provider==="Anthropic";
      const expected=byActor?"anthropic-analytics-costs/v1":anthropic?"anthropic-organization-costs/v1":"openai-organization-costs/v1";
      const keys=["x_ZhanPage","x_ZhanBucket","x_ZhanRow"].map(get);
      const scope=JSON.stringify([account,from,to]);
      if (byActor) {
        const identified=kind==="user_actor"||kind==="service_account_actor"||kind==="api_actor";
        const day=JSON.stringify([sub,start]);
        if(!anthropic || !actors.has(kind) || keys[1]!=="1" ||
            !["SubAccountId","x_ZhanSource","x_ZhanPage","x_ZhanBucket","x_ZhanRow"].every(col=>indexes.has(col)) ||
            [start,end,from,to].some(date=>date.length!==10) || from<"2026-01-01" ||
            Date.parse(end)-Date.parse(start)!==86400000 || Date.parse(to)-Date.parse(from)>31*86400000 ||
            (identified ? !/^actor-[0-9a-f]{24}$/.test(sub) : get("SubAccountId")!=="") ||
            sub && (actorKinds.has(sub)&&actorKinds.get(sub)!==kind || actorDays.has(day)))
          fail(line,"的用量归属、成本来源或日期无法核对");
        const p=Number(keys[0]),r=Number(keys[2]);
        if(!/^(0|[1-9]\d{0,23})(?:\.\d{1,8})?$/.test(get("BilledCost")) ||
           r>1000 || !(page>0&&p===page&&r===row+1 || p===page+1&&r===1))
          fail(line,"的成本来源缺行、页序或计费精度异常");
        if(priorDay) {
          byTime=byTime && (priorDay<start || priorDay===start && priorCost>=billed);
          byAmount=byAmount && priorCost>=billed;
          if(!byTime&&!byAmount)fail(line,"的成本来源与原页排序不符");
        }
        page=p;row=r;priorDay=start;priorCost=billed;
        if (sub) {actorKinds.set(sub,kind);actorDays.add(day);}
      }
      if (costAccount!==undefined && scope!==costAccount || !anthropic && provider!=="OpenAI" ||
          get("x_ZhanSource")!==expected || identifier("InvoiceIssuerName")!==provider ||
          !/^account-[0-9a-f]{24}$/.test(billingId) ||
          !byActor && sub && !(anthropic?/^workspace-[0-9a-f]{24}$/:/^project-[0-9a-f]{24}$/).test(sub) ||
          anthropic && currency!=="USD" || from>start || end>to || category!=="Usage" || get("ChargeClass") ||
          keys.some(v=>!/^[1-9]\d{0,5}$/.test(v)) || costLines.has(keys.join(":")))
        fail(line,"的成本来源、原行或查询区间无法核对");
      costAccount=scope;
      organization=billingId;
      tags.push(sub||null);
      costProvider=provider;
      costLines.add(keys.join(":"));
    }
    // A shared account is not an identity. Without a subaccount, attribute only the one selected row.
    const issuer=ordinal(issuers,identifier("InvoiceIssuerName"));
    const key=JSON.stringify([account,sub || line,issuer,identifier("InvoiceId",true),currency,from,to]);
    let group=groups.get(key);
    if (!group) {
      const vendor=providers.has(provider) ? provider : "来源 "+ordinal(providersSeen,provider);
      const accountName=vendor+" · 账户 "+ordinal(accounts,account);
      const index=sub?ordinal(children,JSON.stringify([account,sub])):undefined;
      const part=byActor ? actors.get(kind)+(index?" "+index:"") : index?"子账户 "+index:"无子账户";
      const source=accountName+" · "+part;
      group={source,issuer,canGroup:!!sub,period:from+" 至 "+to,currency,amount:0n,rows:[]};
      groups.set(key,group);
    }
    // No globally unique line ID in v1.0. Do not silently remove valid repeated charges.
    const copy=JSON.stringify(cells);
    if (seen.has(copy)) identical++; else seen.add(copy);
    group.amount+=billed;
    const origin=costs?["x_ZhanPage","x_ZhanBucket","x_ZhanRow"].map(k=>Number(get(k))):undefined;
    group.rows.push({line,origin,actorType:byActor?kind:undefined,amount:billed,start,end,type:categories[category as keyof typeof categories],
                     correction:get("ChargeClass")==="Correction"});
  }
  if (!count) throw new BillError("这份账单没有明细。");
  const references=costs?await refDigest(organization,tags):undefined;
  return {groups:Array.from(groups.values()),count,identical,costs,costProvider,byActor,references,sha256:await fingerprint(bytes)};
}

// The source label contains local ordinals for the provider, account and subaccount.
export function sameBillingSource(base:BillGroup,other:BillGroup) {
  return base.canGroup&&other.canGroup&&base.source===other.source&&base.issuer!==undefined&&
    base.issuer===other.issuer&&base.currency===other.currency&&base.period===other.period;
}

type Bucket={count:number;amount:bigint};
type Period=Bucket & {currency:string;period:string;unmatched:Bucket;members:Map<string,Bucket>};
const empty=():Bucket=>({count:0,amount:0n});
export function memberLabels(members:ReadonlyArray<{id:string;name:string}>) {
  const names=new Map<string,string>();
  members.forEach(({id,name},i)=>{
    if (id && name && members.filter(m=>m.id===id).length===1) {
      const same=members.some(m=>m.id!==id && m.name===name);
      names.set(id,same ? name+"（名册第 "+(i+1)+" 位）" : name);
    }
  });
  return names;
}

export function balances(bill:FocusBill, links:ReadonlyMap<number,string>, members:ReadonlySet<string>) {
  const periods=new Map<string,Period>();
  bill.groups.forEach(({currency,period,rows,amount},index)=>{
    const key=currency+period;
    let total=periods.get(key);
    if (!total) {
      total={currency,period,...empty(),unmatched:empty(),members:new Map()};
      periods.set(key,total);
    }
    const id=links.get(index);
    let target=total.unmatched;
    if (id && members.has(id)) {
      if (!total.members.has(id)) total.members.set(id,empty());
      target=total.members.get(id)!;
    }
    for (const scope of [total,target]) {scope.amount+=amount;scope.count+=rows.length;}
  });
  return Array.from(periods.values());
}
