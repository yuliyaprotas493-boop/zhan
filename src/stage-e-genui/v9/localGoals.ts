export const assignments={
  budget:{label:"核算预算",seat:"hu.1",author:"户部"},
  plan:{label:"行动计划",seat:"zhongshu.1",author:"中书"},
  document:{label:"撰写文稿",seat:"li_ritual.1",author:"礼部"},
  risk_report:{label:"风险分析",seat:"xing.1",author:"刑部"},
} as const;
export type Kind=keyof typeof assignments;
export function suggestKind(text:string):Kind {
  if (/风险|隐患|预案|避险/.test(text)) return "risk_report";
  if (/文稿|写.{0,8}(信|词|邀请|稿|公告|通知|文章)|润色|文案/.test(text)) return "document";
  if (/预算|费用|核算|单价|算[一算]|结余|支出|超支/.test(text)) return "budget";
  return "plan";
}
type ModelPair={author:string|null;review:string|null};
type Share={calls:number;measured:number;prompt:number;completion:number};
type Meter={timeout?:true;roles?:{author:Share;review:Share};calls:number;completed:number;measured:number;prompt:number;completion:number;phase:"checking"|"author"|"review"|"repair"};
type Verdict={decision:"approve"|"conditional"|"reject";method:string;reviewer:string;revision:number;evidenceDigest:string;outputDigest:string;reason?:string};
type Proof={snapshot:string;expired:boolean;text?:string;ownerVerified?:boolean;step:{revision:number;action:Kind;seat:string;state:string;repairs:number;outputDigest?:string;review?:Verdict;returns?:Verdict[]}};
type Assigned={id:string;name:string};
export type MethodReview={
  state:"running"|"interrupted"|"applied"|"rejected";role:"xingbu"|"menxia";reviewer:string;model:string;
  trigger?:"atAcceptance"|"afterAcceptance";
  started:number;maxCalls:1;sameFamily:true;source:string;proposal:string;serial:number;ended?:number;
  prompt?:number;completion?:number;reason?:string;quote?:string;evidence?:string;memory?:string;adopted?:boolean;
  assessments?:Array<{state:string;via?:"manual"|"default";matched?:boolean;source?:string}>;
};
export type PrivateMethod={learning?:MethodReview;learnSeal?:string;learnRole?:"xingbu"|"menxia";learnModel?:string;source:string;author:string;kind:Kind;text:string;withdrawn:number|null;selected:number;accepted:number;formal:false;preferred:boolean;choiceSeal?:string;seal?:string;withdrawSeal?:string;proposalId?:string;proposalSeal?:string;proposalUnverified?:boolean};
export type LocalOrder={
  learnOffer?:{text:string;seal:string;role:"xingbu"|"menxia";model:string;maxCalls:1};
  retireSeal?:string;team?:{author:Assigned;review:Assigned};method?:PrivateMethod;origin?:string;formatMatched?:boolean;
  id:string;at:number;kind:Kind;text:string;state:"running"|"ready"|"blocked"|"stopped"|"interrupted"|"accepted"|"checking";
  accepted:number|null;models:ModelPair;seal?:string;maxCalls:number;meter?:Meter;proof?:Proof;decision?:string|null;repairs?:number;
};
export type OrderTarget={kind:Kind;member:string;name:string};
export type GoalPage={retired?:string;memory?:{lines:number;records:number;entries:Array<{source:string;references:number}>};memoryUnavailable?:boolean;assignment?:OrderTarget;preferences?:Partial<Record<Kind,string>>;resetSeals?:Partial<Record<Kind,string>>;revision:string;enabled:boolean;models:ModelPair;rows:LocalOrder[];more:boolean;item?:LocalOrder};
export type GoalReader=(body?:unknown)=>Promise<unknown>;

export function summary(row:LocalOrder){
  if(row.state==="running"){
    if(!row.seal)return "已要求停止，正在核对";
    if(row.meter?.phase==="review")return row.meter.calls>2?"门下复审中":"门下独审中";
    if(row.meter?.phase==="author")return assignments[row.kind].author+"正在起草";
    if(row.meter?.phase==="repair")return "退回修改中";
    return "正在核对模型与授权";
  }
  if(row.state==="ready"&&row.proof?.expired)return "已过签收期限";
  if(row.state==="accepted"&&!row.proof?.ownerVerified)return "登记为已签收";
  return {ready:"待你签收",blocked:"未能交付",checking:"签收结果待核对",stopped:"已停止",interrupted:"办理中断",accepted:"已签收"}[row.state];
}
const id=(v:unknown)=>typeof v==="string"&&/^[a-f0-9]{8}-[a-f0-9]{4}-4[a-f0-9]{3}-[89ab][a-f0-9]{3}-[a-f0-9]{12}$/.test(v);
const digest=(v:unknown)=>typeof v==="string"&&/^[a-f0-9]{64}$/.test(v);
const count=(v:number)=>Number.isSafeInteger(v)&&v>=0;
const pair=(p:ModelPair)=>p&&[p.author,p.review].every(v=>v===null||typeof v==="string"&&v.length>0&&v.length<=80);
function check(ok:unknown):asserts ok {
  if(!ok)throw Error("无法核对本机任务记录，请刷新进度。");
}
export async function checksum(text:string){
  const bytes=new TextEncoder().encode(text);
  return Array.from(new Uint8Array(await crypto.subtle.digest("SHA-256",bytes)),v=>v.toString(16).padStart(2,"0")).join("");
}
async function validate(r:LocalOrder,detail:boolean){
  check(r&&id(r.id)&&Object.hasOwn(assignments,r.kind)&&count(r.at)&&r.at>0&&r.maxCalls===4&&
    typeof r.text==="string"&&r.text.trim()&&[...r.text].length<=1200&&pair(r.models)&&r.models.author&&r.models.review&&r.models.author!==r.models.review&&
    ["running","ready","accepted","checking","stopped","interrupted","blocked"].includes(r.state)&&
    (r.state==="accepted"?r.accepted!==null&&count(r.accepted)&&r.accepted>=r.at:r.accepted===null));
  if(r.seal!==undefined)check(digest(r.seal)&&(r.state==="running"||detail&&["ready","checking"].includes(r.state)));
  const assigned=(v:Assigned)=>/^mem_[0-9a-f]{24}$/.test(v?.id)&&typeof v.name==="string"&&v.name.length>0&&v.name.length<=100;
  if(r.team)check(assigned(r.team.author)&&assigned(r.team.review)&&r.team.author.id!==r.team.review.id);
  if(r.retireSeal!==undefined)check(!detail&&r.state==="accepted"&&r.team&&digest(r.retireSeal));
  if(r.origin)check(id(r.origin)&&r.origin!==r.id&&r.team);
  if(r.formatMatched!==undefined)check(detail&&typeof r.formatMatched==="boolean"&&r.origin&&
    r.proof?.text&&(r.state==="ready"||r.state==="accepted"));
  if(r.learnOffer!==undefined){
    const offer=r.learnOffer;
    check(detail&&r.state==="ready"&&r.team&&r.seal&&r.proof?.text&&!r.proof.expired&&offer&&
      Object.keys(offer).sort().join()==="maxCalls,model,role,seal,text"&&digest(offer.seal)&&offer.seal!==r.seal&&
      offer.maxCalls===1&&offer.role===(r.kind==="risk_report"?"menxia":"xingbu")&&
      typeof offer.text==="string"&&offer.text.trim()&&offer.text.length<=120&&
      typeof offer.model==="string"&&offer.model.trim()&&offer.model.length<=100&&offer.model!==r.models.author);
  }
  if(r.method){
    const g=r.method;
    const review=g.learning;
    const role=g.kind==="risk_report"?"menxia":"xingbu";
    if(g.learnSeal!==undefined)check(!g.withdrawn&&g.proposalSeal&&digest(g.learnSeal)&&g.learnRole===role&&
      typeof g.learnModel==="string"&&g.learnModel.length>0&&g.learnModel!==r.models.author&&
      (!review||review.state==="interrupted"));
    if(review!==undefined){
      const v=review;
      check(v&&v.role===role&&g.proposalId&&v.proposal===g.proposalId&&v.source===r.proof?.snapshot&&
        /^mem_[0-9a-f]{24}$/.test(v.reviewer)&&v.reviewer!==g.author&&v.sameFamily===true&&v.maxCalls===1&&
        (v.trigger===undefined||v.trigger==="atAcceptance"||v.trigger==="afterAcceptance")&&
        count(v.serial)&&v.serial>0&&count(v.started)&&v.started>=r.accepted!&&
        typeof v.model==="string"&&v.model.length>0&&v.model!==r.models.author&&
        ["running","interrupted","applied","rejected"].includes(v.state));
      if(v.state!=="running")check(count(v.ended)&&v.ended!>=v.started);
      if(v.state==="applied"||v.state==="rejected")check(count(v.prompt)&&v.prompt!>0&&count(v.completion)&&v.completion!>0&&
        digest(v.evidence)&&typeof v.reason==="string"&&v.reason.trim()&&typeof v.quote==="string"&&v.quote.trim());
      if(v.state==="applied")check(r.proof?.text?.includes(v.quote!)&&typeof v.memory==="string"&&
        v.memory.includes(g.text)&&v.memory.includes("learning-candidate:"+g.proposalId)&&
        v.memory.split("\n").length<=201&&typeof v.adopted==="boolean"&&Array.isArray(v.assessments)&&
        v.assessments.length<=5&&v.assessments.every(x=>x&&typeof x.state==="string"&&
        (x.matched===undefined||((x.via==="manual"||x.via==="default")&&digest(x.source)&&typeof x.matched==="boolean"&&["ready","accepted"].includes(x.state)))));
      else check(!v.adopted&&!v.memory&&!v.assessments);
    }
    if(g.proposalSeal!==undefined)check(g.withdrawn===null&&digest(g.proposalSeal));
    if(g.proposalId!==undefined)check(typeof g.proposalId==="string"&&g.proposalSeal&&!g.proposalUnverified&&/^cand-[0-9a-f]{12}$/.test(g.proposalId));
    if(g.proposalUnverified!==undefined)check(g.proposalUnverified===true&&!g.proposalSeal&&!g.proposalId);
    check(detail&&r.state==="accepted"&&r.proof?.ownerVerified===true&&g.source===r.id&&r.team&&g.author===r.team.author.id&&
      r.kind===g.kind&&g.formal===false&&typeof g.text==="string"&&g.text.length<=120&&g.text.trim()&&
      count(g.selected)&&count(g.accepted)&&g.selected>=g.accepted&&
      typeof g.preferred==="boolean"&&
      (g.withdrawn===null?digest(g.seal)&&digest(g.withdrawSeal)&&digest(g.choiceSeal):
        count(g.withdrawn)&&g.withdrawn>0&&!g.seal&&!g.withdrawSeal&&!g.preferred&&!g.choiceSeal));
  }
  const m=r.meter;
  if(detail||r.state==="running")check(m);
  if(m)check([m.calls,m.measured,m.completed,m.prompt,m.completion].every(count)&&m.calls<=4&&m.completed<=m.measured&&m.measured<=m.calls&&
    ["checking","author","review","repair"].includes(m.phase));
  if(m?.roles){
    const {author:a,review:b}=m.roles;
    for(const key of ["calls","measured","prompt","completion"] as const)
      check(a&&b&&count(a[key])&&count(b[key])&&a[key]+b[key]===m[key]);
    check(a.measured<=a.calls&&b.measured<=b.calls);
  }
  if(!detail){check(!r.proof);return}
  const p=r.proof;
  if(["ready","accepted","checking"].includes(r.state))check(p?.text);
  if(!p)return;
  const step=p.step;
  check(digest(p.snapshot)&&typeof p.expired==="boolean"&&step&&step.action===r.kind&&step.seat===assignments[r.kind].seat&&
    count(step.revision)&&step.repairs===r.repairs&&[0,1].includes(step.repairs));
  for(const v of step.returns??[])check(v.reviewer==="menxia.1"&&v.method==="model"&&["reject","conditional"].includes(v.decision)
    &&count(v.revision)&&v.revision<=step.revision&&digest(v.outputDigest)&&digest(v.evidenceDigest)&&(v.reason===undefined||typeof v.reason==="string"));
  if(p.text!==undefined){
    const rev=step.review;
    check(typeof p.text==="string"&&p.text.trim()&&p.text.length<=65536&&step.state==="accepted"&&rev&&rev.decision==="approve"&&
      rev.method==="model"&&rev.reviewer==="menxia.1"&&rev.revision===step.revision&&digest(rev.evidenceDigest)&&
      step.outputDigest===rev.outputDigest&&await checksum(p.text)===step.outputDigest&&
      m&&m.completed===m.calls&&m.calls===2*(1+step.repairs)&&r.decision==="approve"&&
      (p.ownerVerified===true)===(r.state==="accepted")&&!(p.expired&&r.state==="ready"&&r.seal));
  }
}
export async function validated(value:unknown,key?:string):Promise<GoalPage>{
  const v=value as GoalPage&{version:number;liveDispatch:boolean;actionAllowed:boolean};
  check(v?.version===1&&v.liveDispatch===false&&v.actionAllowed===false&&id(v.revision)&&typeof v.enabled==="boolean"&&
    pair(v.models)&&(!v.enabled||v.models.author&&v.models.review&&v.models.author!==v.models.review)&&
    typeof v.more==="boolean"&&Array.isArray(v.rows)&&v.rows.length<=20&&new Set(v.rows.map(r=>r.id)).size===v.rows.length);
  if(v.assignment!==undefined)check(v.enabled&&v.assignment&&Object.hasOwn(assignments,v.assignment.kind)&&
    /^mem_[0-9a-f]{24}$/.test(v.assignment.member)&&typeof v.assignment.name==="string"&&
    v.assignment.name.trim()&&v.assignment.name.length<=100);
  if(v.retired!==undefined)check(id(v.retired)&&!key&&!v.rows.some(r=>r.id===v.retired&&r.retireSeal));
  if(v.memoryUnavailable!==undefined)check(v.memoryUnavailable===true);
  if(v.memory!==undefined)check(v.memory&&count(v.memory.lines)&&v.memory.lines>0&&v.memory.lines<=200&&
    count(v.memory.records)&&Array.isArray(v.memory.entries)&&v.memory.entries.every(e=>id(e.source)&&count(e.references)&&e.references>0)&&
    v.memory.entries.reduce((n,e)=>n+e.references,0)===v.memory.records);
  if(v.preferences!==undefined)check(v.preferences&&typeof v.preferences==="object"&&!Array.isArray(v.preferences)&&
    Object.entries(v.preferences).every(([kind,source])=>Object.hasOwn(assignments,kind)&&id(source)));
  if(v.resetSeals!==undefined)check(v.preferences&&v.resetSeals&&typeof v.resetSeals==="object"&&!Array.isArray(v.resetSeals)&&
    Object.entries(v.resetSeals).every(([kind,seal])=>Object.hasOwn(v.preferences!,kind)&&digest(seal))&&
    Object.keys(v.preferences).length===Object.keys(v.resetSeals).length);
  for(const r of v.rows)await validate(r,false);
  if(key!==undefined){
    check(v.item&&v.item.id===key);
    await validate(v.item,true);
    const same=v.rows.find(r=>r.id===key);
    if(same)check(same.text===v.item.text&&same.kind===v.item.kind&&same.at===v.item.at&&same.state===v.item.state&&
      same.accepted===v.item.accepted&&same.origin===v.item.origin&&same.team?.author.id===v.item.team?.author.id&&
      same.team?.review.id===v.item.team?.review.id&&same.models.author===v.item.models.author&&same.models.review===v.item.models.review);
  }else check(!v.item);
  return v;
}
