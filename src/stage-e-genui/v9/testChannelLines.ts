import {acpLabels, matchesOriginal, seconds, validLocalACP, validLocalCrew, type LocalACP, type LocalCrew} from "./channelLines.ts";
import {validLines} from "./channelDesk.ts";
function check(value:boolean,reason:string) {
  if (!value) throw Error(reason);
}
// Numeric projection and SHA-256 of the isolated OpenCode 1.19.6 trial.
const receipt:LocalACP={
  schema:"zhan-acp-local/v1",mode:"prompt",model:"Qwen3-4B-Q4_K_M",network:"loopback",
  requests:1,calls:1,limit:1,maxOutput:64,elapsedMs:114911,firstChunkMs:114443,inferenceMs:103504,
  usage:{prompt:1906,completion:38,total:1944},error:null,
  requestDigest:"231143d82b6dae04b978a59fb302dbeb6193da0db63f16354423898286895267",
  replyDigest:"00b9cc975097213c443d4133cc5d6d9f91844726cf1b93b14ffbbfad8ab790b2"
};
const denied:LocalACP={...receipt,mode:"denied",limit:0,calls:0,usage:null,firstChunkMs:null,
  inferenceMs:null,error:"budget_denied",replyDigest:null};
const handshake:LocalACP={...denied,mode:"check",requests:0,requestDigest:null,error:null};
for (const data of [receipt,denied,handshake]) {
  const label=acpLabels[data.mode];
  check(validLocalACP(data,label),"核对三类会话");
  const rows=[{name:"OpenCode",label,at:null,detail:"",local:data}];
  const group={title:"ACP",note:"",notice:"",at:1,source:"acp-live.json",rows};
  check(validLines([group]),"原有频道视图接收公开投影");
  check(!validLines([{...group,source:"approvals.json"}]),"审批和会话来源分开");
  check(!validLines([{...group,rows:[{...rows[0],name:"other"}]}]),"不能跨线路借用回执");
  check(!validLocalACP(data,"旧版记录收到回复"),"不把本机回执当旧报告");
}
for (const changes of [{calls:0},{mode:"check"},{replyDigest:null},{firstChunkMs:114912},
  {question:"原文"},{usage:{...receipt.usage,total:1}},{usage:{...receipt.usage,text:"原文"}},
  {limit:2},{requestDigest:"Q".repeat(64)},{error:"budget_denied"},{network:"other"}]) {
  check(!validLocalACP({...receipt,...changes},acpLabels.prompt),"拒绝损坏或夹带原文的记录");
}
check(!validLocalACP({...denied,usage:receipt.usage},acpLabels.denied),"拒绝不能产生用量");
check(!validLocalACP({...handshake,requests:1},acpLabels.check),"握手没有发出提问");
check(seconds(114443)==="114.443 秒","首块保留毫秒精度");
const text="读书会想用已有的书和场地办一场活动，给我一句建议";
check(await matchesOriginal(new Blob([text]),receipt.requestDigest!,true),"实测问题摘要");
check(!await matchesOriginal(new Blob([text+"\n"]),receipt.requestDigest!,true),"不删改换行");
check(!await matchesOriginal(new Blob([text]),receipt.replyDigest!,false),"不把提问当成回复");
for (const blob of [new Blob(),new Blob(["x".repeat(257)])]) {
  let refused=false;
  try {await matchesOriginal(blob,receipt.requestDigest!,true);} catch {refused=true;}
  check(refused,"拒绝空文件和超长文件");
}
const crew:LocalCrew={
  schema:"zhan-crewvela-local/v1",mode:"prompt",version:"1.19.6",model:receipt.model,network:"loopback",
  requests:1,calls:1,limit:1,maxOutput:64,elapsedMs:119934,inferenceMs:112535,
  usage:{prompt:1906,completion:38,total:1944},error:null,requestDigest:receipt.requestDigest,
  replyDigest:"bce0ae973740b6bef35e71969fc58091dde4bc95cffbee2457743e8571d4fb93",
  resultDigest:"719cdb206566fc67490f9c3cdecdfa8e0018d230eece7e2d206ed69649d4f0d6"
};
const refused:LocalCrew={...crew,mode:"denied",limit:0,calls:0,usage:null,error:"budget_denied",
  elapsedMs:15950,inferenceMs:null,replyDigest:null,
  resultDigest:"bc281a7eff13b642ca023467f0e7e7824f3bd53d869a45113ea9f0d36380ed3b"};
for (const data of [crew,refused]) {
  const label=acpLabels[data.mode];
  const rows=[{name:"OpenCode 本机",label,at:1,detail:"",local:data}];
  const group={title:"CrewVela",note:"",notice:"",at:null,source:"crewvela-results.json",rows};
  check(validLocalCrew(data,label) && validLines([group]),"CrewVela 单次隔离会话");
  check(!validLocalACP(data,label) && !validLocalCrew(receipt,label),"不跨协议认领结果");
  check(!validLines([{...group,source:"acp-live.json"}]),"不借用 ACP 记录");
  for (const changes of [{name:"OpenCode 免费线路"},{at:null},{local:receipt},{label:"旧版记录收到回复"}])
    check(!validLines([{...group,rows:[{...rows[0],...changes}]}]),"拒绝无时间或错线路的结果");
  for (const changes of [{firstChunkMs:null},{resultDigest:"?"},{version:""},{elapsedMs:300001},
    {mode:"check"},{question:"原文"},{network:"other"},{limit:2},{requests:true}])
    check(!validLocalCrew({...data,...changes},label),"拒绝额外字段、非本机和不一致的计量");
}
check(crew.requestDigest===receipt.requestDigest && crew.replyDigest!==receipt.replyDigest,"保留各客户端实际字节");
console.log("本机 ACP 与 CrewVela 的预算拒绝、真实回执计量和浏览器原件核对通过。");
