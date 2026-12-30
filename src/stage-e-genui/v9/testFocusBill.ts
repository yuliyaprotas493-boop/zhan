/** Synthetic FOCUS 1.0 billing fields. No vendor, account or payment. */
import {balances,BillError,money,readFocus} from "./focusBill.ts";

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

const next={BillingPeriodStart:base.BillingPeriodEnd,BillingPeriodEnd:"2024-11-01T00:00:00Z"};
const bill=await readFocus(file(sample([{}, {BilledCost:"-2E-1",ChargeClass:"Correction",ChargeCategory:"Adjustment"},
  {BilledCost:"0",ChargeCategory:"Credit"},{BilledCost:"9007199254740993.18",BillingCurrency:"CNY"},
  {...next,BilledCost:"8E-7"},{SubAccountId:"NULL",BilledCost:"0.04"},{SubAccountId:"",BilledCost:"0.06"}])));
check(bill.count===7 && bill.groups.length===5 && !bill.identical,"缺子账户、跨币种或跨账期误合并");
check(!JSON.stringify(bill,(_,v)=>typeof v==="bigint"?String(v):v).includes(source),"私有账单字段残留");
check(bill.groups[0].rows.map(r=>r.line).join()==="2,4,6" && bill.groups[0].rows[1].correction,"行号或前期更正错误");
const members=new Set(["member1","member2"]);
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
