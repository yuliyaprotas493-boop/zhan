/** Synthetic FOCUS 1.0 billing fields. No vendor, account or payment. */
import {activityHint,balances,BillError,checkCostReceipt,locateCharge,memberLabels,money,readFocus} from "./focusBill.ts";

function check(ok:unknown, why:string) {
  if (!ok) throw new Error(why);
}
const source="NEVER-SHOW";
const base={
  BilledCost:"1.20000000001", BillingCurrency:"USD", BillingAccountId:source+"-A", ProviderName:source+"-vendor",
  BillingPeriodStart:"2024-09-01T00:00:00Z", BillingPeriodEnd:"2024-10-01T00:00:00Z",
  ChargePeriodStart:"2024-09-11 00:00:00", ChargePeriodEnd:"2024-09-12 00:00:00",
  ChargeCategory:"Usage", ChargeClass:"NULL", InvoiceIssuerName:source+"-issuer", SubAccountId:source+"-sub",
  EffectiveCost:"712.99", ListCost:"92", ContractedCost:"1", ChargeDescription:'a,"b"\r\n'+source,
  Tags:JSON.stringify({hidden:source}),
};
type Patch=Partial<typeof base>&Record<string,string>;
function sample(rows:Patch[], header=Object.keys(base)) {
  const quote=(s:string)=>'"'+s.replaceAll('"','""')+'"';
  const text=rows.map(p=>header.map(k=>quote(({...base,...p} as Record<string,string>)[k]??"")).join(","));
  return "\uFEFF"+[header.map(quote).join(","),...text].join("\r\n")+"\r\n";
}
const file=(data:BlobPart,name="charges.csv")=>new File([data],name);
async function rejects(data:File, text="",signal?:AbortSignal) {
  try {await readFocus(data,signal);} catch (e) {
    check(e instanceof BillError && e.message.includes(text) && !e.message.includes(source),"错误信息未脱敏或未标行号");
    return;
  }
  throw Error("异常文件被当成账单");
}

const officialColumns=[...Object.keys(base),"x_ZhanSource","x_ZhanPage","x_ZhanBucket","x_ZhanRow"];
const tool={ProviderName:"Anthropic",InvoiceIssuerName:"Anthropic",BillingAccountId:"account-"+"a".repeat(24),
  SubAccountId:"workspace-"+"1".repeat(24),ChargeClass:"",BilledCost:"1.2378912",
  x_ZhanSource:"anthropic-organization-costs/v1",x_ZhanPage:"1",x_ZhanBucket:"1",x_ZhanRow:"1"};
const one=await readFocus(file(sample([tool],officialColumns)));
check(one.costProvider==="Anthropic"&&one.costs&&money("USD",one.groups[0].amount)==="USD 1.2378912","成本来源或换算异常");
// A matching dollar total must not hide a different (or missing) original cost_report amount.
async function checkCents(usd:string, cents:unknown, valid:boolean) {
  const source={...tool,BilledCost:usd,ChargeDescription:"one row",BillingPeriodStart:base.ChargePeriodStart,
    BillingPeriodEnd:base.ChargePeriodEnd};
  const value=await readFocus(file(sample([source],officialColumns)));
  const receipt={source:tool.x_ZhanSource,csvSha256:value.sha256,organizationTag:tool.BillingAccountId,
    queryStart:"2024-09-11T00:00:00Z",queryEndExclusive:"2024-09-12T00:00:00Z",totals:{USD:usd},
    pages:[{page:1,buckets:1,sha256:"a".repeat(64)}],lines:[{page:1,bucket:1,result:1,csvLine:2,
      workspaceTag:tool.SubAccountId,currency:"USD",amount:usd,amountCents:cents}]};
  const paired=file(JSON.stringify(receipt,null,2)+"\n","cost.json");
  try {
    check(await checkCostReceipt(paired,value)===1,"核对页数不符");
  } catch (error) {
    if(!valid&&error instanceof BillError)return;
    throw error;
  }
  check(valid,"原始美分字段异常，仍显示一致");
}
await checkCents("1.2378912","123.78912",true);
await checkCents("-1.2378912","-123.78912",true);
await checkCents("9".repeat(24)+"."+"9".repeat(30),"9".repeat(26)+"."+"9".repeat(28)+"0".repeat(12),true);
await checkCents("0","-0.00",true);
for(const bad of [undefined,null,123.78912,"999.000000","123.78912e0","+123.78912","123.78912"+"0".repeat(36),
  "123.78912"+"0".repeat(23)+"1","0".repeat(24)+"123.78912"])
  await checkCents("1.2378912",bad,false);
const byActor=[...officialColumns,"x_ZhanActorType"];
const actor={...tool,SubAccountId:"actor-"+"b".repeat(24),x_ZhanSource:"anthropic-analytics-costs/v1",
  x_ZhanActorType:"user_actor",BillingPeriodStart:"2026-01-01T00:00:00Z",BillingPeriodEnd:"2026-01-04T00:00:00Z",
  ChargePeriodStart:"2026-01-01T00:00:00Z",ChargePeriodEnd:"2026-01-02T00:00:00Z"};
const nextDay={...actor,x_ZhanRow:"2",ChargePeriodStart:"2026-01-03T00:00:00Z",ChargePeriodEnd:"2026-01-04T00:00:00Z"};
const unassigned={...actor,x_ZhanRow:"3",SubAccountId:"",x_ZhanActorType:"unknown"};
const actors=await readFocus(file(sample([actor,{...nextDay,BilledCost:"1.2378912"},unassigned,{...unassigned,x_ZhanRow:"4"},
  {...actor,x_ZhanRow:"5",SubAccountId:"actor-"+"c".repeat(24),x_ZhanActorType:"service_account_actor"},
  {...actor,x_ZhanRow:"6",SubAccountId:"actor-"+"d".repeat(24),x_ZhanActorType:"api_actor"},
  {...unassigned,x_ZhanRow:"7",x_ZhanActorType:"federated_actor"}],byActor)));
check(actors.byActor&&actors.groups.length===6&&actors.groups[0].rows.length===2&&
  actors.groups.map(g=>g.source.split(" · ").at(-1)).join()==="平台用户 1,归属未明,归属未明,服务账号 2,密钥归属 3,联合身份未定位"&&
  actors.groups.filter(g=>!g.canGroup).length===3,"平台用户、服务账号或未归属行误合并");
await rejects(file(sample([actor],officialColumns)),"来源");
const sampleActors=(items:Patch[])=>file(sample(items,byActor));
const pageTwo={...nextDay,x_ZhanPage:"2",x_ZhanRow:"1",BilledCost:"9.001"};
check((await readFocus(sampleActors([actor,pageTwo]))).count===2,"按时间跨页异常");
for (const rows of [[nextDay],[pageTwo],[pageTwo,actor],[actor,{...pageTwo,x_ZhanPage:"3"}],
  [actor,{...nextDay,x_ZhanRow:"3"}],[actor,{...nextDay,x_ZhanPage:"2"}],
  [actor,{...unassigned,x_ZhanRow:"2",BilledCost:"20"}],[{...actor,BilledCost:"-1"}],
  [{...actor,BilledCost:"1.000000001"}],[{...actor,BilledCost:"2e-4"}]])
  await rejects(sampleActors(rows),"来源");
for(const bad of [{...tool},{x_ZhanActorType:"__proto__"},{x_ZhanActorType:"unknown"},{x_ZhanActorType:"api_actor"},
  {SubAccountId:""},{SubAccountId:"user_PRIVATE"},{ChargePeriodStart:actor.ChargePeriodStart,ChargePeriodEnd:actor.ChargePeriodEnd},
  {ChargePeriodEnd:"2026-01-03T18:00:00Z"},{x_ZhanBucket:"2"},{BillingPeriodEnd:"2026-03-02T00:00:00Z"}])
  await rejects(file(sample([actor,{...nextDay,...bad}],byActor)),"来源");
const oldTool={...tool,ProviderName:"OpenAI",InvoiceIssuerName:"OpenAI",SubAccountId:"project-"+"1".repeat(24),
  x_ZhanSource:"openai-organization-costs/v1"};
check((await readFocus(file(sample([oldTool],officialColumns)))).costProvider==="OpenAI","旧版工具成本无法核对");
for (const bad of [oldTool,{SubAccountId:oldTool.SubAccountId},{BillingCurrency:"CNY"},{InvoiceIssuerName:"OpenAI"},
  {x_ZhanRow:"1"},{x_ZhanPage:"0"},{BillingAccountId:"account-"+"b".repeat(24)},{BillingPeriodEnd:"2025-01-01T00:00:00Z"},
  {ChargePeriodEnd:"2027-01-01T00:00:00Z"},{x_ZhanSource:"openai-organization-costs/v1"}])
  await rejects(file(sample([tool,{...tool,x_ZhanRow:"2",...bad}],officialColumns)),"来源");
const next={BillingPeriodStart:base.BillingPeriodEnd,BillingPeriodEnd:"2024-11-01T00:00:00Z"};
const bill=await readFocus(file(sample([{}, {BilledCost:"-2E-1",ChargeClass:"Correction",ChargeCategory:"Adjustment"},
  {BilledCost:"0",ChargeCategory:"Credit"},{BilledCost:"9007199254740993.18",BillingCurrency:"CNY"},
  {...next,BilledCost:"8E-7"},{SubAccountId:"NULL",BilledCost:"0.04"},{SubAccountId:"",BilledCost:"0.06"}])));
check(bill.count===7 && bill.groups.length===5 && !bill.identical,"缺子账户、跨币种或跨账期误合并");
check(!JSON.stringify(bill,(_,v)=>typeof v==="bigint"?String(v):v).includes(source),"私有账单字段残留");
check(bill.groups[0].rows.map(r=>r.line).join()==="2,4,6" && bill.groups[0].rows[1].correction,"行号或前期更正错误");
const correction=locateCharge(bill,"4");
check(correction?.index===0 && correction.row.correction && locateCharge(bill,"10")?.index===2,"跨行原件定位组错误");
for(const line of ["1","3","0","5","1e1","1.0","-1","","99999999"])
  check(!locateCharge(bill,line),"表头、跨行续文或非行号误选");
const many=await readFocus(file(sample(Array.from({length:123},()=>({SubAccountId:""})))));
check(locateCharge(many,"246")?.index===122,"跨页定位错误");
const summary={queued:2,running:1,answered:3,cancelled:4,unknown:1,measured:2,prompt:23,completion:9,elapsedMs:77};
const active={actor:"member1",date:"2024-09-10",topic:true,summary};
const hint=activityHint(active);
for (const term of ["2024-09-10","所选话题","排队预留 2","回复中 1","已答 3","已取消 4","结果待核 1",
  "已核 2 次回复","输入 23、输出 9 词元","1 次回复用量待核"]) check(hint.includes(term),"本机活动口径偏差 "+term);
check(!hint.includes("USD") && !hint.includes("CNY") && !hint.includes("member1"),"用量和账单须分开");
const incomplete=activityHint({...active,date:"",topic:false,summary:{...summary,completion:null}});
check(incomplete.includes("近七天 · 全部话题") && incomplete.includes("3 次回复用量待核") &&
  !incomplete.includes("词元"),"缺件不能当作实测");
const none={queued:0,running:0,answered:0,cancelled:0,unknown:0,measured:0,prompt:null,completion:null,elapsedMs:null};
check(activityHint({...active,summary:none}).includes("没有分配"),"空记录不能当作零用量");
check(activityHint({...active,summary:{...none,measured:1}}).includes("待核"),"异常汇总不可当作实测");
const names=memberLabels([{id:"member1",name:"同名"},{id:"member2",name:"同名"},
  {id:"dup",name:"重复一"},{id:"dup",name:"重复二"}]);
check(names.size===2 && names.get("member1")!==names.get("member2") && !names.has("dup"),"同名或重号成员未区分");
const members=new Set(names.keys());
const totals=balances(bill,new Map([[0,"member1"],[1,"member1"],[2,"member2"],[3,"absent"]]),members);
check(totals.length===3 && totals[0].count===5 && totals[0].unmatched.count===2,"归属分组错误");
check(money("USD",totals[0].members.get("member1")!.amount)==="USD 1.00000000001","丢失小数精度");
check(money("USD",totals[0].unmatched.amount)==="USD 0.1","未匹配金额丢失");
check(money("CNY",totals[1].amount)==="CNY 9007199254740993.18","大额计价被舍入");
check(money("USD",totals[2].amount)==="USD 0.0000008","科学计数法错误");
for(const t of totals) {
  check(t.unmatched.amount+[...t.members.values()].reduce((sum,g)=>sum+g.amount,0n)===t.amount,"分币种余额不等");
}
check(balances(bill,new Map([[0,"gone"]]),members).every(t=>t.unmatched.count===t.count),"不存在成员不得认领");
const distinct=await readFocus(file(sample([{}, {ProviderName:"Oracle"},{BillingAccountId:"B"},
  {InvoiceIssuerName:"C"},{SubAccountId:"D"},{InvoiceId:"E"},{InvoiceId:"F"}],[...Object.keys(base),"InvoiceId"])));
check(distinct.groups.length===7,"不可跨账户、来源或发票合组");
const repeat=await readFocus(file(sample([{},{}])));
check(repeat.identical===1 && repeat.count===2 && repeat.groups[0].rows.length===2,"相同行未提醒或擅自删除");
const rows=[{BilledCost:"-7.425E2"}];
const single=await readFocus(file(sample(rows,Object.keys(base).filter(k=>k!=="SubAccountId"))));
check(money("USD",single.groups[0].amount)==="USD -742.5","负数或未设子账户");
for (const change of [{BilledCost:"$1"},{BilledCost:"NULL"},{BilledCost:""},{BilledCost:"0.1E-30"},
  {BilledCost:"9E99"},{BilledCost:" +1"},{BillingCurrency:"QQQ"},{BillingAccountId:"NULL"},
  {BillingPeriodEnd:base.BillingPeriodStart},{ChargePeriodEnd:"2024-02-31T00:00:00Z"},
  {ChargeCategory:"Estimate"},{ChargeClass:"Unverified"},{ProviderName:""}]) {
  await rejects(file(sample([{},change])),"原件第 4 行");
}
for(const field of ["BilledCost","billedcost","EstimatedCostUsd","x_IsEstimate","ActualPaidUsd","x_api_key","CostSource"])
  await rejects(file(sample([{}],[...Object.keys(base),field])));
await rejects(file(sample([{}],Object.keys(base).filter(k=>k!=="BilledCost"))));
await rejects(file(sample([])));
await rejects(file(sample([{}])+'"unfinished'));
await rejects(file(sample([{}])+'bad,"xx"y\r\n'));
await rejects(file(sample([{}])+'bad,row\r\n'));
await rejects(file(new Uint8Array([0xff])));
await rejects(file(sample([{}]),"wrong.xlsx"));
await rejects(file(new Uint8Array(12*1024*1024+1)));
const aborted=new AbortController();
aborted.abort();
await rejects(file(sample([{}])),"已取消",aborted.signal);
console.log("PASS FOCUS 1.0 billing fields, exact amounts, currencies, periods, explicit assignments and redaction");
