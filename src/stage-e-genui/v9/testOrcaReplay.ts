import {describe,prepareReplay,readReplay,replayAction,replayFile,type Replay} from "./orcaReplay.ts";

function check(ok:unknown,why:string) {
  if (!ok) throw new Error(why);
}
function refuse(work:()=>unknown) {
  try {work();} catch {return;}
  throw Error("未拦下无效副本或越页确认");
}

const goal="a".repeat(64),step="f".repeat(64),snapshot="b".repeat(64),proof="c".repeat(64),source="d".repeat(12);
const now=Date.now();
const page:Replay & {version:1;actionAllowed:false}={version:1,actionAllowed:false,connected:true,
  source,snapshot,proof,switched:false,history:false,at:now,expires:now+60000,goal,revision:2,goalState:"waiting",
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
                   {expires:now},{at:now+10000},{stamp:"bad"},{mode:"copy"},
                   {state:"gap"},{snapshot:"bad"},{goalState:"fake"},{actionAllowed:true}])
  refuse(()=>readReplay({...page,...bad}));
const stamp="7".repeat(64);
const selected={...page,mode:"copy",stamp};
check(readReplay(selected,undefined,undefined,{snapshot,stamp}).connected,"已核对的手选副本");
refuse(()=>readReplay(selected));
refuse(()=>readReplay(page,undefined,undefined,{snapshot,stamp}));
refuse(()=>readReplay(selected,undefined,undefined,{snapshot:"9".repeat(64)}));
refuse(()=>readReplay(selected,undefined,undefined,{snapshot,stamp:"1".repeat(64)}));
refuse(()=>readReplay({connected:false,version:1,actionAllowed:false,stamp},undefined,undefined,{snapshot}));
async function reject(test:()=>Promise<unknown>) {
  try {await test();} catch {return;}
  throw Error("未拦下无效文件或摘要");
}
const controller=new AbortController();
const text="x".repeat(112000)+"y";
const packet=new File([text],replayFile);
const hash=await crypto.subtle.digest("SHA-256",await packet.arrayBuffer());
const pin=Array.from(new Uint8Array(hash),n=>n.toString(16).padStart(2,"0")).join("");
const verified=await prepareReplay(packet," "+pin.toUpperCase()+" ",controller.signal);
check(verified.snapshot===pin && verified.size===packet.size && atob(verified.data)===text,"完整文件与独立摘要一致");
for (const file of [new File([] ,replayFile),new File(["x"],"wrong.json"),
  new File(["x".repeat(256*1024+1)],replayFile)])
  await reject(()=>prepareReplay(file,pin,controller.signal));
await reject(()=>prepareReplay(packet,"F".repeat(64),controller.signal));
await reject(()=>prepareReplay(packet,"bad",controller.signal));
controller.abort();
await reject(()=>prepareReplay(packet,pin,controller.signal));
console.log("离线回放副本、独立摘要、有效期、游标和手动确认校验通过");
