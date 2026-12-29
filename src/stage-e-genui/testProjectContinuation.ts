/** Node 24. Check exact UI/client handoff and cancellation shapes, no installed app needed. */
import type { stageERequest, StageEBody } from "./stageEClient.ts";
import { shelfSession } from "./projectShelf.ts";

function check(value: unknown): asserts value {
  if (!value) throw new Error("续办界面没有遵守本次核对范围");
}
async function refuses(task:Promise<unknown>) {
  try { await task; } catch { return; }
  throw new Error("应拒绝过期或不完整的操作");
}

const session="a".repeat(32), id="1".repeat(64), revision="2".repeat(64);
const desktop={mode:"personal",session};
const project={mode:"project",session,title:"使用说明"};
const ordinary={commissioned:true,orders:4,files:3,sources:3,model:"受托工程作者",calls:0} as const;
const local={...ordinary,localText:true} as const;
const offer={orders:2, unfinished:1, preview:"c".repeat(64)};
const row={id,title:project.title,revision,orders:2,returned:1,phase:"working"};
const other={...row,id:"3".repeat(64),title:"下个工程",phase:"attention"};
const calls:{path:string;body?:unknown}[]=[];
let reply:StageEBody={offer}, credential="current";
const sent:string[]=[];
const request: typeof stageERequest = async (path,_,body) => {
  calls.push({path:path.split("/project-shelf")[1],body});
  return {status:200, body:structuredClone(reply)};
};
const bind=shelfSession(()=>credential,request,url=>sent.push(url));
check(!bind({...project,continueWork:true},false,ordinary));
check(!bind({...desktop,continueWork:true},true));
check(!bind({...project,watch:true},false,local));
check(!bind({...desktop,watch:"true"},true));
const old=bind(project,false,local);
check(old?.mode==="project" && !old.continueWork && !calls.length);
const opened=bind({...project,continueWork:true},false,local);
check(opened?.mode==="project" && opened.continueWork && !calls.length);
const service=opened.continueWork;
for (const bad of [{...offer,relay:true},{...offer,unfinished:3},{...offer,orders:true},{...offer,unfinished:0},
  {...offer,member:"another"},{...offer,preview:"x"}]) {
  reply={offer:bad};
  await refuses(service.offer());
}
reply={offer:null};
check(await service.offer()===null);
reply={offer};
const bound=await service.offer();
check(bound && Object.isFrozen(bound) && bound.orders===2 && bound.unfinished===1);
await refuses(service.giveBack({...bound}));
check(calls.every(c=>c.path==="/continuation" && c.body===undefined));
reply={launch:"http://127.0.0.1:54321/stage-e-genui.html#launch="+"x".repeat(43)};
await service.giveBack(bound);
await refuses(service.giveBack(bound));
check(sent.length===1 && sent[0]===reply.launch && calls.at(-1).path==="/continue");
check(JSON.stringify(calls.at(-1).body)===JSON.stringify({session,preview:offer.preview}));
const plain=bind(desktop,true);
check(plain?.mode==="personal" && !plain.watch);
const current=bind({...desktop,watch:true},true);
check(current?.mode==="personal" && current.watch);
const watch=current.watch;
calls.splice(0);
for (const invalid of [{...row,returned:4},{...row,orders:false},{...row,phase:"passed"},
  {...row,phase:"returned"},{...row,extra:"text"},{...row,title:""}]) {
  reply={items:[invalid],blocked:0};
  await refuses(watch.read());
}
reply={items:[row,row],blocked:0};
await refuses(watch.read());
reply={items:[row,other],blocked:0};
const listed=await watch.read();
const item=listed.items[0];
check(Object.isFrozen(item) && item.phase==="working");
await refuses(watch.stop({...item}));
check(calls.every(c=>c.path==="/continuations" && c.body===undefined));
reply={items:[{...row,phase:"stopped"},other],blocked:1};
const after=await watch.stop(item);
check(after.blocked===1 && after.items[0].phase==="stopped");
check(calls.at(-1).path==="/continuations/stop" &&
  JSON.stringify(calls.at(-1).body)===JSON.stringify({session,id,revision}));
await refuses(watch.stop(item));
await refuses(watch.stop(after.items[0]));
reply={items:[{...other,phase:"returned",returned:2}],blocked:1};
const finished=await watch.stop(after.items[1]);
await refuses(watch.stop(finished.items[0]));
reply={items:[{...other,phase:"waiting",returned:2}],blocked:0};
await refuses(watch.read());
reply={items:[{...other,phase:"waiting"}],blocked:0};
const waiting=(await watch.read()).items[0];
check(waiting.phase==="waiting" && waiting.returned===1);
credential="changed";
await refuses(watch.read());
await refuses(watch.stop(listed.items[1]));
check(calls.filter(c=>c.body).length===2);
calls.splice(0);
const grant={...project,relayWork:true};
check(!bind(grant,false,local) && !bind(grant,true,ordinary));
check(!bind({...grant,continueWork:true},false,ordinary));
const before=bind(project,false,ordinary);
check(before?.mode==="project" && !before.continueWork);
const ordinarySession=bind(grant,false,ordinary);
check(ordinarySession?.mode==="project" && ordinarySession.continueWork);
const relay=ordinarySession.continueWork;
for (const bad of [offer,{...offer,relay:false},{...offer,relay:1},{...offer,relay:true,goal:id}]) {
  reply={offer:bad};
  await refuses(relay.offer());
}
reply={offer:{...offer,relay:true}};
const batch=await relay.offer();
check(batch?.relay===true && Object.isFrozen(batch));
await refuses(relay.giveBack({...batch}));
await refuses(relay.giveBack(bound));
check(calls.every(c=>c.path==="/continuation" && c.body===undefined));
reply={launch:"http://127.0.0.1:54322/stage-e-genui.html#launch="+"y".repeat(43)};
await relay.giveBack(batch);
await refuses(relay.giveBack(batch));
check(calls.at(-1).path==="/continue" && calls.filter(c=>c.body).length===1);
check(JSON.stringify(calls.at(-1).body)===JSON.stringify({session,preview:offer.preview,relay:true}));
console.log("续办预览、交还、状态校验和停止仅使用本次核对的授权。");
