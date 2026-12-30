import type { MembersClient } from "./membersClient";
import { validLocalACP, validLocalCrew, type LocalACP, type LocalCrew } from "./channelLines.ts";

export const stateNames = {
  running:"在跑", queued:"排队中", paused:"已暂停", failed:"失败", blocked:"卡住",
  waiting:"等待中", sending:"发送中", dead:"重试已用尽", delivered:"已送到",
  completed:"已完成", cancelled:"已取消", unknown:"状态待核对",
};
export const kindNames = {
  approval:"审批", question:"提问", failed:"异常处置", takeover:"接管", compression:"压缩申请", reply:"回复",
};
export const choiceNames = {
  approve:"全部同意", reject:"全部拒绝", delegate:"交给负责人定", answer:"写下答复",
  resume:"续跑", reassign:"改派", cancel:"取消整支", read:"标记已读",
  compress:"同意压缩", skip:"先不压缩",
};
export type Choice = keyof typeof choiceNames;
type Kind = keyof typeof kindNames;
type State = keyof typeof stateNames;
type Base = {id:string; title:string; at:number|null};
export type Entry = Base & {state:State; owner:string; channel?:string; sender?:string; detail?:string; parent?:string|null;
  attempts?:number|null; maxAttempts?:number|null; deliveredAt?:number|null; nextAttemptAt?:number|null};
type Line = {name:string;label:string;at:number|null;detail:string;local?:LocalACP|LocalCrew};
export type LineGroup = {title:string;source:string;at:number|null;notice:string;note:string;rows:Line[];seats?:Line[]};
export type Issue = Base & {kind:Kind; task:string|null; detail:string; parts:string[]; incomplete:boolean;
  actions:Choice[]; targets:string[]};
export type RecordLine = Base & {kind:Kind; choice:Choice; note:string};
export type Row = Entry|Issue|RecordLine;
export type Focus = Row|{id:string;changed:true};
export type Attention = {linked:boolean;channels:number;partial:boolean};
type Change = {id:string;choice:Choice;note:string};
export type Snapshot = {
  connected:boolean; tasks:Entry[]|null; queue:Entry[]|null; attention:Issue[]; history:RecordLine[];
  historyCount?:number; notices:string[]; lines?:LineGroup[];
};

const projectionNames = ["orca-live.json","sessions-live.json","approvals.json","acp-live.json","crewvela-results.json","context-live.json"];
const label = (s:unknown)=>typeof s==="string" && s.length<=260;
const stamp = (v:number|null)=>v===null || (Number.isSafeInteger(v) && v>0 && v<8640000000000000);
const validRows = (rows?:Line[],source="")=>Array.isArray(rows) && rows.length<=10000 &&
  rows.every(r=>r && label(r.name) && label(r.label) && label(r.detail) && stamp(r.at) &&
    (r.local===undefined || source==="acp-live.json" && (r.name==="OpenCode"||r.name==="Qwen Code") && validLocalACP(r.local,r.label) ||
     source==="crewvela-results.json" && r.at!==null && r.name==="OpenCode 本机" && validLocalCrew(r.local,r.label)));
export function validLines(lines:unknown):lines is LineGroup[] {
  return Array.isArray(lines) && lines.length<=projectionNames.length && lines.every((g:LineGroup)=>g && projectionNames.includes(g.source) &&
    label(g.title) && label(g.note) && label(g.notice) && stamp(g.at) && validRows(g.rows,g.source) &&
    (g.source==="context-live.json" ? validRows(g.seats) : g.seats===undefined)) &&
    new Set(lines.map(g=>g.source)).size===lines.length;
}

export async function channelSnapshot(client:Pick<MembersClient,"channelDesk">, body?:Change) {
  const data = await client.channelDesk(body);
  if (data.version !== 1 || data.liveDispatch !== false || data.actionAllowed !== false ||
      typeof data.connected !== "boolean" || ![data.history,data.notices,data.attention].every(Array.isArray) ||
      [data.queue,data.tasks].some(list => list !== null && !Array.isArray(list)) ||
      (data.lines!==undefined && !validLines(data.lines)))
    throw new Error("旧版记录暂时无法核对。");
  return data as Snapshot;
}

// History reuses the issue id. A draft must not follow it there or move to
// another issue with the same title, count or task.
export function reconcileFocus(previous:Focus|undefined, next:Snapshot):Focus|undefined {
  if (!previous || "changed" in previous) return previous;
  if ("actions" in previous) {
    const issue=next.attention.find(row=>row.id===previous.id);
    // Choices and targets also depend on the membership of the linked task.
    if (issue && issue.kind===previous.kind && issue.task===previous.task &&
        issue.title===previous.title && issue.detail===previous.detail && issue.incomplete===previous.incomplete &&
        (["actions","targets","parts"] as const).every(key=>issue[key].length===previous[key].length &&
          issue[key].every((value,index)=>value===previous[key][index]))) return issue;
    return {id:previous.id,changed:true};
  }
  const rows="choice" in previous ? next.history : "sender" in previous ? next.queue : next.tasks;
  return rows?.find(row=>row.id===previous.id);
}

export function agrees(view:Snapshot, attention?:Attention) {
  return !attention || attention.partial ||
    ((attention.linked || !view.connected) && attention.channels===view.attention.filter(row=>row.kind!=="reply").length);
}

// Coalesce overlapping reads. A save takes precedence over a pending read.
// Observations during a save trigger one follow-up read, never another write.
export function channelUpdates(client:Pick<MembersClient,"channelDesk">, handlers:{
  received:(view:Snapshot,saved:boolean)=>void;
  failed:(message:string,writing:boolean)=>void;
  phase:(value:"reading"|"saving"|"idle")=>void;
}) {
  let revision=0, pending=false, writing=false, again=false, disposed=false;
  async function run(change?:Change) {
    if (disposed) return;
    if (pending && (!change || writing)) {
      if (!change) again=true;
      return;
    }
    const turn=++revision;
    pending=true;writing=!!change;again=false;
    handlers.phase(change?"saving":"reading");
    try {
      const result=await channelSnapshot(client,change);
      if (turn===revision && (change || !again)) handlers.received(result,!!change);
    } catch (reason) {
      if (turn!==revision) return;
      const message=reason instanceof Error ? reason.message : "无法确认结果，请刷新核对。";
      if (message.includes("已停止提供")) again=false;
      else if (change) again=true;
      if (change || !again) handlers.failed(message,!!change);
    } finally {
      if (turn===revision) {
        pending=false;writing=false;
        if (again) void run();
        else handlers.phase("idle");
      }
    }
  }
  return {run,dispose:()=>{disposed=true;revision++;}};
}

export function groups(rows:Entry[]) {
  return (Object.keys(stateNames) as State[]).map(state => ({
    state, title:stateNames[state], rows:rows.filter(row=>row.state===state),
  })).filter(g=>g.rows.length);
}

export function counts(rows:Entry[], includeOther=false) {
  const totals = new Map(groups(rows).map(g=>[g.state,g.rows.length]));
  const four = (["running","queued","paused","failed"] as const)
    .map(k=>stateNames[k]+" "+(totals.get(k)??0));
  if (includeOther) {
    for (const [state,total] of totals) {
      if (!["running","queued","paused","failed"].includes(state)) four.push(stateNames[state]+" "+total);
    }
  }
  return four.join("　");
}

export type Branch = {row:Entry;depth:number;missing:boolean};

/** Derive edges from parent only. Detach cycles without losing their descendants.
 * Iterative traversal also works for a chain longer than the JS call stack. */
export function taskTree(tasks:Entry[]) {
  const index = new Map(tasks.map(row=>[row.id,row]));
  const checked = new Set<string>(), invalid = new Set<string>();
  for (const task of tasks) {
    const path = new Map<string,number>();
    let cursor:Entry|undefined = task;
    while (cursor && !checked.has(cursor.id)) {
      if (path.has(cursor.id)) {
        const begin = path.get(cursor.id)!;
        for (const [id,pos] of path) if (pos>=begin) invalid.add(id);
        break;
      }
      path.set(cursor.id,path.size);
      cursor = cursor.parent ? index.get(cursor.parent) : undefined;
    }
    path.forEach((_,id)=>checked.add(id));
  }
  const children = new Map<string,Entry[]>(), roots:Entry[] = [];
  for (const row of tasks) {
    if (row.parent && !index.has(row.parent)) invalid.add(row.id);
    if (!row.parent || invalid.has(row.id)) roots.push(row);
    else {
      if (!children.has(row.parent)) children.set(row.parent,[]);
      children.get(row.parent)!.push(row);
    }
  }
  const tree:Branch[] = [], stack = roots.reverse().map(row=>({row,depth:0}));
  while (stack.length) {
    const {row,depth} = stack.pop()!;
    tree.push({row,depth,missing:invalid.has(row.id)});
    const list = children.get(row.id) ?? [];
    for (let i=list.length-1;i>=0;i--) stack.push({row:list[i],depth:depth+1});
  }
  return tree;
}

/** Return only edges retained by taskTree. Detached cycles and missing parents
 * are explicitly marked, never reconstructed from names. */
export function taskRelations(tasks:Entry[], id:string) {
  const tree=taskTree(tasks), index=tree.findIndex(branch=>branch.row.id===id);
  if (index<0) return null;
  const selected=tree[index], ancestors:Branch[]=[];
  let depth=selected.depth;
  for (let i=index-1;i>=0 && depth>0;i--) {
    if (tree[i].depth===depth-1) {ancestors.unshift(tree[i]);depth--;}
  }
  const children:Branch[]=[];
  for (let i=index+1;i<tree.length && tree[i].depth>selected.depth;i++) children.push(tree[i]);
  return {selected,ancestors,children};
}

export function summary(row:Row, missing=false) {
  if ("choice" in row) return row.choice==="answer"?"答复已保存在本机。":"本机已记下「"+choiceNames[row.choice]+"」。";
  if ("kind" in row) return row.kind==="reply" ? "这是一条回复，无需决定。" :
    "待核对的"+kindNames[row.kind]+"，选择只保存在本机。";
  if (missing) return "上级任务关系待核对。";
  return (row.owner ? row.owner+"　" : "")+stateNames[row.state];
}
