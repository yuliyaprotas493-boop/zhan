import {describe,readReplay,replayAction,type Replay} from "./orcaReplay.ts";

function check(ok:unknown,why:string) {
  if (!ok) throw new Error(why);
}
function refuse(work:()=>unknown) {
  try {work();} catch {return;}
  throw Error("未拦下无效副本或越页确认");
}

const goal="a".repeat(64),step="f".repeat(64),snapshot="b".repeat(64),proof="c".repeat(64),source="d".repeat(12);
const page:Replay & {version:1;actionAllowed:false}={version:1,actionAllowed:false,connected:true,
  source,snapshot,proof,switched:false,history:false,at:100,expires:1000,goal,revision:2,goalState:"waiting",
  steps:[step],open:1,state:"pending",resetRequired:false,floor:3,latest:7,position:4,origin:"seen",
  after:4,through:6,more:true,items:[
    {seq:5,at:10,kind:"task_state",taskId:step,state:"running",stateFrom:"queued",stateTo:"running",revision:2},
    {seq:6,at:12,kind:"attention_opened",taskId:goal,attentionId:"e".repeat(64),attentionType:"approval",attentionState:"open"},
  ]};
check(readReplay(page).connected,"有位置的本机副本");
check(!readReplay({version:1,actionAllowed:false,connected:false}).connected,"尚未接入");
check(describe(page.items[0],page).includes("排队 → 进行中"),"原状态及新状态");
const mark=replayAction(page,"seen",5);
check(mark.op==="seen" && mark.through===5 && mark.proof===proof && mark.snapshot===snapshot,
  "明确标记到当前页内看到的位置");
for (const n of [3,4,7,undefined]) refuse(()=>replayAction(page,"seen",n));
refuse(()=>replayAction(page,"baseline"));
refuse(()=>readReplay(page,mark,source));
const next={...page,position:5,after:5,items:page.items.slice(1)};
check(readReplay(next,mark,source).connected,"核对回执后继续");
refuse(()=>readReplay(next,mark,"0".repeat(12)));
const history={...page,history:true,proof:undefined};
check(readReplay(history,replayAction(page,"history",4),source).connected,"只读历史");
refuse(()=>replayAction(history,"seen",6));
const gap={...page,state:"gap" as const,resetRequired:true,position:1,after:7,through:7,more:false,items:[]};
check(readReplay(gap).connected && replayAction(gap,"start").op==="start","明确接受断档");
refuse(()=>replayAction(gap,"seen",7));
const first={...gap,state:"first" as const,position:null,origin:null,resetRequired:false};
check(readReplay(first).connected && replayAction(first,"baseline").op==="baseline","首次同步需明确建立起点");
for (const bad of [{position:5},{items:page.items.slice(1)},{items:page.items.slice().reverse()},{after:2},{through:8},
                   {state:"gap"},{snapshot:"bad"},{goalState:"fake"},{actionAllowed:true}])
  refuse(()=>readReplay({...page,...bad}));
console.log("离线回放副本、状态、游标和手动阅读确认校验通过");
