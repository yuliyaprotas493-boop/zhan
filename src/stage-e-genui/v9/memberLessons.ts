export type LessonReference={turn:string;actor:string;seal:string;source?:string};
export const labels={pending:"待核对",confirmed:"本人已核实",rejected:"已否决",reported:"已报错并停用",
  stopped:"已撤回",stale:"依据已变化，已停用"};
export type Candidate={turn:string;actor:string;name:string;at:number;number:number;
  rating:"useful"|"check"|"automatic";state:keyof typeof labels;blocked:string};
export type Observation={topic:string;revision:number;head:string;title:string;option:string;at:number;text:string};
export type Lesson=Candidate & LessonReference & {answer:string;question:string;method:string|null;observation:Observation|null;findings?:string[];reason?:string;
  usage?:{used:number;other:number;ratings?:{useful:number;check:number;unrated:number}}};
type Envelope={version:1;actionAllowed:false;liveDispatch:false;room:string};
type Page=Envelope & {rows:Candidate[];next:number|null;findings?:Candidate[];scanNext?:number|null};
type Detail=Envelope & {item:Lesson;options?:Observation[];next?:number|null};

const positive=(n:unknown)=>typeof n==="number" && Number.isSafeInteger(n) && n>0;
const cursor=(n:unknown)=>n===null || positive(n);
const text=(s:unknown)=>typeof s==="string" && !!s.trim();
const digest=(s:string)=>typeof s==="string" && /^[a-f0-9]{64}$/.test(s);
const valid=(v:Envelope,room:string)=>v?.version===1 && v.actionAllowed===false && v.liveDispatch===false && v.room===room;
const candidate=(r:Candidate)=>r && text(r.actor) && r.actor!=="me" && text(r.name) && text(r.turn) &&
  positive(r.at) && positive(r.number) && (r.rating==="check" || r.rating==="useful" || r.rating==="automatic") &&
  typeof r.state==="string" && Object.hasOwn(labels,r.state) && typeof r.blocked==="string" &&
  (r.rating==="useful" || !!r.blocked) && (r.state!=="confirmed" || r.rating==="useful" && !r.blocked);
const evidence=(o:Observation,after:number)=>o && /^d-[0-9a-f]{24}$/.test(o.topic) && digest(o.head) &&
  positive(o.revision) && positive(o.at) && o.at>after && text(o.title) && text(o.option) && text(o.text);

export function parseCandidates(raw:unknown,room:string) {
  const p=raw as Page;
  if (!valid(p,room) || !cursor(p.next) || !Array.isArray(p.rows) || p.rows.length>16 || !p.rows.every(r=>candidate(r) && r.rating!=="automatic") ||
      (p.findings!==undefined || p.scanNext!==undefined) && (!Array.isArray(p.findings) || p.findings.length>16 ||
        !cursor(p.scanNext!) || !p.findings.every(r=>candidate(r) && r.rating==="automatic") ||
        new Set([...p.rows,...p.findings].map(r=>r.turn+"."+r.actor)).size !== p.rows.length+p.findings.length))
    throw Error("暂时无法核对候选。");
  return p;
}

export function parseLesson(raw:unknown,room:string,ref:Pick<Candidate,"turn"|"actor">) {
  const d=raw as Detail, item=d?.item;
  const scores=item?.usage?.ratings;
  if (!valid(d,room) || !candidate(item) || item.turn!==ref.turn || item.actor!==ref.actor ||
      (item.usage!==undefined && (item.state!=="confirmed" || !item.usage ||
        !Number.isSafeInteger(item.usage.used) || !Number.isSafeInteger(item.usage.other) ||
        item.usage.other<0 || item.usage.used<item.usage.other)) ||
      (scores!==undefined && (!scores || ![scores.useful,scores.check,scores.unrated].every(n=>Number.isSafeInteger(n)&&n>=0)
        || scores.useful+scores.check+scores.unrated!==item.usage?.used)) ||
      (item.reason!==undefined && (!text(item.reason) || Array.from(item.reason).length>160 ||
          !["reported","rejected","stopped"].includes(item.state))) ||
      ((item.findings!==undefined || item.rating==="automatic") && (!item.blocked || !Array.isArray(item.findings) ||
        !item.findings.length || item.findings.length>6 || !item.findings.every(text))) ||
      !digest(item.seal) || !text(item.question) || typeof item.answer!=="string" ||
      !(item.state==="confirmed" ? item.observation && evidence(item.observation,item.at) &&
        item.method && text(item.method) && Array.from(item.method).length<=160 :
        item.observation===null && item.method===null) ||
      d.options!==undefined && (!cursor(d.next) || !Array.isArray(d.options) || d.options.length>16 ||
        !d.options.every(o=>evidence(o,item.at)))) throw Error("暂时无法核对证据。");
  return d;
}

export function reference(current:Lesson,latest:Lesson):LessonReference {
  if (current.state!=="confirmed" || latest.state!=="confirmed" || current.turn!==latest.turn ||
      current.actor!==latest.actor || current.seal!==latest.seal || current.method!==latest.method)
    throw Error("依据已变化，请重新核对。");
  return {actor:latest.actor,turn:latest.turn,seal:latest.seal};
}

type Method={turn:string;source:string;number:number;at:number;method:string;seal:string};
type Methods=Envelope & {actor:string;next:number|null;methods:Method[]};
const uuid=(s:string)=>typeof s==="string" && /^[a-f0-9]{8}-[a-f0-9]{4}-4[a-f0-9]{3}-[89ab][a-f0-9]{3}-[a-f0-9]{12}$/.test(s);

export function parseMethods(raw:unknown,room:string,actor:string,before?:number):Methods {
  const p=raw as Methods;
  if (!valid(p,room) || p.actor!==actor || !cursor(p.next) || (p.next && before && p.next>=before)
      || !Array.isArray(p.methods) || p.methods.length>16 || !p.methods.every(t=>
        t && Object.keys(t).length===6 && uuid(t.turn) && uuid(t.source) && t.source!==room && digest(t.seal) &&
        positive(t.at) && positive(t.number) && text(t.method) && Array.from(t.method).length<=160)
      || new Set(p.methods.map(t=>t.turn)).size!==p.methods.length)
    throw Error("暂时无法核对可用做法。");
  return p;
}
export function methodReference(chosen:Method,page:Methods):LessonReference {
  const current=page.methods.find(r=>r.turn===chosen.turn && r.source===chosen.source);
  if (!current || current.method!==chosen.method || current.seal!==chosen.seal)
    throw Error("这版做法已经变化，请重新选择。");
  return {source:current.source,turn:current.turn,actor:page.actor,seal:current.seal};
}
