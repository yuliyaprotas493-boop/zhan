import {decisionRequest,readIncidents,verifyDecision,type Incident} from "./replyIncidents.ts";
function check(ok:unknown) {if (!ok) throw Error("中断记录核对失败");}
function reject(fn:()=>unknown) {
  try {fn();} catch {return;}
  throw Error("错误确认应被拒绝");
}
const a:Incident={job:4,room:"room-a",actor:"a",name:"甲",turn:2,lead:true,mode:"brief",
  state:"cancelled",registered:100,finished:200,proof:"a".repeat(64),at:null,n:null,decision:null};
const b:Incident={...a,lead:false,actor:"b",name:"乙",job:3,state:"unknown",proof:"b".repeat(64)};
const q={history:false};
const raw={version:1,actionAllowed:false,session:"session",pending:2,settled:0,scope:null,rows:[a],history:false,next:4};
const first=readIncidents(raw,q);
const page=readIncidents({...raw,rows:[b],next:null},{...q,before:4},first);
check(page.rows.length===2 && page.rows[1]===b);
const command=decisionRequest(page,b,"checked");
check(command.session===page.session && command.proof===b.proof && command.job===3 && command.room===b.room);
reject(()=>decisionRequest(page,b,"stopped"));
reject(()=>decisionRequest(page,a,"checked"));
reject(()=>decisionRequest(page,{...b,job:6},"no_retry"));
for (const change of [{rows:[a]},{pending:4},{session:"new"},{next:1},{actionAllowed:true}])
  reject(()=>readIncidents({...raw,rows:[b],next:null,...change},{...q,before:4},first));
const done:Incident={...b,n:1,decision:"checked",at:300,proof:null};
const receipt={version:1,actionAllowed:false,session:"session",row:done};
verifyDecision(receipt,page,b,"checked");
reject(()=>verifyDecision(receipt,page,a,"checked"));
reject(()=>verifyDecision({...receipt,session:"old"},page,b,"checked"));
reject(()=>verifyDecision({...receipt,row:{...done,state:"answered"}},page,b,"checked"));
const history=readIncidents({...raw,rows:[done],history:true,settled:1,pending:1,next:null},{history:true});
reject(()=>decisionRequest(history,done,"checked"));
const scope={room:"room-a",compressionPending:true,lead:"b",tasks:2,assigned:1,reason:"",progress:"本轮未完成",meter:{used:810,window:1024,turn:1}};
const single={...raw,scope,rows:[b],pending:1,next:null};
const filtered={...q,room:"room-a",actor:"b"};
check(readIncidents(single,filtered).scope?.assigned===1);
check(readIncidents(single,filtered).scope?.compressionPending===true);
reject(()=>readIncidents({...single,scope:{...scope,room:"room-b"}},filtered));
reject(()=>readIncidents({...single,scope:{...scope,compressionPending:1}},filtered));
reject(()=>readIncidents(single,{...filtered,room:"room-b"}));
reject(()=>readIncidents(single,{...filtered,actor:"a"}));
reject(()=>readIncidents({...single,scope:{...scope,assigned:3}},filtered));
reject(()=>readIncidents({...single,scope:{...scope,meter:null}},filtered));
reject(()=>readIncidents({...single,scope:{...scope,meter:{used:2100,window:1024,turn:1}}},filtered));
console.log("中断回复、原轮分页、当前负责人、水位、旧回执及重复确认检查通过");
