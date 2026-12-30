import type {StageERes} from "../stageEClient.ts";

export type ReadCrew=(body?:unknown)=>Promise<StageERes>;
const clients={
  OpenCode:{version:"1.19.6",model:"Qwen3-4B-Q4_K_M"},
  Codex:{version:"0.180.0",model:"Qwen2.5-Coder-7B-Instruct-Q4_K_M"},
};
export const routes={group:["OpenCode","Codex"],opencode:["OpenCode"],codex:["Codex"]} as const;
export type Choice=keyof typeof routes;
export type Reply={
  client:keyof typeof clients;version:string;model:string;text:string;usage:{prompt:number;completion:number;total:number};
  elapsedMs:number;inferenceMs:number;replyDigest:string;requestDigest:string;resultDigest:string;
};
export type Citation={requestId:string;client:Reply["client"];replyDigest:string;question:string;quote:string};
export function quoted(c:Pick<Citation,"question"|"quote">) {return `问「${c.question}」答「${c.quote}」。`;}
export type Item={
  citation?:Citation;
  choice:Choice;requestId:string;text:string;at:number;maxCalls:number;state:"running"|"uncertain"|"answered";
  answers?:Reply[];checks?:string[];calls?:number;elapsedMs?:number;journalDigest?:string;
};
export type CrewView={
  revision:string;version:1;liveDispatch:false;actionAllowed:false;enabled:boolean;
  used:number;reserved:number;remaining:number;limit:number;items:Item[];
};
const uuid=(v:unknown)=>typeof v==="string" && /^[a-f0-9]{8}-[a-f0-9]{4}-4[a-f0-9]{3}-[89ab][a-f0-9]{3}-[a-f0-9]{12}$/.test(v);
const hash=(v:unknown)=>typeof v==="string" && /^[0-9a-f]{64}$/.test(v);
const count=(n:number,lo=0,hi=1000)=>Number.isSafeInteger(n) && n>=lo && n<=hi;
const plain=(text:unknown)=>typeof text==="string" && text.trim() && !/[\u0000\ud800-\udfff]/u.test(text);

/** Keep the exact verified text with its receipt. Attribution is per reply, not per role. */
export function crewTodo(item:Item,answer:Reply) {
  const facts=item.checks?.length?"\n本机复算　"+item.checks.join(" "):"";
  return {message:true,key:"crew:"+item.requestId+":"+answer.client,at:item.at,
    from:"本机群答 · "+answer.client+" · 原答 "+answer.replyDigest.slice(0,12),
    text:"问题　"+item.text+"\n原答　"+answer.text+facts+"\n请核实内容后再采用。"};
}

export function localCalculation(raw:unknown,revision:string):string|null {
  const v=raw as Pick<CrewView,"version"|"revision"|"liveDispatch"|"actionAllowed">&{calculation:string|null;calls:0};
  if (v?.version!==1 || !uuid(revision) || v.revision!==revision || v.liveDispatch!==false ||
      v.actionAllowed!==false || v.calls!==0 || v.calculation!==null &&
      (!plain(v.calculation) || v.calculation.length>196 || !/^支出 [0-9.]+ 元，(正好用完预算|(结余|超支) [0-9.]+ 元)。[0-9.]+ − [0-9.]+ × [0-9.]+ = -?[0-9.]+ 元。$/.test(v.calculation)))
    throw Error("无法核对计算结果");
  return v.calculation;
}

export function crewView(raw:unknown):CrewView {
  const data=raw as CrewView;
  const bad=()=>{throw new Error("请重新核对群答原件。");};
  if (!data || data.version!==1 || data.liveDispatch!==false || data.actionAllowed!==false ||
      !uuid(data.revision) || !count(data.limit) || !count(data.used) || !count(data.reserved) ||
      data.used+data.reserved>1000 || data.enabled!==(data.limit>0) ||
      data.remaining!==Math.max(0,data.limit-data.used-data.reserved) ||
      !Array.isArray(data.items) || data.items.length>12) bad();
  let used=0,reserved=0,active=0;
  const seen=new Set();
  for (const item of data.items) {
    if (!item || !uuid(item.requestId) || seen.has(item.requestId) || typeof item.choice!=="string" ||
        !Object.hasOwn(routes,item.choice) || routes[item.choice].length!==item.maxCalls ||
        !plain(item.text) || Array.from(item.text).length>80 || !count(item.at,1,Number.MAX_SAFE_INTEGER)) bad();
    if (item.citation!==undefined) {
      const c=item.citation;
      if(!c || Object.keys(c).sort().join()!=="client,question,quote,replyDigest,requestId" ||
         !uuid(c.requestId) || seen.has(c.requestId) || item.requestId===c.requestId || item.maxCalls!==1 ||
         !["OpenCode","Codex"].includes(c.client) || !hash(c.replyDigest) || !plain(c.question) ||
         !plain(c.quote) || !item.text.startsWith(quoted(c)) || item.text===quoted(c)) bad();
      const previous=data.items.find(i=>i?.requestId===c.requestId);
      if ((!previous && data.items.length<12) || previous &&
          (previous.state!=="answered" || !previous.text.includes(c.question) ||
           !previous.answers?.some(a=>a.client===c.client && a.replyDigest===c.replyDigest &&
             a.text.includes(c.quote)))) bad();
    }
    seen.add(item.requestId);
    if (item.state!=="answered") {
      if (!["running","uncertain"].includes(item.state) || item.answers || item.calls || item.journalDigest) bad();
      if (item.state==="running") active++;
      reserved+=item.maxCalls;
      continue;
    }
    if (item.checks!==undefined && (!Array.isArray(item.checks) || !item.checks.every(plain))) bad();
    if (!hash(item.journalDigest) || item.calls!==item.maxCalls || !count(item.elapsedMs!,1,900000) ||
        !Array.isArray(item.answers) || item.answers.length!==item.maxCalls) bad();
    used+=item.maxCalls;
    for (const [index,answer] of item.answers!.entries()) {
      if (!answer || answer.client!==routes[item.choice][index] || answer.model!==clients[answer.client].model ||
          answer.version!==clients[answer.client].version || !plain(answer.text) ||
          ![answer.requestDigest,answer.resultDigest,answer.replyDigest].every(hash) ||
          answer.requestDigest!==item.answers![0].requestDigest ||
          !count(answer.elapsedMs,1,item.elapsedMs) || !count(answer.inferenceMs,1,answer.elapsedMs) ||
          !answer.usage || !count(answer.usage.prompt,1,4096-64) || !count(answer.usage.completion,1,64) ||
          answer.usage.total!==answer.usage.prompt+answer.usage.completion) bad();
    }
  }
  if (active>1 || used>data.used || reserved>data.reserved ||
      data.items.length<12 && (used!==data.used || reserved!==data.reserved)) bad();
  return data;
}
