/** Node 24. Reading metadata cannot become an order or open the wrong project. */
import type { stageERequest, StageEBody } from "./stageEClient.ts";
import { shelfSession } from "./projectShelf.ts";

function check(value: unknown): asserts value {
  if (!value) throw new Error("原单定位与核对的工程不一致");
}
async function rejects(work:Promise<unknown>) {
  try { await work; } catch { return; }
  throw new Error("已失效或不完整的关联未拒绝");
}

const id="1".repeat(64), other="2".repeat(64), preview="3".repeat(64), link="4".repeat(64);
const session="a".repeat(32), title="我的工程", goal="g-1234abcdef";
const person={mode:"personal",session,followUps:true};
const project={mode:"project",session,title,focusGoal:goal};
const scope={commissioned:true,orders:1,files:1,sources:1,model:"受托工程作者",calls:0} as const;
const row={topicId:"d-"+"5".repeat(24),revision:1,id,title,link,changed:false,phase:"recorded"};
const second={...row,id:other,title:"第二工程",link:"6".repeat(64),phase:"returned",changed:true};
const launch="http://127.0.0.1:61118/stage-e-genui.html#launch="+"v".repeat(43);
const calls:{path:string;body?:unknown}[]=[], pages:string[]=[];
const plan={id,title,preview,orders:1,remaining:0,
  files:[{path:"目录/说明.md",sha256:"f".repeat(64),size:6}],
  engineer:{member:"builder",instance:"one",family:"gpt",public_key:"1".repeat(64)},
  reviewer:{member:"inspector",instance:"two",family:"check",public_key:"2".repeat(64)}};
let reply:StageEBody={items:[row,second],blocked:0};
const request:typeof stageERequest=async (path,_,body) => {
  const op=path.split("/project-shelf")[1];
  calls.push({path:op,body});
  if (op==="/"+id) return {status:200,body:structuredClone(plan)};
  if (op==="/reopen") return {status:200,body:{launch}};
  check(op==="/follow-ups" && !body);
  return {status:200,body:structuredClone(reply)};
};
const bind=shelfSession(()=>"here",request,url=>pages.push(url));
check(!bind({...person,focusGoal:goal},true) && !bind({...person,followUps:1},true));
check(!bind({...project,followUps:true},false,scope) && !bind({...project,focusGoal:"other"},false,scope));
const app=bind(project,false,scope);
check(app?.mode==="project" && app.focusGoal===goal && bind({...project},false,scope)===app);
check(bind({...project,focusGoal:"g-abcdef1234"},false,scope)!==app);
const prior=bind({session,mode:"personal"},true);
check(prior?.mode==="personal" && !prior.followUps && !calls.length);
const current=bind(person,true);
check(current?.mode==="personal" && current.followUps);
const rows=await current.followUps.read();
check(rows.items.length===2 && !rows.blocked && Object.isFrozen(rows.items[1]));
for (const bad of [{...row,topicId:"wrong"}, {...row,revision:true}, {...row,revision:0},
  {...row,link:"other"},{...row,changed:0},{...row,phase:"complete"},{...row,files:[]},
  {...row,title:"wrong/name"},{...row,id:goal},{...row,goalId:goal}]) {
  reply={items:[bad],blocked:0};
  await rejects(current.followUps.read());
}
for (const copy of [row,{...second,revision:2},{...second,link:row.link},
  {...second,topicId:"d-"+"f".repeat(24),id:row.id}]) {
  reply={items:[row,copy],blocked:0};
  await rejects(current.followUps.read());
}
reply={items:[],blocked:-1};
await rejects(current.followUps.read());
const seen=await current.inspect(id);
await rejects(current.reopen(seen,rows.items[1]));
await rejects(current.reopen(seen,{...rows.items[0]}));
const next=bind({...person,session:"c".repeat(32)},true);
check(next?.mode==="personal" && next.followUps);
await rejects(current.reopen(seen,rows.items[0]));
const fresh=await next.inspect(id);
await rejects(next.reopen(fresh,rows.items[0]));
check(calls.every(r=>!r.body) && !pages.length);
reply={items:[row],blocked:1};
const available=await next.followUps.read();
check(available.blocked===1 && available.items.length===1);
await next.reopen(fresh,available.items[0]);
check(calls.at(-1)?.path==="/reopen" &&
  JSON.stringify(calls.at(-1)?.body)===JSON.stringify({id,preview,link}) && pages[0]===launch);
await rejects(next.reopen(fresh,available.items[0]));
check(calls.filter(r=>r.body).length===1);
console.log("PASS 同条想法多工程、原单定位、旧关联作废、只读与单次重开。");
