/** Format fixtures only. No accounts, merchants or actual fees. */
import {amount,BillError,money,type FocusBill} from "./focusBill.ts";
import {parsePortion,recoverMatch,saveMatch,settle,summaryCsv} from "./billSettlement.ts";
import {readStatement,wallet} from "./statementEntries.ts";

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
assert(!JSON.stringify(s,(_,v)=>typeof v==="bigint"?String(v):v).includes("NEVER-"),"泄漏商户或姓名");
const ali=wallet([alipay,
  "2024-02-29 11:11:12,其他,NEVER,NEVER,其他,支出,125.30,余额,交易成功,T1,1,,",
  "2024-03-01 11:11:12,退款,NEVER,NEVER,退款,不计收支,25.30,余额,退款成功,T2,1,,",
  "2024-03-01 11:11:12,其他,NEVER,NEVER,交易,收入,12.30,余额,交易成功,T3,1,,"
].join("\n"));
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
const first={group:0,position:3,value:parsePortion("18.30",s.entries[0])};
const rest={group:1,position:3,value:y("12.75")};
const refund={group:1,position:5,value:parsePortion("1.05",s.entries[1])};
const match={owners,allocations:[first,rest,refund]};
const verified=settle(bill,s,match,people);
assert(verified.totals.length===2&&verified.totals.every(t=>t.open===0&&t.net===t.recorded),"拆分及冲减未按人核平");
assert(verified.byEntry.get(3)===y("31.05")&&verified.byGroup.get(1)===y("11.7"),"合计错误");
for(const invalid of [[first,first],[first,{...rest,value:y("12.7501")}],[refund,{...first,position:5}],
  [{...rest,group:2}],[{...first,position:100}],[{...rest,value:0n}]])
  await denied(()=>settle(bill,s,{owners:new Map([...owners,[2,"ref-one"]]),allocations:invalid},people));
await denied(()=>settle(bill,undefined,match,people));
await denied(()=>settle(bill,s,match,new Map()));
await denied(()=>parsePortion("1E2",s.entries[0]));
const saved=await saveMatch(bill,s,match,people);
assert(!/NEVER|ref-one|only-one|@甲|=乙/.test(saved),"核对单不应保存成员名、账户或原始标识");
const file=(v=saved)=>new File([v],"restore.json");
const restored=await recoverMatch(file(),bill,s,new Map([...people,["ref-one","同一位成员新名"]]));
assert(restored.owners.get(0)==="ref-one"&&restored.allocations[1].value===rest.value,"恢复错误");
await denied(()=>recoverMatch(file(),bill,undefined,people));
await denied(()=>recoverMatch(file(),bill,{...s,sha256:"2".repeat(64)},people));
await denied(()=>recoverMatch(file(),{...bill,sha256:"2".repeat(64)},s,people));
await denied(()=>recoverMatch(file(),bill,s,new Map([["ref-other","@甲"]])));
await denied(()=>recoverMatch(file(saved.replace("12.75","12.76")),bill,s,people));
const csv=summaryCsv(bill,s,match,people);
assert(csv.includes("成员 =乙")&&csv.includes("未归属")&&!csv.includes("NEVER-")&&
  csv.split("金额相符").length===3,"导出未区分相符与未匹配，或未保护名称");
console.log("PASS 支付流水、冲减、拆分、重复、错币种、指纹、恢复和按人核对");
