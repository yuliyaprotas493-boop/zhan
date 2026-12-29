/** Contract checks on synthetic inputs. The installed acceptance suite issues actual work orders. */
import {shelfSession, type CommissionSource, type NewProject, type ProjectForm} from "./projectShelf.ts";
import type {stageERequest} from "./stageEClient.ts";

function check(ok: unknown): asserts ok {
  if (!ok) throw new Error("受托工程的交办范围与核对结果不符。");
}
async function refused(action: Promise<unknown>) {
  try { await action; } catch { return; }
  throw new Error("没有拒绝失效的预览。");
}

const id="1".repeat(64), preview="2".repeat(64), session="3".repeat(32);
const grant={mode:"personal",session,followUps:true,commission:true,delegate:true};
const author={member:"author",family:"gpt",instance:"work",public_key:"5".repeat(64)};
const review={member:"reviewer",family:"team",instance:"test",public_key:"6".repeat(64)};
const source: CommissionSource={topicId:"d-"+"4".repeat(24), revision:5, text:"在成员名册里保留原有查找入口。",target:"engineering"};
const {topicId, revision, text}=source;
const entry={id,title:"绽的名册维护",orders:2,remaining:1,sources:1,assigned:false};
const form={title:entry.title,orders:2,engineer:author,reviewer:review,
  files:[{path:"title.ts",sha256:"7".repeat(64),size:13}]};
const input:NewProject={title:form.title,orders:2,sources:[new File(["const a = 1;"],"title.ts")],
  engineer:new File([JSON.stringify(author)],"public.json"),reviewer:new File([JSON.stringify(review)],"public.json")};
const writes:string[]=[], opened:string[]=[];
const receivePreview="a".repeat(64);
const operations:unknown[]=[];
let alteration:Record<string,unknown>={}, interrupted=true;
const request:typeof stageERequest=async(url,_,body)=>{
  const [,op]=url.split("/commissions/engineering/");
  check(op && body && !JSON.stringify(body).includes(text));
  const data=body as {form:ProjectForm;contents?:string[]};
  if (op!=="create") check(!("contents" in data));
  if (op==="projects") return {status:200,body:{items:[{...entry}],blocked:0}};
  if (op==="preview" || op==="prepare") {
    const creating=op==="prepare";
    const project={...(creating ? data.form : form),id,preview,remaining:creating ? 2:1};
    return {status:200,body:structuredClone({topicId,revision,text,project,creating,...alteration})};
  }
  check(op==="open" || op==="create");
  check(op==="open" ? !("form" in data) :
    data.contents?.length===1 && atob(data.contents[0])==="const a = 1;");
  writes.push(op);
  operations.push(body);
  return interrupted ? {status:null,body:null}
    : {status:200,body:{launch:"http://127.0.0.1:11687/stage-e-genui.html#launch="+"b".repeat(43)}};
};
const bind=shelfSession(()=>"now",request,url=>opened.push(url));
check(!bind({...grant,commission:false},true));
const desk=bind(grant,true);
check(desk?.mode==="personal" && desk.commission && desk.delegate);
const api=desk.delegate;
await refused(desk.commission.list(source));
await refused(api.list({...source,target:undefined}));
await refused(api.prepare(source,{title:"本机",localText:true,orders:1,sources:[]}));
const [row]=(await api.list(source)).items;
await refused(api.preview({...source,revision:6},row));
await refused(api.preview(source,{...row}));
for (const patch of [{topicId:"x"},{text:"已改口"},{revision:6},{creating:true},{textPlan:{}},
    {receivePreview:""},{receivePreview:null},{receivePreview:preview},{receivePreview:"A".repeat(64)},
    {project:{...form,id,preview,remaining:2}}]) {
  alteration=patch;
  await refused(api.preview(source,row));
}
alteration={};
const offer=await api.preview(source,row);
check(offer.target==="engineering" && !offer.creating && Object.isFrozen(offer.files[0]));
await refused(api.give({...offer}));
await refused(desk.reopen(offer));
await refused(desk.create(offer));
await refused(api.give(offer));
await refused(api.give(offer));
check(writes.join()==="open" && !opened.length);
const old=await api.prepare(source,input);
check(old.creating && old.remaining===2);
const next=bind({...grant,session:"4".repeat(32)},true);
check(next?.mode==="personal" && next.delegate);
await refused(next.delegate.give(old));
await refused(api.give(old));
const changed=await next.delegate.prepare(source,input);
Object.defineProperty(input.sources[0],"arrayBuffer",{value:async()=>new TextEncoder().encode("const a = 2;").buffer,configurable:true});
await refused(next.delegate.give(changed));
Reflect.deleteProperty(input.sources[0],"arrayBuffer");
await refused(next.delegate.give(changed));
interrupted=false;
const ready=await next.delegate.prepare(source,input);
const both=await Promise.allSettled([next.delegate.give(ready),next.delegate.give(ready)]);
check(both.filter(v=>v.status==="fulfilled").length===1 && writes.join()==="open,create" && opened.length===1);
check(operations.every(row=>row && typeof row==="object" && !("receive" in row) &&
  "preview" in row && row.preview===preview));
const last=bind({...grant,session:"5".repeat(32)},true);
check(last?.mode==="personal" && last.delegate?.receive);
const channel=last.delegate;
const receive=channel.receive;
check(receive);
const [choice]=(await channel.list(source)).items;
await refused(receive(await channel.preview(source,choice)));
check(operations.length===2);
alteration={receivePreview};
interrupted=true;
const prior=await channel.preview(source,choice);
await refused(receive({...prior}));
await refused(channel.give(prior));
await refused(receive(prior));
check(writes.join()==="open,create,open" && !("receive" in (operations.at(-1) as object)));
const batch=await channel.preview(source,choice);
check(batch.receivePreview===receivePreview && Object.isFrozen(batch));
await Promise.all([refused(receive(batch)),refused(channel.give(batch))]);
check(writes.join()==="open,create,open,open");
interrupted=false;
const fresh=await channel.prepare(source,input);
await receive(fresh);
check(writes.join()==="open,create,open,open,create");
for (const row of operations.slice(-2)) {
  check(row && typeof row==="object" && "receive" in row && row.receive===true &&
    "preview" in row && row.preview===receivePreview && !("receivePreview" in row));
}
console.log("PASS 受托工程与本机修订分开，旧会话、改稿、更换源码、混用预览和重复点按均未新增交办。");
console.log("PASS 交办与收件共用一次选择，授权摘要各自独立。");
