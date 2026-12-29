import {byPosition,mayDispatch,transition,Changed,type Ticket} from "./deliveryJournal.ts";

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
