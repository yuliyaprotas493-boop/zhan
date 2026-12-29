export type Reading = {
  job:number; turn:number; at:number; name:string; model:string;
  prompt?:number; completion?:number; window?:number; excerptUsed?:boolean; excerptDeltaBytes?:number;
  excerptSkip?:"no_saving"; excerptAdded?:number;
};
type Policy = {auto:boolean; threshold:number};
export type ContextRow = {
  room:string; revision:number; updated:number; archived:boolean; linked:boolean; busy:boolean;
  state:Policy & {n:number; settled:number; active:number; activeJob:number};
  reading:Reading|null; reason:string; progress:string; can:boolean; pending:boolean;
};
export type Operation = "approve"|"reject"|"manual"|"withdraw"|"policy";
export const eventTitle = {
  approve:"已批准压缩", reject:"本轮不压缩", manual:"已手动整理",
  automatic:"已自动压缩", withdraw:"已撤回摘录", policy:"已保存压缩设置",
};
export type Event = Policy & {
  n:number; op:keyof typeof eventTitle; at:number; reading:Reading|null; turns?:number[]; seal?:string;
};
export type ContextDetail = {
  session:string; row:ContextRow; warning:string; events:Event[];
  current:null|{rounds:{turn:number;lines:{name:string;text:string;tail?:string;clipped:boolean}[]}[]};
};

function assert(valid:unknown):asserts valid {
  if (!valid) throw new Error("上下文记录未核对，请刷新后再试。");
}
const nat=(value:unknown)=>Number.isSafeInteger(value) && (value as number)>=0;
const positive=(value:unknown)=>nat(value) && value!==0;
const validPolicy=(p:Policy)=>typeof p?.auto==="boolean" && positive(p.threshold) && p.threshold<=100;
function validateReading(r:Reading|null,max:number) {
  if (r===null) return;
  assert(positive(r?.job) && positive(r.turn) && r.turn<=max && positive(r.at) &&
    typeof r.name==="string" && typeof r.model==="string");
  assert(r.excerptUsed===undefined || typeof r.excerptUsed==="boolean");
  assert(r.excerptDeltaBytes===undefined || r.excerptUsed===true && Number.isSafeInteger(r.excerptDeltaBytes));
  assert(r.excerptSkip===undefined || r.excerptUsed===false && r.excerptSkip==="no_saving");
  assert(r.excerptAdded===undefined || r.excerptUsed===true && nat(r.excerptAdded));
  if (r.prompt!==undefined || r.completion!==undefined || r.window!==undefined) {
    assert(positive(r.prompt) && positive(r.completion));
    const used=r.prompt!+r.completion!;
    assert(positive(used) && (r.window===undefined || positive(r.window) && r.window>=used));
  }
}
function validate(row:ContextRow) {
  const state=row?.state;
  assert(row && typeof row.room==="string" && row.room && nat(row.revision) && positive(row.updated) &&
    typeof row.reason==="string" && typeof row.progress==="string" &&
    [row.archived,row.linked,row.busy,row.can,row.pending].every(b=>typeof b==="boolean"));
  assert(validPolicy(state) && [state.active,state.n,state.settled,state.activeJob].every(nat) &&
    state.active<=state.n && !!state.active===!!state.activeJob);
  validateReading(row.reading,row.revision);
  assert(row.reading?.window ? !row.reason : !!row.reason);
  if (row.can) assert(row.reading && !row.archived && !row.busy && !row.linked);
  if (row.pending) assert(row.can && row.reading?.window && row.reading.job>state.settled &&
    (row.reading.prompt!+row.reading.completion!)*100>=state.threshold*row.reading.window);
}
function envelope(raw:unknown):asserts raw is {version:1;session:string;actionAllowed:false} {
  const result=raw as {version:number;session:string;actionAllowed:boolean};
  assert(result?.version===1 && result.actionAllowed===false && typeof result.session==="string" && result.session);
}
export function contextRows(raw:unknown):ContextRow[] {
  envelope(raw);
  const rows=(raw as unknown as {rows:ContextRow[]}).rows;
  assert(Array.isArray(rows));
  rows.forEach(validate);
  assert(new Set(rows.map(row=>row.room)).size===rows.length);
  return rows;
}
export function detail(raw:unknown,room:string):ContextDetail {
  envelope(raw);
  const value=raw as unknown as ContextDetail;
  validate(value.row);
  const {row,events,current}=value;
  assert(row.room===room && typeof value.warning==="string" && Array.isArray(events) &&
    Boolean(row.state.active)===Boolean(current || value.warning));
  let before=row.state.n+1;
  for (const e of events) {
    assert(positive(e?.n) && e.n<before && validPolicy(e) && positive(e.at) && Object.hasOwn(eventTitle,e.op) &&
      (e.turns===undefined || Array.isArray(e.turns) && e.turns.every(n=>positive(n) && n<=row.revision)));
    validateReading(e.reading,row.revision);
    before=e.n;
  }
  if (current!==null) {
    let prior=0;
    assert(Array.isArray(current.rounds) && current.rounds.length && current.rounds.length<=3);
    for (const r of current.rounds) {
      assert(positive(r?.turn) && r.turn>prior && r.turn<=row.revision && Array.isArray(r.lines) && r.lines.length>1 &&
        r.lines.every(l=>typeof l?.name==="string" && typeof l.text==="string" && typeof l.clipped==="boolean" &&
          (l.tail===undefined || l.clipped && typeof l.tail==="string" && l.tail.length>0)));
      prior=r.turn;
    }
  }
  return value;
}
export function command(value:ContextDetail,op:Operation,policy?:Policy) {
  const {row,session}=value;
  if (op==="policy") assert(policy && validPolicy(policy));
  return {op,room:row.room,session,revision:row.revision,n:row.state.n,job:row.reading?.job??0,
    ...(op==="policy"?{auto:policy!.auto,threshold:policy!.threshold}:{})};
}
export function measured(r:Reading|null) {
  if (!r?.prompt || !r.completion) return "";
  const used=r.prompt+r.completion;
  if (!r.window) return used+" 词元";
  // Truncate instead of rounding into a threshold the request never reached.
  const pct=Math.floor(used*1000/r.window)/10;
  return (pct===0?"<0.1":pct)+"%（"+used+" / "+r.window+" 词元）";
}

export function excerptUsage({excerptUsed,excerptDeltaBytes:delta,excerptSkip,excerptAdded:added}:
    Pick<Reading,"excerptUsed"|"excerptDeltaBytes"|"excerptAdded"|"excerptSkip">) {
  if (excerptUsed===false) return excerptSkip==="no_saving"
    ? "摘录没有缩短这次输入，已保留原文。" : "这次没有带入摘录。";
  if (excerptUsed!==true) return "";
  const used=positive(added) ? "这次用摘录补入了 "+added+" 条较早的发言。" : "这次带入了摘录。";
  if (delta===undefined || !Number.isSafeInteger(delta)) return used;
  const change=delta===0 ? "大小不变" : (delta<0?"节省":"增加")+" "+Math.abs(delta)+" 字节";
  return used+"与未带入时相比，输入文本（UTF-8）"+change+"。";
}
