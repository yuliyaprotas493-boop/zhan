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
type ReturnRecord = {claimRevision:number;revision:number;outputDigest:string;evidenceDigest:string;
  reviewer:"menxia.1";decision:"reject"|"conditional";method:"model"|"operator";reason?:string};
type Step = {seat:keyof typeof seats;action:keyof typeof actions;state:keyof typeof states;revision:number;
  returns?:ReturnRecord[];
  delivery?:{deliveryId:string;patchSha256:string;baseCommit:string;revision:number;outputDigest:string;
    filesVerified:number;phase:keyof typeof treePhases};
  depends:number[];repairs:number;outputDigest?:string;review?:{method:"model"|"operator";reviewer:string;
    decision:string;outputDigest:string;revision:number;evidenceDigest:string}};
type FileInfo = {arithmetic?:string[];kind:keyof typeof types;step:number;revision:number;size:number;sha256:string;outputDigest:string};
export type RecordView = Envelope & {connected:true;mode?:"copy";snapshot:string;source:string;at:number;expires:number;phase:keyof typeof phases;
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
  check((v.mode===undefined || v.mode==="copy" && digest(v.source)) &&
    digest(v.snapshot) && count(v.at) && count(v.expires) && v.at<=Date.now() && Date.now()<v.expires &&
    count(v.planRevision) && v.planRevision>0 && count(v.dispatchCount) && Object.hasOwn(phases,v.phase) &&
    Array.isArray(v.steps) && v.steps.length && v.steps.length<=256 && Array.isArray(v.files) && v.files.length<=16 &&
    (!v.files.length || digest(v.source)));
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
    if (s.returns!==undefined) {
      check(Array.isArray(s.returns) && s.returns.length && s.returns.length<=4 && s.repairs<=3);
      let last=0;
      for (const item of s.returns) {
        check(item && count(item.claimRevision) && count(item.revision) && last<item.claimRevision &&
          item.claimRevision<item.revision && item.revision<=s.revision &&
          digest(item.outputDigest) && digest(item.evidenceDigest) && item.reviewer==="menxia.1" &&
          (item.method==="operator" || item.method==="model") &&
          (item.decision==="reject" || item.decision==="conditional" && item.method==="model") &&
          (item.reason===undefined || typeof item.reason==="string" && !!item.reason.trim() &&
            item.reason.length<=1200));
        last=item.revision;
      }
      const current=last===s.revision;
      check(s.returns.length===s.repairs+Number(current) && (!current || ["paused","review_rejected"].includes(s.state)) &&
        (s.state!=="review_rejected" || current));
    }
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
    if(f.arithmetic!==undefined) check(["md","markdown","txt"].includes(f.kind) && f.size<=65536 &&
      Array.isArray(f.arithmetic) && f.arithmetic.length>0 && f.arithmetic.length<=3 &&
      f.arithmetic.every(issue=>typeof issue==="string" && issue.length>0 && issue.length<=260));
    check(count(f.step) && step?.review && f.outputDigest===step.outputDigest && step.revision===f.revision &&
      Object.hasOwn(types,f.kind) && digest(f.sha256) && count(f.size) && f.size>0 && f.size<=8*1024*1024);
  }
  return v;
}

type Reply = Envelope & FileInfo & {snapshot:string;file:number};
function checkReply(v:Reply, snapshot:string, index:number, expected:FileInfo) {
  check(v?.version===1 && v.actionAllowed===false && v.connected===true && v.snapshot===snapshot && v.file===index &&
    v.step===expected.step && v.revision===expected.revision && v.outputDigest===expected.outputDigest &&
    v.sha256===expected.sha256 && v.size===expected.size && v.kind===expected.kind);
}
function decode(text:string,size:number) {
  check(typeof text==="string" && text.length===4*Math.ceil(size/3));
  const binary=atob(text);
  check(binary.length===size && btoa(binary)===text);
  const bytes=new Uint8Array(binary.length);
  for (let i=0;i<binary.length;i++) bytes[i]=binary.charCodeAt(i);
  return bytes;
}
async function verify(bytes:Uint8Array<ArrayBuffer>,expected:string) {
  const hash=await crypto.subtle.digest("SHA-256",bytes);
  check(Array.from(new Uint8Array(hash),x=>x.toString(16).padStart(2,"0")).join("")===expected);
}
export type Attachment={content:string|Blob;original:Blob};
async function preview(bytes:Uint8Array<ArrayBuffer>,expected:FileInfo):Promise<Attachment> {
  await verify(bytes,expected.sha256);
  const type=types[expected.kind];
  // Preserve original UTF-8 BOM and line endings for downloading, independently of display.
  const original=new Blob([bytes],{type});
  if (type==="text/plain") return {content:new TextDecoder("utf-8",{fatal:true}).decode(bytes),original};
  const prefix=type==="image/png" ? "\x89PNG\r\n\x1a\n" : type==="image/jpeg" ? "\xff\xd8\xff" : "%PDF-";
  check(String.fromCharCode(...bytes.subarray(0,prefix.length))===prefix);
  return {content:original,original};
}

export async function verifyFile(value:unknown, snapshot:string, index:number, expected:FileInfo) {
  const v=value as Reply & {base64:string};
  checkReply(v,snapshot,index,expected);
  return preview(decode(v.base64,v.size),expected);
}

export const copyName="orca-evidence.json", copyLimit=16*1024*1024;
export class CopyError extends Error {}
type Reader=(body:unknown)=>Promise<unknown>;

export async function copyBody(file:File,snapshot:string,signal:AbortSignal) {
  if (file.name!==copyName || !file.size || file.size>copyLimit)
    throw new CopyError("请选择原版导出的 orca-evidence.json，文件不能超过 16 MiB。");
  if (!digest(snapshot)) throw new CopyError("请输入导出时单独保存的 64 位 SHA-256。");
  const bytes=new Uint8Array(await file.arrayBuffer());
  check(bytes.length===file.size && !signal.aborted);
  try { await verify(bytes,snapshot); }
  catch { throw new CopyError("文件与导出摘要不一致，请核对文件和摘要。"); }
  check(!signal.aborted);
  const blocks=[];
  const span=3*8192;
  for (let i=0;i<bytes.length;i+=span)
    blocks.push(btoa(String.fromCharCode(...bytes.subarray(i,i+span))));
  return {op:"inspect",name:copyName,size:file.size,snapshot,data:blocks.join("")};
}

export async function inspectCopy(read:Reader,file:File,snapshot:string,signal:AbortSignal) {
  const body=await copyBody(file,snapshot,signal);
  check(!signal.aborted);
  const data=parseEvidence(await read(body));
  check(!signal.aborted && data.connected && data.mode==="copy" && data.snapshot===snapshot);
  return data;
}

export async function readCopyFile(read:Reader,file:File,data:RecordView,index:number,signal:AbortSignal) {
  const {snapshot,source,expires}=data;
  const expected=data.files[index];
  const live=()=>check(!signal.aborted && Date.now()<expires);
  live();
  check(data.mode==="copy" && digest(source) && expected);
  const body=await copyBody(file,snapshot,signal);
  live();
  const value=await read({...body,source,file:index,sha256:expected.sha256}) as Reply & {mode:string;source:string};
  live();
  check(value?.mode==="copy" && value.source===source);
  const result=await verifyFile(value,snapshot,index,expected);
  live();
  return result;
}

export function downloadAttachment(file:Blob,info:FileInfo,index:number) {
  const url=URL.createObjectURL(file);
  try {
    const link=document.createElement("a");
    link.href=url;
    link.download="步骤"+(info.step+1)+"-第"+info.revision+"版-附件"+(index+1)+"."+info.kind;
    link.click();
  } finally { window.setTimeout(()=>URL.revokeObjectURL(url),30000); }
}

const chunk=48*1024, batch=16;
type Part = {offset:number;next:number|null;sha256:string;base64:string};
export async function readFileParts(read:(body:unknown)=>Promise<unknown>, data:Pick<RecordView,"source"|"snapshot"|"expires">,
  index:number, expected:FileInfo, signal:AbortSignal, progress:(bytes:number)=>void) {
  const {snapshot,source,expires}=data;
  const {sha256,size}=expected;
  const live=()=>check(!signal.aborted && Date.now()<expires);
  check(digest(snapshot) && digest(source) && count(size) && size>0 && size<=8*1024*1024);
  const bytes=new Uint8Array(size);
  let offset=0;
  while (offset<size) {
    live();
    const reply=await read({snapshot,source,file:index,sha256,offset}) as Reply & {source:string;parts:Part[]};
    live();
    checkReply(reply,snapshot,index,expected);
    check(reply.source===source && Array.isArray(reply.parts) &&
      reply.parts.length===Math.min(batch,Math.ceil((size-offset)/chunk)));
    for (const part of reply.parts) {
      const end=Math.min(size,offset+chunk);
      check(part.offset===offset && part.next===(end<size ? end : null) && digest(part.sha256));
      const content=decode(part.base64,end-offset);
      await verify(content,part.sha256);
      live();
      bytes.set(content,offset);
      offset=end;
    }
    progress(offset);
  }
  const result=await preview(bytes,expected);
  live();
  return result;
}
