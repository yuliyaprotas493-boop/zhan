export const phases = {ready:"可以继续",waiting:"等待处理",blocked:"暂时受阻",
  waiting_user_acceptance:"等待本人验收",user_accepted:"本人已验收",completed:"已结束"};
export const seats = {"muse.1":"Muse","prince.1":"太子","zhongshu.1":"中书一席","zhongshu.2":"中书二席",
  "shangshu.1":"尚书","li_personnel.1":"吏部","hu.1":"户部","li_ritual.1":"礼部","bing.1":"兵部一席",
  "bing.2":"兵部二席","xing.1":"刑部","gong.1":"工部一席","gong.2":"工部二席"};
export const actions = {strategy:"策略",communicate:"沟通",plan:"规划",decompose:"拆分",patrol:"巡检",
  skills:"技能",budget:"预算",document:"文稿",research:"研究",risk_report:"风险报告",operations_report:"运维报告"};
export const states = {ready:"待执行",ready_finalize:"待收尾",ready_recover:"待恢复",paused:"已暂停",failed:"失败",
  cancelled:"已取消",review_required:"待独审",review_rejected:"未通过",reconciliation_required:"待核对",
  approval_or_ancestor:"等待批准或前置步骤",accepted:"已通过独审",waiting:"等待处理"};
export const treePhases = {absent:"未见工作树登记",creating:"创建尚未完成",candidate:"已登记候选工作树",
  changed:"检测到候选文件或目录变动，请保留并核对",cleanup:"回收尚未完成"};
const types = {png:"image/png",jpg:"image/jpeg",jpeg:"image/jpeg",pdf:"application/pdf",
  txt:"text/plain",md:"text/plain",markdown:"text/plain"};

type Envelope = {version:1;actionAllowed:false;connected:boolean};
type Step = {seat:keyof typeof seats;action:keyof typeof actions;state:keyof typeof states;revision:number;
  delivery?:{deliveryId:string;patchSha256:string;baseCommit:string;revision:number;outputDigest:string;
    filesVerified:number;phase:keyof typeof treePhases};
  depends:number[];repairs:number;outputDigest?:string;review?:{method:"model"|"operator";reviewer:string;
    decision:string;outputDigest:string;revision:number;evidenceDigest:string}};
type FileInfo = {kind:keyof typeof types;step:number;revision:number;size:number;sha256:string;outputDigest:string};
export type RecordView = Envelope & {connected:true;snapshot:string;at:number;expires:number;phase:keyof typeof phases;
  planRevision:number;dispatchCount:number;steps:Step[];files:FileInfo[]};
const count = (n:number)=>Number.isSafeInteger(n) && n>=0;
const digest = (s?:string)=>typeof s==="string" && /^[0-9a-f]{64}$/.test(s);
function check(ok:unknown):asserts ok {
  if (!ok) throw Error("记录与导出版本不符，未打开。");
}

export function parseEvidence(value:unknown) {
  const v=value as RecordView | (Envelope & {connected:false});
  check(v?.version===1 && v.actionAllowed===false && typeof v.connected==="boolean");
  if (!v.connected) return v;
  check(digest(v.snapshot) && count(v.at) && count(v.expires) && v.at<=Date.now() && Date.now()<v.expires &&
    count(v.planRevision) && v.planRevision>0 && count(v.dispatchCount) && Object.hasOwn(phases,v.phase) &&
    Array.isArray(v.steps) && v.steps.length && v.steps.length<=256 && Array.isArray(v.files) && v.files.length<=16);
  const receipts=new Set<string>();
  v.steps.forEach((s,i)=>{
    check(s && Object.hasOwn(seats,s.seat) && Object.hasOwn(actions,s.action) && Object.hasOwn(states,s.state) &&
      count(s.revision) && count(s.repairs) && Array.isArray(s.depends) &&
      s.depends.every(n=>count(n) && n!==i && n<v.steps.length));
    const r=s.review;
    if (s.state==="accepted") check(digest(s.outputDigest) && r && r.revision===s.revision && r.reviewer==="menxia.1" &&
      r.outputDigest===s.outputDigest && r.decision==="approve" && digest(r.evidenceDigest) &&
      (r.method==="model" || r.method==="operator"));
    else check(!r && ["ready","waiting","blocked"].includes(v.phase));
    const d=s.delivery;
    if (d) {
      check(r && d.outputDigest===s.outputDigest && d.revision===s.revision && digest(d.deliveryId) &&
        digest(d.patchSha256) && typeof d.baseCommit==="string" && /^(?:[0-9a-f]{40}|[0-9a-f]{64})$/.test(d.baseCommit) &&
        count(d.filesVerified) && d.filesVerified>=1 && d.filesVerified<=32 && !receipts.has(d.deliveryId) &&
        receipts.size<4 && Object.hasOwn(treePhases,d.phase));
      receipts.add(d.deliveryId);
    }
  });
  for (const f of v.files) {
    const step=v.steps[f.step];
    check(count(f.step) && step?.review && f.outputDigest===step.outputDigest && step.revision===f.revision &&
      Object.hasOwn(types,f.kind) && digest(f.sha256) && count(f.size) && f.size>0 && f.size<=8*1024*1024);
  }
  return v;
}

export async function verifyFile(value:unknown, snapshot:string, index:number, expected:FileInfo) {
  const v=value as Envelope & FileInfo & {snapshot:string;file:number;base64:string};
  check(v?.version===1 && v.actionAllowed===false && v.connected===true && v.snapshot===snapshot && v.file===index &&
    v.step===expected.step && v.revision===expected.revision && v.outputDigest===expected.outputDigest &&
    v.sha256===expected.sha256 && v.size===expected.size && v.kind===expected.kind &&
    typeof v.base64==="string" && v.base64.length===4*Math.ceil(v.size/3));
  const binary=atob(v.base64);
  check(binary.length===v.size);
  const bytes=new Uint8Array(binary.length);
  for (let i=0;i<binary.length;i++) bytes[i]=binary.charCodeAt(i);
  const hash=await crypto.subtle.digest("SHA-256",bytes);
  check(Array.from(new Uint8Array(hash),x=>x.toString(16).padStart(2,"0")).join("")===expected.sha256);
  const type=types[v.kind];
  if (type==="text/plain") return new TextDecoder("utf-8",{fatal:true}).decode(bytes);
  const prefix=type==="image/png" ? "\x89PNG\r\n\x1a\n" : type==="image/jpeg" ? "\xff\xd8\xff" : "%PDF-";
  check(binary.startsWith(prefix));
  return new Blob([bytes],{type});
}
