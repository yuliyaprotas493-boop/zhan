// Payment export field conventions checked against deb-sig/double-entry-generator
// (Apache-2.0), and ISO 20022 BankToCustomerStatement (camt.053). Original reader.
// Never expose a merchant, original transaction reference, account or free text in the view.
import {amount,BillError,fingerprint,records} from "./focusBill.ts";

export type Entry={position:number;date:string;currency:string;value:bigint};
export type Statement={
  kind:"微信支付"|"支付宝"|"银行";entries:Entry[];omitted:number;
  sha256:string;bytes:number;references:string[];
};
type Parsed=Pick<Statement,"kind"|"entries"|"omitted">;
const max=10000;
export const fileLimit=8;
const totalBytes=12*1024*1024;
const totalHint="流水总计限 12 MiB、10,000 笔（含排除项），本次未添加。";
const duplicateHint="已选择相同的入账原件，本次未添加。";
export const cent=amount("0.01",1);
function requireValue(value:unknown,message="无法核对入账原件，请检查格式。"):asserts value {
  if(!value) throw new BillError(message);
}
// Reject the entire new selection on overlap. Never silently drop a conflicting
// amount or count it twice. A transaction number is local to its payment channel.
export function checkStatements(statements:Statement[]) {
  requireValue(statements.length<=fileLimit,"每次最多核对 8 份入账原件。");
  const files=new Set<string>(),refs=new Set<string>();
  let count=0,bytes=0;
  for (const s of statements) {
    requireValue(!files.has(s.sha256),duplicateHint);
    files.add(s.sha256);
    count+=s.entries.length+s.omitted;
    bytes+=s.bytes;
    requireValue(count<=max&&bytes<=totalBytes,totalHint);
    requireValue(s.references.length===s.entries.length);
    for(const ref of s.references) {
      const key=s.kind+":"+ref;
      requireValue(!refs.has(key),s.kind+"原件中有重复交易号，请选择不重叠的流水，本次未添加。");
      refs.add(key);
    }
  }
}

function normalizedDate(value:string) {
  requireValue(/^\d{4}-\d\d-\d\d$/.test(value)&&Number.isFinite(Date.parse(value))&&
    new Date(value).toISOString().slice(0,10)===value,"原件中的入账日期无效。");
  return value;
}
function charge(raw:string,pos:number) {
  requireValue(/^\d{1,20}(?:\.\d{1,10})?$/.test(raw),"入账金额缺失、带符号或格式不受支持。");
  const value=amount(raw,pos);
  requireValue(value>0n,"请先核实零金额流水。");
  return value;
}
function reference(seen:Set<string>,ref:string|undefined) {
  requireValue(ref && ref.length<=128 && !/[\x00-\x1f\u007f]/.test(ref) && !/^NOTPROVIDED$/i.test(ref),
    "一条已入账流水缺少可核对的交易号。");
  requireValue(!seen.has(ref),"已入账流水中有相同交易号，请核对原件，未重复计入。");
  seen.add(ref);
}
const templates=[
  ["交易时间","交易类型","交易对方","商品","收/支","金额(元)","支付方式","当前状态","交易单号","商户单号","备注"],
  ["交易时间","交易分类","交易对方","对方账号","商品说明","收/支","金额","收/付款方式","交易状态","交易订单号","商家订单号","备注"]
];

export function wallet(text:string,seen=new Set<string>()):Parsed {
  const entries:Entry[]=[];
  let fmt=-1,omitted=0;
  for (const {cells,line} of records(text)) {
    const values=cells.map(s=>s.trim());
    if (values.at(-1)==="" && (fmt===-1||values.length===templates[fmt].length+1)) values.pop();
    if(fmt<0) {
      requireValue(line<=60,"未找到微信支付或支付宝交易明细表头。");
      fmt=templates.findIndex(t=>t.length===values.length&&t.every((k,i)=>k===values[i]));
      continue;
    }
    if(values.length===1 && /^[-—]+$/.test(values[0])) continue;
    requireValue(values.length===templates[fmt].length,"交易明细行列数与表头不符。");
    requireValue(omitted+entries.length<max,"请分批导出，每份不超过 10,000 笔。");
    const status=values[7+fmt], direction=values[4+fmt];
    const booked=status===(fmt?"交易成功":"支付成功")&&direction==="支出";
    // Alipay keeps the original purchase category on some successful refunds.
    const refunded=status==="退款成功" && ["收入","不计收支","/"].includes(direction);
    if(!booked&&!refunded){omitted++;continue;}
    const [date,clock,extra]=values[0].split(/[ T]/);
    requireValue(clock&&/^(?:[01]\d|2[0-3]):[0-5]\d:[0-5]\d$/.test(clock)&&extra===undefined,
                 "明细中有不完整的交易时间。");
    const raw=values[5+fmt].replace(/^[¥￥]\s*/,"");
    requireValue(/^\d+(?:\.\d{1,2})?$/.test(raw),"人民币流水请使用原件中的正数，最多两位小数。");
    reference(seen,values[8+fmt]);
    entries.push({position:line,date:normalizedDate(date),currency:"CNY",value:(refunded?-1n:1n)*charge(raw,line)});
  }
  requireValue(fmt>=0,"仅支持微信支付、支付宝交易明细 CSV 或银行 camt.053 XML。");
  requireValue(entries.length,"没有找到成功支出或可明确核对的退款。");
  return {kind:fmt?"支付宝":"微信支付",entries,omitted};
}

// One statement, booked entries only. A bank credit is an incoming movement,
// never automatically interpreted as a refund from a particular provider.
export function bank(text:string,seen=new Set<string>()):Parsed {
  requireValue(!/<!DOCTYPE|<!ENTITY|<\?(?!xml\s)|<\s*(?:\w+:)?(?:script|image|link|style)\b/i.test(text),
    "银行文件含外部声明或处理指令，请选择原始对账单。");
  // Bound DOM allocation even on compact files with an excessive number of tags.
  let tags=0;
  for(let i=text.indexOf("<");i>=0;i=text.indexOf("<",i+1))
    requireValue(++tags<=300000,"这份银行对账单结构过大，请按账期分批核对。");
  const doc=new DOMParser().parseFromString(text,"application/xml");
  const root=doc.documentElement,ns=root.namespaceURI;
  requireValue(root.localName==="Document"&&ns&&/^urn:iso:std:iso:20022:tech:xsd:camt\.053\.001\.\d{2}$/.test(ns)
    && !doc.getElementsByTagName("parsererror").length,"请选择 ISO 20022 camt.053 银行对账单。");
  function children(n:Element,key:string) {
    return Array.from(n.children).filter(x=>x.localName===key&&x.namespaceURI===ns);
  }
  function one(n:Element,key:string) {
    const all=children(n,key);
    requireValue(all.length===1,"请每次核对一份银行对账单，并保留原始入账字段。");
    return all[0];
  }
  function field(n:Element,key:string) {
    const all=children(n,key);
    requireValue(all.length<=1&&(!all.length||!all[0].childElementCount));
    return all[0]?.textContent?.trim();
  }
  const statement=one(one(root,"BkToCstmrStmt"),"Stmt");
  const entries:Entry[]=[];
  const currencies=new Set(Intl.supportedValuesOf("currency"));
  let position=0,omitted=0;
  for(const row of children(statement,"Ntry")) {
    requireValue(++position<=max,"请按账期分批核对，每份不超过 10,000 笔。");
    const states=children(row,"Sts");
    const status=states.length===1?states[0]:undefined;
    const code=status?.childElementCount===1?field(status,"Cd"):
      status?.childElementCount===0?status.textContent?.trim():undefined;
    if(code!=="BOOK"||!["false","0",undefined].includes(field(row,"RvslInd"))){omitted++;continue;}
    const when=one(row,"BookgDt"),date=field(when,"Dt")??field(when,"DtTm")?.split("T")[0];
    const sign=field(row,"CdtDbtInd"),money=one(row,"Amt"),currency=money.getAttribute("Ccy");
    requireValue(date&&currency&&currencies.has(currency)&&!money.childElementCount&&
      (sign==="DBIT"||sign==="CRDT"),"银行入账的日期、币种或收支方向无法核对。");
    reference(seen,field(row,"AcctSvcrRef")??field(row,"NtryRef"));
    const value=charge(money.textContent?.trim()??"",position);
    requireValue(currency!=="CNY"||value%cent===0n,"人民币银行流水请使用整分金额。");
    entries.push({position,date:normalizedDate(date),currency,value:sign==="DBIT"?value:-value});
  }
  requireValue(entries.length,"这份对账单中没有已记账且未标为冲正的流水。");
  return {kind:"银行",entries,omitted};
}

export async function readStatement(file:File,current:Statement[]=[],valid=()=>true):Promise<Statement> {
  const xml=/\.xml$/i.test(file.name);
  requireValue(file.size>0&&file.size<=6*1024*1024&&(xml||/\.csv$/i.test(file.name)),
    "请选择不超过 6 MiB 的流水 CSV 或银行对账单 XML。");
  const bytes=await file.arrayBuffer(),sha256=await fingerprint(bytes);
  requireValue(valid(),"已取消读取。");
  requireValue(!current.some(s=>s.sha256===sha256),duplicateHint);
  let text:string;
  try { text=new TextDecoder("utf-8",{fatal:true}).decode(bytes); }
  catch {
    if(xml) throw new BillError("请选择 UTF-8 编码的银行对账单。");
    try {text=new TextDecoder("gb18030",{fatal:true}).decode(bytes);}
    catch {throw new BillError("交易文件编码无法读取。");}
  }
  requireValue(!text.includes("\0"));
  const seen=new Set<string>();
  const parsed=xml?bank(text,seen):wallet(text,seen);
  const used=current.reduce((sum,s)=>sum+s.entries.length+s.omitted,0);
  requireValue(used+parsed.entries.length+parsed.omitted<=max,totalHint);
  // Keep only digests while the page is open. Bound concurrent browser work.
  const references=[...seen],encoder=new TextEncoder();
  seen.clear();
  for(let i=0;i<references.length;i+=128){
    requireValue(valid(),"已取消读取。");
    const batch=references.slice(i,i+128);
    await Promise.all(batch.map(async(ref,j)=>{
      references[i+j]=await fingerprint(encoder.encode(ref).buffer);
    }));
  }
  return {...parsed,sha256,bytes:file.size,references};
}

export async function addStatements(current:Statement[],files:File[],valid=()=>true) {
  requireValue(current.length+files.length<=fileLimit,"每次最多核对 8 份入账原件。");
  const bytes=current.reduce((total,s)=>total+s.bytes,0)+files.reduce((total,f)=>total+f.size,0);
  requireValue(bytes<=totalBytes,totalHint);
  const next=current.slice();
  for(const file of files) {
    if(!valid())return current;
    next.push(await readStatement(file,next,valid));
    checkStatements(next);
  }
  return next;
}
