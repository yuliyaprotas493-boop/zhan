/** User-declared allocations. A balanced amount proves neither ownership nor authenticity. */
import {amount,BillError,fingerprint,money,type FocusBill} from "./focusBill.ts";
import {cent,checkStatements,type Entry,type Statement} from "./statementEntries.ts";

export type Allocation={group:number;source:string;position:number;value:bigint};
export type Matching={owners:Map<number,string>;allocations:Allocation[]};
export const emptyMatch=():Matching=>({owners:new Map(),allocations:[]});
function requireValue(value:unknown,message="核对单无法验证，原归属未改动。"):asserts value{
  if(!value)throw new BillError(message);
}
const abs=(n:bigint)=>n<0n?-n:n;
export const entryKey=(source:string,position:number)=>source+":"+position;
const fixed=(n:bigint)=>money("",n).trim();
const sourceIds=(statements:Statement[])=>statements.map(s=>s.sha256).sort();
const maxAllocations=20000;
const precisionHint="人民币分配金额请精确到分，最多两位小数。";

export function parsePortion(value:string,entry:Entry) {
  requireValue(/^\d{1,20}(?:\.\d{1,10})?$/.test(value),"请按流水币种填写正数，收支方向取自原件。");
  requireValue(entry.currency!=="CNY"||!/\.\d{3}/.test(value),precisionHint);
  const n=amount(value,entry.position);
  requireValue(n>0n&&n<=abs(entry.value),"分配金额必须大于零，且不能超出原流水。");
  return entry.value>0n?n:-n;
}

// Compare original signed movements, not hand-entered portions. A bank entry and
// wallet export may describe the same payment. Only linked entries affect totals.
function possibleRepeats(statements:Statement[],byEntry:Map<string,bigint>) {
  const warnings=new Set<string>();
  if(new Set(statements.map(s=>s.kind)).size<2)return warnings;
  const signature=(e:Entry)=>e.date+":"+e.currency+":"+e.value;
  const channels=new Map<string,Set<string>>();
  for(const s of statements)for(const e of s.entries) {
    if(!byEntry.has(entryKey(s.sha256,e.position)))continue;
    const key=signature(e),kinds=channels.get(key)??new Set<string>();
    kinds.add(s.kind);
    channels.set(key,kinds);
  }
  for(const s of statements)for(const e of s.entries) {
    const kinds=channels.get(signature(e));
    if(kinds&&(kinds.size>1||!kinds.has(s.kind)))warnings.add(entryKey(s.sha256,e.position));
  }
  return warnings;
}

export function settle(bill:FocusBill,statements:Statement[],match:Matching,people:Map<string,string>) {
  checkStatements(statements);
  const byEntry=new Map<string,bigint>(),byGroup=new Map<number,bigint>(),positions=new Set<string>();
  const entries=new Map<string,Entry>();
  for(const s of statements)for(const entry of s.entries)entries.set(entryKey(s.sha256,entry.position),entry);
  for(const [i,id] of match.owners) {
    requireValue(Number.isSafeInteger(i)&&i>=0&&bill.groups[i]&&people.has(id),"账单组或成员无法核对，请重新选择。");
  }
  requireValue(match.allocations.length<=maxAllocations,"每份核对单最多保存 20,000 条拆分。");
  for(const {group,source,position,value} of match.allocations) {
    const key=entryKey(source,position),entry=entries.get(key);
    requireValue(match.owners.has(group),"请先指定这组费用的成员。");
    requireValue(entry&&entry.currency===bill.groups[group].currency,"请使用同一币种的原始流水。");
    requireValue(value!==0n&&(value>0n)===(entry.value>0n),"流水的收支方向不一致。");
    requireValue(entry.currency!=="CNY"||value%cent===0n,precisionHint);
    const link=group+":"+key;
    requireValue(!positions.has(link),"该组已经关联这笔流水。如需修改，请先移除。");
    positions.add(link);
    const used=(byEntry.get(key)??0n)+value;
    requireValue(abs(used)<=abs(entry.value),"这笔流水已分给其他费用组，剩余金额不足。");
    byEntry.set(key,used);
    byGroup.set(group,(byGroup.get(group)??0n)+value);
  }
  const warnings=possibleRepeats(statements,byEntry),suspect=new Set<number>();
  for(const a of match.allocations)if(warnings.has(entryKey(a.source,a.position)))suspect.add(a.group);
  const totals=new Map<string,{id:string;currency:string;recorded:bigint;net:bigint;open:number;groups:number;suspect:number}>();
  for(const [i,id] of match.owners){
    const {currency,amount}=bill.groups[i];
    const bucket=id+":"+currency;
    const t=totals.get(bucket)??{id,currency,recorded:0n,net:0n,open:0,groups:0,suspect:0};
    const linked=byGroup.get(i);
    t.recorded+=amount;
    t.net+=linked??0n;
    if(suspect.has(i))t.suspect++;
    if(linked===undefined||linked!==amount||suspect.has(i))t.open++;
    t.groups++;
    totals.set(bucket,t);
  }
  return {byEntry,byGroup,warnings,suspect,totals:[...totals.values()]};
}

const digest=(value:unknown)=>fingerprint(new TextEncoder().encode(JSON.stringify(value)).buffer);
export function validScope(scope?:string):scope is string {
  return typeof scope==="string"&&/^[a-f0-9]{64}$/.test(scope);
}
const scopeHint="无法确认当前个人空间，暂不能保存或恢复核对单。";
const spaceDigest=(scope:string,bill:FocusBill)=>digest(["zhan-billing-space/v2",scope,bill.sha256]);

async function identities(people:Map<string,string>,space:string) {
  // Bind permanent member IDs to this space and bill. Names may change.
  return new Map(await Promise.all([...people.keys()].map(async id=>[id,
    await digest(["zhan-billing-person/v2",space,id])] as const)));
}

export async function saveMatch(bill:FocusBill,statements:Statement[],match:Matching,
                                people:Map<string,string>,scope?:string) {
  requireValue(validScope(scope),scopeHint);
  settle(bill,statements,match,people);
  const space=await spaceDigest(scope,bill),ids=await identities(people,space);
  // Sorted digest indexes keep the file compact and independent of re-selection order.
  const sources=sourceIds(statements);
  const data={schema:"zhan-billing-map/v2",scope:space,bill:bill.sha256,statements:sources,
    groups:[...match.owners].map(([i,id])=>[bill.groups[i].rows[0].line,ids.get(id)]),
    portions:match.allocations.map(a=>[bill.groups[a.group].rows[0].line,sources.indexOf(a.source),a.position,fixed(a.value)])};
  return JSON.stringify({data,checksum:await digest(data)})+"\n";
}

async function readMap(file:File) {
  requireValue(file.size>0&&file.size<=3*1024*1024&&/\.json$/i.test(file.name));
  try {
    const input=new TextDecoder("utf-8",{fatal:true}).decode(await file.arrayBuffer());
    const {data,checksum}=JSON.parse(input);
    requireValue(data?.schema!=="zhan-billing-map/v1","旧版核对单没有个人空间信息，无法安全恢复。");
    // Only our canonical, explicit export. The checksum detects accidental edits, not forgery.
    requireValue(data?.schema==="zhan-billing-map/v2"&&input.trim()===JSON.stringify({data,checksum})&&
      Object.keys(data).join()==="schema,scope,bill,statements,groups,portions"&&checksum===await digest(data));
    return data;
  }catch(e){
    if(e instanceof BillError)throw e;
    throw new BillError("核对单无法读取，原归属未改动。");
  }
}

export async function recoverMatch(file:File,bill:FocusBill,statements:Statement[],people:Map<string,string>,scope?:string) {
  requireValue(validScope(scope),scopeHint);
  const data=await readMap(file);
  requireValue(bill.sha256===data.bill,"云账单原件不同，请选择导出核对单时的同一份文件。");
  const space=await spaceDigest(scope,bill);
  requireValue(data.scope===space,"个人空间不同，未恢复旧归属。");
  const sources=sourceIds(statements);
  requireValue(Array.isArray(data.statements)&&data.statements.length===sources.length&&
    sources.every((s,i)=>data.statements[i]===s),"入账流水原件不同，请按核对单选回全部原文件。");
  requireValue(Array.isArray(data.groups)&&data.groups.length<=bill.groups.length&&
    Array.isArray(data.portions)&&data.portions.length<=maxAllocations);
  const identitiesByHash=new Map([...(await identities(people,space))].map(([id,hash])=>[hash,id]));
  const groupByLine=new Map(bill.groups.map((g,i)=>[g.rows[0].line,i]));
  const match=emptyMatch();
  for(const row of data.groups) {
    requireValue(Array.isArray(row)&&row.length===2);
    const group=groupByLine.get(row[0]),id=identitiesByHash.get(row[1]);
    requireValue(group!==undefined&&!match.owners.has(group)&&id,"成员或分组已变化，未恢复旧归属。");
    match.owners.set(group,id);
  }
  for(const row of data.portions) {
    requireValue(Array.isArray(row)&&row.length===4&&Number.isSafeInteger(row[1])&&sources[row[1]]&&
      Number.isSafeInteger(row[2])&&typeof row[3]==="string"&&/^-?\d{1,20}(?:\.\d{1,10})?$/.test(row[3]));
    const group=groupByLine.get(row[0]);
    requireValue(group!==undefined);
    match.allocations.push({group,source:sources[row[1]],position:row[2],value:amount(row[3],row[0])});
  }
  settle(bill,statements,match,people);
  return match;
}

export function summaryCsv(bill:FocusBill,statements:Statement[],match:Matching,people:Map<string,string>) {
  const {byGroup,suspect}=settle(bill,statements,match,people);
  const sources=sourceIds(statements);
  const allocationRows=new Map<number,string[]>();
  for(const a of match.allocations) {
    const rows=allocationRows.get(a.group)??[];
    const s=statements.find(s=>s.sha256===a.source)!;
    const unit=s.kind==="银行"?"笔":"行";
    rows.push("原件"+(sources.indexOf(a.source)+1)+" "+s.kind+" 第"+a.position+unit+" ("+fixed(a.value)+")");
    allocationRows.set(a.group,rows);
  }
  function csv(value:string) {
    const cleaned=value.replace(/[\u0000-\u001F\u007F]/g," ");
    return '"'+cleaned.replace(/"/g,'""')+'"';
  }
  // Prefix every user-provided label so spreadsheet applications treat it as text.
  const header=["云账单摘要","入账原件摘要（按序号）","费用组","原件行号",bill.costs?"查询区间 UTC":"账期 UTC","币种",
    "成员（手工归属）",bill.costs?"组织记录成本":"开票计费金额","手工关联流水净支出",
    "差额（计费减关联净支出，未关联按零计）","流水位置及分配额","核对结果"];
  const list=sources.join(" ");
  return "\uFEFF"+[header,...bill.groups.map((g,i)=>{
    const linked=byGroup.get(i),net=linked??0n,who=people.get(match.owners.get(i)??"");
    return [bill.sha256,list,String(i+1),g.rows.map(r=>r.line).join(" "),g.period,g.currency,
      who?"成员 "+who:"未归属",fixed(g.amount),fixed(net),fixed(g.amount-net),
      allocationRows.get(i)?.join(" ")??"",suspect.has(i)?"疑似跨渠道重复，待核":
        linked===undefined?"未关联":net===g.amount?"金额相符":"有差额"];
  })].map(row=>row.map(csv).join(",")).join("\r\n")+"\r\n";
}
