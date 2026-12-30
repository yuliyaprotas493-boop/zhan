/** Synthetic UI contract only. Live CLI assertions belong to test_zhan_crewvela_browser.py. */
import {crewTodo,crewView,localCalculation,type CrewView} from "./crew_pair.ts";

const revision="12345678-1234-4123-8123-123456789abc";
const requestId="12345678-1234-4123-8123-123456789abd";
const pending:CrewView={
  version:1,liveDispatch:false,actionAllowed:false,enabled:true,revision,used:0,reserved:2,limit:2,remaining:0,
  items:[{state:"running",text:"普通文字",choice:"group",requestId,maxCalls:2,at:1}],
};
function rejects(data:unknown) {
  try {crewView(data);} catch {return;}
  throw new Error("无效的群答记录被展示");
}
crewView(pending);
const direct={version:1,revision,calculation:"支出 116 元，超支 16 元。100 − 4 × 29 = -16 元。",calls:0,actionAllowed:false,liveDispatch:false};
if(localCalculation(direct,revision)!==direct.calculation || localCalculation({...direct,calculation:null},revision)!==null)
  throw Error("复算显示有误");
for(const change of [{calls:1},{revision:requestId},{calculation:"外部输入"},{actionAllowed:true},{liveDispatch:true}]) {
  let accepted=false;
  try {localCalculation({...direct,...change},revision);accepted=true;}catch{}
  if (accepted)throw Error("未验证的本机计算被显示");
}
for (const fields of [{liveDispatch:true},{actionAllowed:true},{used:1},{remaining:2},{revision:0},{reserved:true}])
  rejects({...pending,...fields});
const original=pending.items[0];
for (const fields of [{maxCalls:1},{state:"answered"},{choice:"codex"},{answers:[]},{text:""},{requestId:""},{at:0}])
  rejects({...pending,items:[{...original,...fields}]});
const history={...pending,limit:0,enabled:false,items:[{...original,state:"uncertain"}]};
crewView(history);
const metered={
  requestDigest:"0".repeat(64),resultDigest:"1".repeat(64),replyDigest:"2".repeat(64),text:"契约测试",
  usage:{prompt:3,completion:2,total:5},elapsedMs:4,inferenceMs:3,
};
const first={...metered,client:"OpenCode",model:"Qwen3-4B-Q4_K_M",version:"1.19.6"};
const second={...metered,client:"Codex",model:"Qwen2.5-Coder-7B-Instruct-Q4_K_M",version:"0.180.0"};
const item={...original,state:"answered",answers:[first,second],journalDigest:"4".repeat(64),elapsedMs:10,calls:2};
const done={...history,used:2,reserved:0,items:[item]};
const origin=crewView(done).items[0];
const [reply,peer]=origin.answers!;
const note=crewTodo(origin,reply);
if(!note.text.includes(reply.text)||!note.text.includes(origin.text)||!note.from.includes(reply.replyDigest.slice(0,12))||
    note.key===crewTodo(origin,peer).key || note.key!==crewTodo(origin,reply).key)throw Error("群答待办来源未保留");
for (const fields of [{version:"?"},{model:first.model},{client:first.client},{inferenceMs:5},{requestDigest:"3".repeat(64)},
                      {text:""},{usage:{prompt:3,completion:65,total:68}},{usage:{prompt:3,completion:2,total:6}}])
  rejects({...done,items:[{...item,answers:[first,{...second,...fields}]}]});
rejects({...done,used:4,items:[item,item]});
const citation={requestId,client:"Codex",replyDigest:second.replyDigest,question:"普通",quote:"测试"};
const next={...original,requestId:"12345678-1234-4123-8123-123456789abe",choice:"opencode",maxCalls:1,
  text:"问「普通」答「测试」。请检查。",citation};
const again={...pending,used:2,reserved:1,limit:3,items:[next,item]};
crewView(again);
for (const change of [{requestId:next.requestId},{requestId:revision},{client:"other"},{quote:"编造"},{question:"合成"},
                      {extra:""},{replyDigest:"3".repeat(64)}]) {
  rejects({...again,items:[{...next,citation:{...citation,...change}},item]});
}
rejects({...again,items:[item,next]});
rejects({...again,items:[{...next,choice:"group",maxCalls:2},item],limit:4,reserved:2});
console.log("本机群答授权、预留、重启、模型归属与计量契约通过。");
