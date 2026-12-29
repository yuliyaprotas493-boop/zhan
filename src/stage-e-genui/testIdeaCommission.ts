/** Exercise the V9 client with recorded shapes only. Installed browser trials are separate. */
import { shelfSession, type CommissionSource } from "./projectShelf.ts";
import type { stageERequest } from "./stageEClient.ts";

function check(ok:unknown): asserts ok {
  if (!ok) throw new Error("选择项和交办范围不一致。");
}
async function rejected(task:Promise<unknown>) {
  try { await task; } catch { return; }
  throw new Error("需要重新核对。");
}
const session="a".repeat(32), topicId="d-"+"b".repeat(24), id="c".repeat(64), preview="d".repeat(64);
const source: CommissionSource={topicId, revision:2, text:"把「个人资料」改成「个人数据目录」。"};
const plan={before:"个人资料",after:"个人数据目录",matches:{"开始.md":1}};
const item={id,title:"启动手册",sources:2,orders:2,remaining:1,assigned:false};
const engineer={member:"local-text-editor",family:"rust-text-edit-v1",public_key:"01".repeat(32),
  instance:"engineer-72cd6e8422c407fb6d098690f1130b7d"};
const reviewer={member:"local-text-auditor",family:"python-text-check-v1",public_key:"02".repeat(32),
  instance:"reviewer-75877bb41d393b5fb8455ce60ecd8dda"};
const project={id,preview,title:item.title,orders:2,remaining:1,engineer,reviewer,
  files:["开始.md","附录.md"].map(path=>({path,size:1100,sha256:"7".repeat(64)}))};
const headers={mode:"personal",session,followUps:true,commission:true};
const calls:{op:string;body:unknown}[]=[],pages:string[]=[];
let problem:Record<string,unknown>={}, available=true;
const request:typeof stageERequest=async (url,_,body)=>{
  const [,op]=url.split("/project-shelf/commissions/");
  check(op && body && !JSON.stringify(body).includes("个人资料"));
  calls.push({op,body});
  switch(op) {
    case "projects":
      return {status:200,body:structuredClone({items:[item,
        {...item,id:"e".repeat(64),title:"已交办",assigned:true},
        {...item,id:"f".repeat(64),title:"已用完",remaining:0}],blocked:0})};
    case "preview":
      return {status:200,body:structuredClone({...source,project,textPlan:plan,...problem})};
    case "open":
      if (!available) return {status:null,body:null};
      return {status:200,body:{launch:"http://127.0.0.1:54362/stage-e-genui.html#launch="+"L".repeat(43)}};
    default: throw new Error("不应请求其他业务入口。");
  }
};
const bind=shelfSession(()=>"now",request,link=>pages.push(link));
check(!bind({...headers,followUps:undefined},true));
check(!bind(headers,false));
const desk=bind(headers,true);
check(desk?.mode==="personal" && desk.commission);
const api=desk.commission;
const [choice,assigned,spent]=(await api.list(source)).items;
check(Object.isFrozen(choice) && calls.length===1 && calls[0].op==="projects");
for (const target of [assigned,spent,{...choice}]) await rejected(api.preview(source,target));
await rejected(api.preview({...source,revision:3},choice));
await rejected(api.preview({...source,text:"别的原话"},choice));
check(calls.length===1);
for (const invalid of [{text:"其他原话"},{revision:1},{topicId:"d-"+"0".repeat(24)},
  {project:{...project,remaining:2}},{project:{...project,id:assigned.id}},
  {textPlan:{...plan,matches:{"附录.md":0}}},{textPlan:{...plan,after:"另一句话"}},
  {textPlan:{...plan,matches:{"未知.md":1}}},{textPlan:{...plan,matches:{"开始.md":4097}}}]) {
  problem=invalid;
  await rejected(api.preview(source,choice));
}
problem={};
const initial=await api.preview(source,choice);
check(Object.isFrozen(initial) && Object.isFrozen(initial.textPlan.matches));
await rejected(api.give({...initial}));
check(!calls.some(x=>x.op==="open"));
available=false;
await rejected(api.give(initial));
await rejected(api.give(initial));
check(calls.filter(x=>x.op==="open").length===1 && pages.length===0);
const old=await api.preview(source,choice);
const replacement=bind({...headers,session:"f".repeat(32)},true);
check(replacement?.mode==="personal" && replacement.commission);
const fresh=replacement.commission;
await rejected(api.give(old));
await rejected(fresh.give(old));
await rejected(fresh.preview(source,choice));
available=true;
const [selected]=(await fresh.list(source)).items;
const checked=await fresh.preview(source,selected);
const results=await Promise.allSettled([fresh.give(checked),fresh.give(checked)]);
check(results.filter(r=>r.status==="fulfilled").length===1 && Number(pages.length)===1);
const sent=calls.filter(c=>c.op==="open");
check(sent.length===2 && JSON.stringify(sent.at(-1)?.body)===JSON.stringify({
  session:"f".repeat(32),topicId,revision:2,id,preview}));
console.log("PASS 只交办本次明确选中的想法和范围，旧会话、无余额、改包、重复或未知响应后不可重发。");
