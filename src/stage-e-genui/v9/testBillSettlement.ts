/** Format fixtures only. No accounts, merchants or actual fees. */
import {amount,BillError,fingerprint,money,readFocus,records,sameBillingSource,type FocusBill} from "./focusBill.ts";
import {entryKey,parsePortion,recoverMatch,saveMatch,settle,summaryCsv} from "./billSettlement.ts";
import {addStatements,checkStatements,readStatement,wallet} from "./statementEntries.ts";

const assert=(ok:unknown,reason:string)=>{if(!ok)throw Error(reason);};
async function denied(fn:()=>unknown) {
  try{await fn();}
  catch(e){if(e instanceof BillError)return;throw e;}
  throw Error("意外受理");
}
const wx="交易时间,交易类型,交易对方,商品,收/支,金额(元),支付方式,当前状态,交易单号,商户单号,备注";
const alipay="交易时间,交易分类,交易对方,对方账号,商品说明,收/支,金额,收/付款方式,交易状态,交易订单号,商家订单号,备注,";
const body=[
  "仅供测试",wx,
  '2026-03-01 12:00:00,消费,NEVER-PII,"某种,\n商品",支出,¥31.05,余额,支付成功,only-one,m,',
  "2026-03-02 12:00:00,退款,NEVER-PII,商品,收入,￥1.05,余额,退款成功,only-refund,m,",
  "2026-03-04 12:00:00,消费,NEVER-PII,商品,支出,￥12,余额,交易关闭,ignored,m,",
  "2026-03-05 12:00:00,消费,NEVER-PII,商品,收入,￥12,余额,交易成功,ignored,m,"
].join("\r\n");
const s=await readStatement(new File([body],"NEVER-PII.csv"));
assert(s.entries.length===2&&s.omitted===2&&s.kind==="微信支付","待定项目或无关收入混入");
assert(s.entries[0].position===3&&s.entries[1].position===5&&money("CNY",s.entries[1].value)==="CNY -1.05","行号或退款金额错误");
assert(!/NEVER-|only-one|only-refund/.test(JSON.stringify(s,(_,v)=>typeof v==="bigint"?String(v):v)),"泄漏商户或姓名");
const aliText=[alipay,
  "2024-02-29 11:11:12,其他,NEVER,NEVER,其他,支出,125.30,余额,交易成功,T1,1,,",
  "2024-03-01 11:11:12,日用百货,NEVER,NEVER,返还,不计收支,25.30,余额,退款成功,T2,1,,",
  "2024-03-01 11:11:12,其他,NEVER,NEVER,交易,收入,12.30,余额,交易成功,T3,1,,"
].join("\n");
const ali=wallet(aliText);
assert(ali.entries.length===2&&ali.kind==="支付宝"&&ali.omitted===1&&
  money("CNY",ali.entries[0].value+ali.entries[1].value)==="CNY 100","支付宝交易归类错误");
for(const wrong of [body.replace("only-refund","only-one"),body.replace("only-one",""),body.replace("31.05","1e10"),
  body.replace("03-01","02-30"),body.replace("31.05","-9.00"),body.replace("交易单号","交易编号")])await denied(()=>wallet(wrong));
const y=(n:string)=>amount(n,1);
const bill:FocusBill={count:3,groups:["18.3","11.7","-1"].map((n,i)=>({period:"2026-03",source:"A",amount:y(n),
  currency:i===2?"USD":"CNY",rows:[{line:2+i,amount:y(n),type:"用量",correction:false,start:"a",end:"b"}]})),
  sha256:"1".repeat(64),costs:false,identical:0};
const people=new Map([["ref-one","@甲"],["ref-two","=乙"]]);
const owners=new Map([[0,"ref-one"],[1,"ref-two"]]);
const first={source:s.sha256,group:0,position:3,value:parsePortion("18.30",s.entries[0])};
const rest={source:s.sha256,group:1,position:3,value:y("12.75")};
const refund={source:s.sha256,group:1,position:5,value:parsePortion("1.05",s.entries[1])};
const match={owners,allocations:[first,rest,refund]};
const verified=settle(bill,[s],match,people);
assert(verified.totals.length===2&&verified.totals.every(t=>t.open===0&&t.net===t.recorded),"拆分及冲减未按人核平");
assert(verified.byEntry.get(entryKey(s.sha256,3))===y("31.05")&&verified.byGroup.get(1)===y("11.7"),"合计错误");
for(const invalid of [[first,first],[first,{...rest,value:y("12.7501")}],[first,{...rest,value:y("12.76")}],[refund,{...first,position:5}],
  [{...rest,group:2}],[{...first,position:100}],[{...rest,value:0n}]])
  await denied(()=>settle(bill,[s],{owners:new Map([...owners,[2,"ref-one"]]),allocations:invalid},people));
await denied(()=>settle(bill,[],match,people));
await denied(()=>settle(bill,[s],match,new Map()));
await denied(()=>parsePortion("1E2",s.entries[0]));
for(const part of ["0.005","19.995","0.010"])await denied(()=>parsePortion(part,s.entries[0]));
const scope="a".repeat(64);
const saved=await saveMatch(bill,[s],match,people,scope);
assert(!/NEVER|ref-one|only-one|@甲|=乙/.test(saved)&&!saved.includes(scope)&&!saved.includes(s.references[0]),"核对单不应保存成员名、账户或原始标识");
const file=(v=saved)=>new File([v],"restore.json");
const restored=await recoverMatch(file(),bill,[s],new Map([...people,["ref-one","同一位成员新名"]]),scope);
assert(restored.owners.get(0)==="ref-one"&&restored.allocations[1].value===rest.value,"恢复错误");
await denied(()=>recoverMatch(file(),bill,[],people,scope));
await denied(()=>recoverMatch(file(),bill,[{...s,sha256:"2".repeat(64)}],people,scope));
await denied(()=>recoverMatch(file(),{...bill,sha256:"2".repeat(64)},[s],people,scope));
await denied(()=>recoverMatch(file(),bill,[s],new Map([["ref-other","@甲"]]),scope));
await denied(()=>recoverMatch(file(saved.replace("12.75","12.76")),bill,[s],people,scope));
const csv=summaryCsv(bill,[s],match,people);
assert(csv.includes("成员 =乙")&&csv.includes("未归属")&&!csv.includes("NEVER-")&&
  csv.split("金额相符").length===3,"导出未区分相符与未匹配，或未保护名称");
for(const invalid of [undefined,"",scope.slice(1),scope.toUpperCase(),"x".repeat(64)]){
  await denied(()=>saveMatch(bill,[s],match,people,invalid));
  await denied(()=>recoverMatch(file(),bill,[s],people,invalid));
}
await denied(()=>recoverMatch(file(),bill,[s],people,"b".repeat(64)));
await denied(()=>recoverMatch(file(saved.replace("map/v2","map/v1")),bill,[s],people,scope));
await denied(()=>recoverMatch(file("[]"),bill,[s],people,scope));
await denied(()=>recoverMatch(file("{"),bill,[s],people,scope));

// A changed checksum cannot authorize invented portions even if an editor recomputes it.
async function altered(change:(m:ReturnType<typeof JSON.parse>)=>void){
  const {data}=JSON.parse(saved);
  change(data);
  const checksum=await fingerprint(new TextEncoder().encode(JSON.stringify(data)).buffer);
  await denied(()=>recoverMatch(file(JSON.stringify({data,checksum})),bill,[s],people,scope));
}
await altered(data=>data.portions[0][3]="0.005");
await altered(data=>data.portions[0][1]=1);
await altered(data=>data.portions[0][3]="18.31");
await altered(data=>data.groups.push(data.groups[0]));
await altered(data=>data.portions.push(data.portions[0]));

// A payment number may exist on another platform. Positions are local to each file.
const aliFile=new File([aliText.replace("T1","only-one")],"other.csv");
const sources=await addStatements([s],[aliFile]);
const aliStatement=sources[1];
assert(sources.length===2&&aliStatement.entries[1].position===3,"跨平台流水误合并");
const both={owners,allocations:[first,{...refund,source:aliStatement.sha256,group:0,position:3,value:y("-0.30")}]};
const mixed=settle(bill,sources,both,people);
assert(mixed.byGroup.get(0)===y("18")&&mixed.byEntry.size===2,"同一行号的不同原件未分开");
const multi=await saveMatch(bill,sources,both,people,scope);
const reversed=[aliStatement,s];
const recovered=await recoverMatch(file(multi),bill,reversed,people,scope);
assert(recovered.allocations[1].source===aliStatement.sha256&&
  summaryCsv(bill,reversed,recovered,people)===summaryCsv(bill,sources,both,people),"重选顺序影响流水关联");
await denied(()=>recoverMatch(file(multi),bill,[s],people,scope));
await denied(()=>recoverMatch(file(multi),bill,[s,{...aliStatement,sha256:"c".repeat(64)}],people,scope));
const unused=await saveMatch(bill,sources,match,people,scope);
await denied(()=>recoverMatch(file(unused),bill,[s],people,scope));
const ownersOnly=await saveMatch(bill,[],{owners,allocations:[]},people,scope);
assert((await recoverMatch(file(ownersOnly),bill,[],people,scope)).owners.size===2,"只归属未分配时无法恢复");

await denied(()=>addStatements([s],[new File([body],"copy.csv")]));
const overlap=new File([body.replace("only-refund","new-ref")],"overlap.csv");
await denied(()=>addStatements([s],[aliFile,overlap]));
assert(sources.length===2&&s.entries.length===2,"添加失败不应影响原分配");
await denied(()=>settle(bill,[s,s],match,people));
await denied(()=>checkStatements([{...s,omitted:10000}]));
await denied(()=>addStatements([{...s,omitted:9997}],[aliFile]));
await denied(()=>readStatement(aliFile,[],()=>false));
await denied(()=>addStatements([],Array(9).fill(aliFile)));
await denied(()=>checkStatements([{...s,bytes:6*1024*1024},{...aliStatement,bytes:6*1024*1024+1}]));
await denied(()=>settle(bill,[s],{owners,allocations:Array(20001).fill(first)},people));

const sample=[
  "BilledCost,BillingCurrency,BillingAccountId,ProviderName,InvoiceIssuerName,BillingPeriodStart,BillingPeriodEnd,SubAccountId,ChargePeriodStart,ChargePeriodEnd,ChargeClass,ChargeCategory",
  ...[["18.30","CNY","A","01"],["5.70","CNY","A","02"],["7","CNY","B","02"],["7","USD","A","02"]]
    .map(([value,currency,issuer,day])=>[value,currency,"account","AWS",issuer,"2026-01-"+day+"T00:00:00Z",
      "2026-01-04T00:00:00Z","child","2026-01-02T00:00:00Z","2026-01-03T00:00:00Z","","Usage"].join(","))
].join("\n");
const partialBill=await readFocus(new File([sample],"bill.csv"));
const [base,later,issuer,currency]=partialBill.groups;
assert(sameBillingSource(base,{...later,period:base.period})&&!sameBillingSource(base,later)&&
  !sameBillingSource(later,issuer)&&!sameBillingSource(later,currency),"批量归属跨账期、开票方或币种");
const partial={owners:new Map([[0,"ref-one"],[1,"ref-one"]]),allocations:[first]};
const [person]=settle(partialBill,[s],partial,people).totals;
const report=[...records(summaryCsv(partialBill,[s],partial,people).slice(1))].map(r=>r.cells);
const difference=report.filter(r=>r[6]==="成员 @甲").reduce((sum,r)=>sum+y(r[9]),0n);
assert(report[0][4]==="账期 UTC"&&report[1][4]==="2026-01-01 至 2026-01-04"&&
  report[2][8]==="0"&&report[2][9]==="5.7"&&report[2].at(-1)==="未关联"&&difference===y("5.7")&&
  difference===person.recorded-person.net&&person.open===1,"按人差额或账期与界面不符");
assert(summaryCsv({...partialBill,costs:true},[s],partial,people).includes("查询区间 UTC"),"查询区间误标");

// Equal split amounts alone never imply duplication. The original signed movement
// must coincide on date, currency and amount across two different channels.
const similar=await readStatement(new File([aliText.replace("2024-02-29","2026-03-01").replace("125.30","31.05")],"ali.csv"));
const overlapSources=[s,similar];
const other={source:similar.sha256,group:1,position:2,value:y("11.70")};
const cross={owners,allocations:[first,other]};
const before=settle(bill,overlapSources,{owners,allocations:[first]},people);
assert(before.warnings.has(entryKey(other.source,other.position))&&!before.suspect.size&&
  before.totals[0].open===0,"第二渠道关联前应提示，不应将未选流水计入");
const after=settle(bill,overlapSources,cross,people);
assert(after.suspect.size===2&&after.totals.every(t=>t.open===1&&t.suspect===1&&t.net===t.recorded),
  "拆分后金额相等也需按人提醒重复风险");
const flagged=summaryCsv(bill,overlapSources,cross,people);
assert(!flagged.includes("金额相符")&&flagged.split("疑似跨渠道重复，待核").length===3,"CSV 将重复风险报成金额相符");
const savedCross=await saveMatch(bill,overlapSources,cross,people,scope);
const fromCross=await recoverMatch(file(savedCross),bill,[similar,s],people,scope);
assert(summaryCsv(bill,[similar,s],fromCross,people)===flagged,"恢复后疑似重复状态错误");
const sameGroup=settle(bill,overlapSources,{owners,allocations:[
  {...first,value:y("9.15")},{...other,group:0,value:y("9.15")}]},people);
assert(sameGroup.suspect.size===1&&sameGroup.totals[0].open===1,"同组两笔疑似重复未标待核");
for(const change of [{date:"2026-03-02"},{value:y("31.06")},{value:y("-31.05")}]) {
  const changed={...similar,entries:[{...similar.entries[0],...change},similar.entries[1]]};
  const checked=settle(bill,[s,changed],{owners,allocations:[first]},people);
  assert(!checked.warnings.size,"不同日期、原金额或方向误报疑似重复");
}
console.log("PASS 跨空间拒绝、多原件恢复、交易重叠、成功退款、精确拆分、同账期归属、按人差额与跨渠道待核");
