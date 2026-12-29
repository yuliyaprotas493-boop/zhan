import {parseCandidates,parseLesson,reference} from "./memberLessons.ts";
const turn=crypto.randomUUID(),actor="owner-member",room=crypto.randomUUID();
const page={version:1,actionAllowed:false,liveDispatch:false,room};
const row={actor,turn,number:1,rating:"useful",name:"户部",at:1,blocked:"",state:"pending"};
const candidate={...row,seal:"1".repeat(64),question:"预算",answer:"一份建议",method:null,observation:null};
const observation={topic:"d-"+"a".repeat(24),head:"2".repeat(64),revision:3,title:"采购",option:"少量",at:3,text:"结余"};
const confirmed={...candidate,observation,method:"少量采购",state:"confirmed"};
const read=(item:unknown)=>parseLesson({...page,item},room,row).item;
const reject=(fn:()=>unknown)=>{
  try {fn();} catch {return;}
  throw Error("应拒绝无依据的引用");
};
parseCandidates({...page,rows:[row],next:null},room);
const ready=read(confirmed);
if (Object.keys(reference(ready,ready)).sort().join(",")!=="actor,seal,turn") throw Error("引用不应携带原话或观察");
reject(()=>parseCandidates({...page,liveDispatch:true,rows:[],next:null},room));
reject(()=>parseLesson({...page,item:candidate},crypto.randomUUID(),row));
reject(()=>reference(read(candidate),ready));
reject(()=>reference(ready,read({...confirmed,seal:"4".repeat(64)})));
for (const change of [{method:""},{observation:null},{observation:{...observation,at:1}},{actor:"me"},
  {state:"reported"},{rating:"check"},{blocked:"成员不可用"}]) reject(()=>read({...confirmed,...change}));
