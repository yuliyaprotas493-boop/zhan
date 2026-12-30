import {parseCandidates,parseLesson,reference,parseMethods,methodReference} from "./memberLessons.ts";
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
const entry={source:crypto.randomUUID(),turn,number:1,at:2,method:"少量采购",seal:"1".repeat(64)};
const library={...page,actor,methods:[entry],next:null};
const verified=parseMethods(library,room,actor);
if (Object.keys(methodReference(entry,verified)).sort().join(",")!=="actor,seal,source,turn") throw Error("跨话题只携带版本引用");
reject(()=>parseMethods({...library,actor:"other"},room,actor));
reject(()=>parseMethods({...library,next:20},room,actor,20));
reject(()=>parseMethods({...library,methods:[entry,entry]},room,actor));
reject(()=>parseMethods({...library,methods:[{...entry,source:room}]},room,actor));
reject(()=>parseMethods({...library,methods:[{...entry,answer:"不应出现"}]},room,actor));
reject(()=>methodReference({...entry,seal:"2".repeat(64)},verified));
reject(()=>methodReference({...entry,method:"不同做法"},verified));
reject(()=>read({...confirmed,usage:{used:1,other:2}}));

const flagged={...row,rating:"automatic",blocked:"存在差异"};
if (parseCandidates({...page,rows:[],next:null,findings:[flagged],scanNext:null},room).findings?.length!==1)
  throw Error("自动差异应单列");
reject(()=>parseCandidates({...page,rows:[row],next:null,findings:[flagged],scanNext:null},room));
reject(()=>read({...candidate,...flagged,findings:[]}));
reject(()=>read({...confirmed,findings:["合计有误"]}));
reject(()=>read({...confirmed,usage:{used:1,other:1,ratings:{useful:1,check:1,unrated:0}}}));
const updated=read({...confirmed,usage:{used:2,other:1,ratings:{useful:1,check:0,unrated:1}}});
if (updated.usage?.ratings?.useful!==1) throw Error("显示真实评价数");
