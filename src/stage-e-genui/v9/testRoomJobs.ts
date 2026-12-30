import {readJobs,type JobPage} from "./roomJobs.ts";

const room={id:"room",revision:9,people:["a","b","c"]};
const row:JobPage["rows"][number]={room:"room",turn:9,mode:"brief",at:8,quoted:5,members:[
  {job:4,actor:"b",name:"乙",state:"answered",finished:9,after:[]},
  {job:5,actor:"c",name:"丙",state:"answered",finished:11,after:[]},
  {job:6,actor:"a",name:"甲",state:"running",finished:null,after:[4,5]}
]};
const page:JobPage={version:1,actionAllowed:false,room:null,state:null,rows:[row],next:null,
  counts:{running:1,answered:2,cancelled:0,queued:0,unknown:0}};
const read=(data:unknown=page)=>readJobs(data,{},[room]);
function rejected(run:()=>void) {
  try {run();} catch {return;}
  throw new Error("未阻止错配的任务记录");
}
read();
readJobs({...page,state:"running"},{state:"running"},[room]);
for (const wrong of [{actionAllowed:true},{version:2},{next:6},{room:"room"},{state:"running"},
    {counts:{...page.counts,unknown:-1}},{counts:{...page.counts,answered:1}},{rows:[row,row]}])
  rejected(()=>read({...page,...wrong}));
for (const wrong of [{turn:10},{room:"wrong"},{quoted:9},{mode:"each"},{mode:"relay"},{mode:"ask"},
    {members:[]},{members:[...row.members].reverse()}])
  rejected(()=>read({...page,rows:[{...row,...wrong}]}));
for (const wrong of [{state:"ready"},{job:4},{name:""},{finished:1},{actor:"b"},{actor:"absent"},{after:[]},{after:[5,4]}])
  rejected(()=>read({...page,rows:[{...row,members:row.members.map((m,i)=>i===2?{...m,...wrong}:m)}]}));
rejected(()=>readJobs(page,{},[{...room,goal:"project"}]));
rejected(()=>readJobs(page,{before:6},[room]));
rejected(()=>readJobs({...page,state:"unknown"},{state:"unknown"},[room]));
