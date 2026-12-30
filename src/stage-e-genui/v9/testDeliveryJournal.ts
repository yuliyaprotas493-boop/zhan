import {adjusted,byPosition,scanOrder,mayDispatch,paused,transition,Changed,type Ticket} from "./deliveryJournal.ts";

function ticket(n:number,phase:Ticket["phase"]="queued"):Ticket {
  return {stamp:"v"+n,position:n,phase,created:900-n,changed:1000,attempt:0,due:0,
    post:{room:"r"+n,requestId:"m"+n,revision:0,mode:"note",kind:"direct",title:"",
          text:"仅限收件人",quote:null,to:null,people:["one"]}};
}
function check(ok:boolean) { if (!ok) throw Error("投递顺序或回执状态错误"); }

const a=ticket(1), b=ticket(2), c=ticket(3);
const rows=[b,c,a].sort(byPosition);
check(rows[0]===a && rows[1]===b && rows[2]===c);
check(mayDispatch(rows,a) && !mayDispatch(rows,b));
check(!mayDispatch(rows,{...a,stamp:"stale"}));
check(!mayDispatch([ticket(1,"sending"),b],b));
check(mayDispatch([ticket(0,"failed"),ticket(1,"dead"),b],b));
const wait=transition(a,"queued",2000);
check(wait.due===4000 && wait.position===a.position && wait.attempt===1);
const delivered=transition(transition(a,"sending"),"delivered");
check(!delivered.post.text && delivered.position===a.position);
check(transition({...wait,attempt:3},"queued").phase==="dead");
for (const prev of ["failed","sending","delivered"] as const) {
  let rejected=false;
  try {transition(ticket(4,prev),"queued");} catch(e) { rejected=e instanceof Changed; }
  check(rejected);
}

function conflict(run:()=>unknown) {
  let rejected=false;
  try {run();} catch(e) {rejected=e instanceof Changed;}
  check(rejected);
}
const held={...adjusted(rows,a,"pause"),stamp:"new"};
check(paused(held) && held.position===1 && held.due===Number.MAX_SAFE_INTEGER);
check(!mayDispatch([held,b,c],held) && mayDispatch([held,b,c],b));
check(!mayDispatch([held,ticket(5,"sending"),b,c],b));
conflict(()=>transition(held,"sending"));
conflict(()=>adjusted([held,b,c],a,"pause"));
conflict(()=>adjusted([held,b,c],held,"first"));
conflict(()=>adjusted([held,b,c],held,"pause"));
conflict(()=>adjusted(rows,b,"resume"));
conflict(()=>adjusted(rows,a,"first"));
for (const p of ["failed","sending","dead","delivered"] as const) {
  const item=ticket(9,p);
  for (const action of ["pause","resume","first"] as const)
    conflict(()=>adjusted([a,item],item,action));
}
const later={...wait,stamp:"backoff"};
const freeze={...adjusted([later],later,"pause",2200),stamp:"pause"};
const resume=adjusted([freeze],freeze,"resume",2300);
check(!paused(resume) && resume.attempt===1 && resume.due===4000 && resume.position===later.position);
const promoted={...adjusted(rows,c,"first"),stamp:"first"};
check(mayDispatch([a,b,promoted].sort(byPosition),promoted) && promoted.post===c.post);
const orphan={...ticket(2,"sending"),due:30000};
const earlier={...adjusted([held,orphan,c],held,"resume"),stamp:"back"};
const reordered=scanOrder([earlier,orphan,c]);
check(reordered[0]===orphan && reordered[1]===earlier && reordered[2]===c);
check(!mayDispatch(reordered,earlier));
check(mayDispatch([{...transition(orphan,"failed",31000),stamp:"unsure"},earlier,c],earlier));
const front={...adjusted([held,b,c],c,"first"),stamp:"front"};
check(front.position!<held.position! && front.position!<b.position!);
check([earlier,b,front].sort(byPosition)[0]===front);
