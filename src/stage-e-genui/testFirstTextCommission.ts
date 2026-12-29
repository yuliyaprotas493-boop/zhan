/** Client contracts for first-use text projects. No signing, worker, or publication here. */
import {shelfSession, type NewProject, type ProjectForm} from "./projectShelf.ts";
import type {stageERequest} from "./stageEClient.ts";

function check(value:unknown): asserts value {
  if (!value) throw new Error("首次交办范围或原话不一致");
}
async function denied(p:Promise<unknown>,message?:string) {
  try { await p; } catch(e) {
    if (message) check(e instanceof Error && e.message === message);
    return;
  }
  throw new Error("不应接受这个交办请求");
}

const engineer={member:"local-text-editor",family:"rust-text-edit-v1",public_key:"01".repeat(32),
  instance:"engineer-72cd6e8422c407fb6d098690f1130b7d"};
const reviewer={member:"local-text-auditor",family:"python-text-check-v1",public_key:"02".repeat(32),
  instance:"reviewer-75877bb41d393b5fb8455ce60ecd8dda"};
const session="a".repeat(32),topicId="d-"+"b".repeat(24),id="c".repeat(64),preview="d".repeat(64);
const note={topicId,revision:3,text:"把“个人资料”改成“个人数据目录”。"};
const plan={before:"个人资料",after:"个人数据目录",matches:{"入门.md":1}};
const headers={mode:"personal",session,followUps:true,commission:true};
const readme=new File(["个人资料\n"],"入门.md"), annex=new File(["原件\n"],"附录.txt");
const input:NewProject={title:"阅读说明",orders:1,localText:true,sources:[readme,annex]};
let issue:Record<string,unknown>={},scopeIssue="",offline=false,alterPeople=false;
const pages:string[]=[],ops:string[]=[];
let checked="";
const request:typeof stageERequest=async (url,_,raw)=>{
  const op=url.split("/project-shelf/")[1];
  check(raw && typeof raw==="object" && !!op && !JSON.stringify(raw).includes(note.text));
  const body=raw as {session:string;topicId:string;revision:number;form:ProjectForm;contents:string[];preview?:string};
  ops.push(op);
  const keys=Object.keys(body).sort().join(" ");
  check(session===body.session);
  if (op==="programs") {
    check(keys==="session");
    return {status:200,body:structuredClone({engineer,reviewer:alterPeople ? engineer : reviewer})};
  }
  check(body.topicId===note.topicId && body.revision===note.revision);
  const {form,contents}=body;
  check(form.files.length===2 && contents.length===2 && form.orders===1 &&
    JSON.stringify(form.engineer)===JSON.stringify(engineer) && JSON.stringify(form.reviewer)===JSON.stringify(reviewer));
  const source=new TextDecoder().decode(Uint8Array.from(atob(contents[0]),s=>s.charCodeAt(0)));
  check(source==="个人资料\n");
  if (op==="commissions/prepare") {
    check(keys==="contents form revision session topicId");
    checked=JSON.stringify({form,contents});
    if (scopeIssue) return {status:409,body:{textScope:true,error:scopeIssue}};
    const project={...form,id,preview,remaining:1};
    return {status:200,body:structuredClone({...note,project,creating:true,textPlan:plan,...issue})};
  }
  check(op==="commissions/create" && keys==="contents form preview revision session topicId" &&
    body.preview===preview && checked===JSON.stringify({form,contents}));
  return offline ? {status:null,body:null} :
    {status:200,body:{launch:"http://127.0.0.1:51902/stage-e-genui.html#launch="+"x".repeat(43)}};
};
const bind=shelfSession(()=>"active",request,url=>pages.push(url));
function start() {
  const view=bind(headers,true);
  if (view?.mode!=="personal" || !view.commission?.prepare) throw new Error();
  return {prepare:view.commission.prepare,give:view.commission.give};
}
const {prepare,give}=start();
const stop=new AbortController();
stop.abort();
await denied(prepare(note,input,stop.signal));
await denied(prepare({...note,target:"engineering"},input));
await denied(prepare(note,{...input,sources:[readme,readme]}));
await denied(prepare(note,{...input,sources:[new File(["print(1)"],"源码.py")]}));
await denied(prepare(note,{...input,sources:[new File([new Uint8Array(2097153)],"过大.md")]}));
check(!ops.length);
alterPeople=true;
await denied(prepare(note,input));
check(ops.join(",")==="programs");
alterPeople=false;
scopeIssue="所选文件中没有找到原词。";
await denied(prepare(note,input),scopeIssue);
scopeIssue="";
for (const wrong of [{revision:1},{text:"另一个要求"},{creating:false},{creating:undefined},
    {receivePreview:preview},{textPlan:{...plan,before:"资料"}},{textPlan:{...plan,after:"数据目录"}},
    {textPlan:{...plan,matches:{"不相关.txt":1}}},{textPlan:{...plan,matches:{"入门.md":4097}}}]) {
  issue=wrong;
  await denied(prepare(note,input));
}
issue={};
const pending=await prepare(note,input);
check(pending.creating && Object.isFrozen(pending) && Object.isFrozen(pending.textPlan.matches));
await denied(give({...pending}));
// A file with no hits is part of the consent too. Keep path and byte count unchanged.
const drifting=new File(["原件\n"],"附录.txt");
const drift=await prepare(note,{...input,sources:[readme,drifting]});
drifting.arrayBuffer=()=>new Blob(["变更\n"]).arrayBuffer();
await denied(give(drift));
await denied(give(drift));
check(!ops.includes("commissions/create"));
offline=true;
await denied(give(pending));
await denied(give(pending));
function sent() { return ops.filter(op=>op==="commissions/create").length; }
check(sent()===1 && !pages.length);
offline=false;
const stale=await prepare(note,input);
bind({...headers,session:"0".repeat(32)},true);
await denied(give(stale));
const fresh=start();
const live=await fresh.prepare(note,input);
await denied(fresh.give(stale));
await fresh.give(live);
await denied(fresh.give(live));
check(sent()===2 && pages.slice().length===1);
console.log("首次文字交办已核对原话、全清单、程序身份、取消、换件、断线和重复确认。");
