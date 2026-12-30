/** User-declared allocations. A balanced amount proves neither ownership nor authenticity. */
import {amount,BillError,fingerprint,money,type FocusBill} from "./focusBill.ts";
import type {Entry,Statement} from "./statementEntries.ts";

export type Allocation={group:number;position:number;value:bigint};
export type Matching={owners:Map<number,string>;allocations:Allocation[]};
export const emptyMatch=():Matching=>({owners:new Map(),allocations:[]});
function requireValue(value:unknown,message="核对单无法验证，原归属未改动。"):asserts value{
  if(!value)throw new BillError(message);
}
const abs=(n:bigint)=>n<0n?-n:n;
const key=(i:number,p:number)=>i+":"+p;
const fixed=(n:bigint)=>money("",n).trim();

export function parsePortion(value:string,entry:Entry) {
  requireValue(/^\d{1,20}(?:\.\d{1,10})?$/.test(value),"请按流水币种填写正数，收支方向取自原件。");
  const n=amount(value,entry.position);
  requireValue(n>0n&&n<=abs(entry.value),"分配金额必须大于零，且不能超出原流水。");
  return entry.value>0n?n:-n;
}

export function settle(bill:FocusBill,statement:Statement|undefined,match:Matching,people:Map<string,string>) {
  const byEntry=new Map<number,bigint>(),byGroup=new Map<number,bigint>(),positions=new Set<string>();
  const entries=new Map(statement?.entries.map(e=>[e.position,e]));
  for(const [i,id] of match.owners) {
    requireValue(Number.isSafeInteger(i)&&i>=0&&bill.groups[i]&&people.has(id),"账单组或成员无法核对，请重新选择。");
  }
  requireValue(match.allocations.length<=20000,"每份核对单最多保存 20,000 条拆分。");
  for(const {group,position,value} of match.allocations) {
    const entry=entries.get(position);
    requireValue(match.owners.has(group),"请先指定这组费用的成员。");
    requireValue(entry&&entry.currency===bill.groups[group].currency,"请使用同一币种的原始流水。");
    requireValue(value!==0n&&(value>0n)===(entry.value>0n),"流水的收支方向不一致。");
    requireValue(!positions.has(key(group,position)),"该组已经关联这笔流水。如需修改，请先移除。");
    positions.add(key(group,position));
    const used=(byEntry.get(position)??0n)+value;
    requireValue(abs(used)<=abs(entry.value),"这笔流水已分给其他费用组，剩余金额不足。");
    byEntry.set(position,used);
    byGroup.set(group,(byGroup.get(group)??0n)+value);
  }
  const totals=new Map<string,{id:string;currency:string;recorded:bigint;net:bigint;open:number;groups:number}>();
  for(const [i,id] of match.owners){
    const {currency,amount}=bill.groups[i];
    const bucket=id+":"+currency;
    const t=totals.get(bucket)??{id,currency,recorded:0n,net:0n,open:0,groups:0};
    const linked=byGroup.get(i);
    t.recorded+=amount;
    t.net+=linked??0n;
    if(linked===undefined||linked!==amount)t.open++;
    t.groups++;
    totals.set(bucket,t);
  }
  return {byEntry,byGroup,totals:[...totals.values()]};
}

async function identities(people:Map<string,string>) {
  // Stable IDs survive a display-name change. No names or raw IDs in a portable mapping.
  return new Map(await Promise.all([...people.keys()].map(async id=>[id,
    await fingerprint(new TextEncoder().encode("zhan-billing-person/v1:"+id).buffer)] as const)));
}

export async function saveMatch(bill:FocusBill,statement:Statement|undefined,match:Matching,people:Map<string,string>) {
  settle(bill,statement,match,people);
  const ids=await identities(people);
  const data={schema:"zhan-billing-map/v1",bill:bill.sha256,statement:statement?.sha256??null,
    groups:[...match.owners].map(([i,id])=>[bill.groups[i].rows[0].line,ids.get(id)]),
    portions:match.allocations.map(a=>[bill.groups[a.group].rows[0].line,a.position,fixed(a.value)])};
  const checksum=await fingerprint(new TextEncoder().encode(JSON.stringify(data)).buffer);
  return JSON.stringify({data,checksum})+"\n";
}

export async function recoverMatch(file:File,bill:FocusBill,statement:Statement|undefined,people:Map<string,string>) {
  requireValue(file.size>0&&file.size<=3*1024*1024&&/\.json$/i.test(file.name));
  const input=new TextDecoder("utf-8",{fatal:true}).decode(await file.arrayBuffer());
  const {data,checksum}=JSON.parse(input);
  // Only our canonical, explicit export. No duplicate member keys or inherited fields.
  requireValue(data?.schema==="zhan-billing-map/v1"&&input.trim()===JSON.stringify({data,checksum})&&
    Object.keys(data).join()==="schema,bill,statement,groups,portions"&&
    checksum===await fingerprint(new TextEncoder().encode(JSON.stringify(data)).buffer));
  requireValue(bill.sha256===data.bill,"云账单原件不同，请选择导出核对单时的同一份文件。");
  requireValue(data.statement===(statement?.sha256??null),"入账流水原件不同，请按核对单选回原文件。");
  requireValue(Array.isArray(data.groups)&&data.groups.length<=bill.groups.length&&
    Array.isArray(data.portions)&&data.portions.length<=20000);
  const identitiesByHash=new Map([...(await identities(people))].map(([id,hash])=>[hash,id]));
  const groupByLine=new Map(bill.groups.map((g,i)=>[g.rows[0].line,i]));
  const match=emptyMatch();
  for(const row of data.groups) {
    requireValue(Array.isArray(row)&&row.length===2);
    const group=groupByLine.get(row[0]),id=identitiesByHash.get(row[1]);
    requireValue(group!==undefined&&!match.owners.has(group)&&id,"成员或分组已变化，未恢复旧归属。");
    match.owners.set(group,id);
  }
  for(const row of data.portions) {
    requireValue(Array.isArray(row)&&row.length===3&&Number.isSafeInteger(row[1])&&
        typeof row[2]==="string"&&/^-?\d{1,20}(?:\.\d{1,10})?$/.test(row[2]));
    const group=groupByLine.get(row[0]);
    requireValue(group!==undefined);
    match.allocations.push({group,position:row[1],value:amount(row[2],row[0])});
  }
  settle(bill,statement,match,people);
  return match;
}

export function summaryCsv(bill:FocusBill,statement:Statement|undefined,match:Matching,people:Map<string,string>) {
  const {byGroup}=settle(bill,statement,match,people);
  const allocationRows=new Map<number,string[]>();
  for(const a of match.allocations) {
    const rows=allocationRows.get(a.group)??[];
    rows.push(a.position+" ("+fixed(a.value)+")");
    allocationRows.set(a.group,rows);
  }
  function csv(value:string) {
    const cleaned=value.replace(/[\u0000-\u001F\u007F]/g," ");
    return '"'+cleaned.replace(/"/g,'""')+'"';
  }
  // Prefix every user-provided label so spreadsheet applications treat it as text.
  const header=["云账单摘要","入账原件摘要","费用组","原件行号","计费区间 UTC","币种","成员（手工归属）",
    bill.costs?"组织记录成本":"开票计费金额","手工关联流水净支出","差额（计费减流水）","流水位置及分配额","核对结果"];
  return "\uFEFF"+[header,...bill.groups.map((g,i)=>{
    const net=byGroup.get(i),who=people.get(match.owners.get(i)??"");
    return [bill.sha256,statement?.sha256??"",String(i+1),g.rows.map(r=>r.line).join(" "),g.period,g.currency,
      who?"成员 "+who:"未归属",fixed(g.amount),net===undefined?"":fixed(net),net===undefined?"":fixed(g.amount-net),
      allocationRows.get(i)?.join(" ")??"",net===undefined?"未关联":net===g.amount?"金额相符":"有差额"];
  })].map(row=>row.map(csv).join(",")).join("\r\n")+"\r\n";
}
