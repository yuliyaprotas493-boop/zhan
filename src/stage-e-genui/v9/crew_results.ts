/** Compare native CrewVela records in this tab. Retain only digests, times and fixed labels. */
const members={
  "opencode-free":"OpenCode","qoder-cn":"Qoder 国内版","qoder-intl":"Qoder 国际版",
  gemini:"Gemini","minimax-mcode":"MiniMax",glm:"GLM",zcode:"ZCode",codex:"Codex","claude-code":"Claude Code",
};
const methods={
  ask:"单问","group-sequential":"顺序群答","group-parallel":"并行群答",
  "handoff-draft":"交接初稿","handoff-review":"交接复核","handoff-revise":"交接修订",
  template:"模板提问","queue-bridge":"队列问答",
};
const knownMember=(name:unknown)=>typeof name==="string" && Object.hasOwn(members,name);
const limit=4*1024*1024;
const maxRecords=1024;
const encoder=new TextEncoder();
type Source="journal"|"result";
type Fields={
  key:string;signature:string;question:string;answer:string|null;member:string;method:string;
  local:boolean;at:number;sent:boolean;valid:boolean;
};
type Pair={item:Fields;journal:boolean;result:boolean;conflict:boolean};
export type CrewSelection={pairs:Map<string,Pair>;duplicate:number;excluded:number;bytes:number};
export type CrewEntry=Omit<Fields,"signature"|"valid"> & {status:"有回复"|"未回复"|"缺结果原件"|"缺消息日志"|"待核对"};

function required(check:unknown):asserts check {
  if (!check) throw new Error();
}

async function digest(bytes:Uint8Array<ArrayBuffer>) {
  const hash=await crypto.subtle.digest("SHA-256",bytes);
  return Array.from(new Uint8Array(hash),n=>n.toString(16).padStart(2,"0")).join("");
}

async function read(file:File) {
  required(file.size>0 && file.size<=limit);
  const bytes=new Uint8Array(await file.arrayBuffer());
  required(bytes.byteLength===file.size);
  return bytes;
}

// Compare the exact bytes, including newlines and any UTF-8 BOM.
export async function crewQuestion(file:File) {
  return digest(await read(file));
}

export async function crewReply(row:CrewEntry,file:File) {
  required(row.status==="有回复" && row.answer && /^[a-f0-9]{64}$/.test(row.answer));
  return row.answer===await digest(await read(file));
}

async function fields(line:string,filename?:string):Promise<Fields|null> {
  // The adapter writes flat JSON. Count keys before projection so duplicate
  // properties cannot hide a different member, question, reply or exit code.
  const row=JSON.parse(line);
  required(row && typeof row==="object" && !Array.isArray(row) && typeof row.kind==="string");
  const keys=Object.keys(row).sort();
  const quoted:string[]=line.match(/"(?:[^"\\]|\\.)*"\s*:?/g)??[];
  required(quoted.filter(key=>key.endsWith(":")).length===keys.length);
  required(typeof row.id==="string" && /^[0-9]{8}-[0-9]{6}-[0-9a-f]{6}$/.test(row.id)
    && (filename===undefined || filename===row.id+".json"));
  if (!Object.hasOwn(methods,row.kind)) return null;
  required(keys.every(key=>row[key]===null || typeof row[key]==="boolean" || Number.isFinite(row[key])
    || typeof row[key]==="string" && !/[\ud800-\udfff]/u.test(row[key])));
  required(knownMember(row.member)
    && typeof row.ts==="string" && /^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(?:Z|[+-]\d\d:\d\d)$/.test(row.ts)
    && typeof row.message==="string" && row.message.trim());
  const at=Date.parse(row.ts);
  required(Number.isFinite(at));
  const sent=row.dispatchStarted===true;
  const success=row.ok===true && sent && row.exit===0 && typeof row.reply==="string" &&
    !!row.reply.trim() && !row.reply.trimStart().startsWith("[error]") && row.error==="";
  const failed=row.ok===false && typeof row.dispatchStarted==="boolean" && typeof row.reply==="string" &&
    (row.exit===null || sent && Number.isSafeInteger(row.exit)) &&
    (!sent ? row.reply==="" : row.exit!==0 || !row.reply.trim() || row.reply.startsWith("[error]"));
  // Native handoffs are separate prompts without a shared transaction id.
  // Queue metadata can identify a question, never receipt by its addressee.
  const valid=at>0 && at<=Date.now() && (success || failed) &&
    (row.kind!=="handoff-review" || knownMember(row.handoff_from)) &&
    (row.kind!=="handoff-revise" || knownMember(row.handoff_review_by)) &&
    (row.kind!=="queue-bridge" || typeof row.queue_id==="string" && !!row.queue_id.trim());
  const [key,signature,question,answer]=await Promise.all([
    digest(encoder.encode(row.id)),digest(encoder.encode(JSON.stringify(keys.map(k=>[k,row[k]])))),
    digest(encoder.encode(row.message)),valid && success ? digest(encoder.encode(row.reply)) : null,
  ]);
  const local=(row.member==="opencode-free" && row.model==="zhan/Qwen3-4B-Q4_K_M") ||
    (row.member==="codex" && row.model==="Qwen2.5-Coder-7B-Instruct-Q4_K_M" && row.funding==="本机离线推理，不使用平台账号");
  return {key,signature,question,answer,at,sent,valid,local,
    member:members[row.member as keyof typeof members],method:methods[row.kind as keyof typeof methods]};
}

export async function addCrewFiles(previous:CrewSelection|undefined,files:File[],active=()=>true):Promise<CrewSelection> {
  const bytes=(previous?.bytes??0)+files.reduce((n,f)=>n+f.size,0);
  required(files.length && files.length<=maxRecords && bytes<=limit);
  const pairs=new Map(previous?.pairs);
  let duplicate=previous?.duplicate??0,excluded=previous?.excluded??0;
  for (const file of files) {
    const source:Source=file.name==="messages.jsonl"?"journal":"result";
    required(active() && (source==="journal" || /^[0-9]{8}-[0-9]{6}-[0-9a-f]{6}\.json$/.test(file.name)));
    const text=new TextDecoder("utf-8",{fatal:true}).decode(await read(file));
    const lines=source==="journal"?text.trimEnd().split(/\r?\n/):[text];
    required(lines.length<=maxRecords);
    for (const line of lines) {
      required(active());
      const item=await fields(line,source==="result"?file.name:undefined);
      if (!item) {excluded++;continue;}
      const existing=pairs.get(item.key);
      if (existing?.[source] && existing.item.signature===item.signature) duplicate++;
      const pair=existing ? {...existing} : {item,journal:false,result:false,conflict:false};
      pair[source]=true;
      pair.conflict ||= pair.item.signature!==item.signature;
      pairs.set(item.key,pair);
      required(pairs.size<=maxRecords);
    }
  }
  return {pairs,duplicate,excluded,bytes};
}

export function crewQuestions(selection:CrewSelection) {
  const entries:CrewEntry[]=[];
  let conflicts=0;
  for (const pair of selection.pairs.values()) {
    if (pair.conflict) {conflicts++;continue;}
    const {item}=pair;
    const status=!pair.journal ? "缺消息日志" : !pair.result ? "缺结果原件" :
      !item.valid ? "待核对" : item.answer ? "有回复" : "未回复";
    entries.push({status,key:item.key,question:item.question,member:item.member,method:item.method,
      at:item.at,local:item.local,sent:item.sent,answer:status==="有回复"?item.answer:null});
  }
  const questions=new Map<string,CrewEntry[]>();
  for (const row of entries.sort((a,b)=>b.at-a.at || a.key.localeCompare(b.key))) {
    if (!questions.has(row.question)) questions.set(row.question,[]);
    questions.get(row.question)!.push(row);
  }
  return {questions,conflicts};
}

export function crewCounts(rows:CrewEntry[]) {
  const members=new Set(rows.map(r=>r.member));
  const replied=rows.filter(r=>r.status==="有回复");
  const missing=rows.filter(r=>r.status==="缺消息日志" || r.status==="缺结果原件").length;
  const failed=rows.filter(r=>r.status==="未回复").length;
  return {members:Array.from(members),answered:new Set(replied.map(r=>r.member)).size,replies:replied.length,
    failed,missing,uncertain:rows.length-replied.length-missing-failed};
}
