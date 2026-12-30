import {DeviceLink,checkLocalAddresses,parseInvite,type Connection} from "./deviceLink.ts";

function rejects(work:()=>unknown,reason:string) {
  try {work();}
  catch(e) {if (e instanceof Error && e.message.includes(reason)) return;}
  throw Error("未正确区分配对状态 · "+reason);
}

// Only protocol-shape fixtures. No sockets, real invites, addresses or keys.
const sdp=["v=0","m=application 9 UDP/DTLS/SCTP webrtc-datachannel",
  "c=IN IP4 0.0.0.0","a=fingerprint:sha-256 "+Array(32).fill("00").join(":")," "].join("\r\n").trimEnd()+"\r\n";
const local="a=candidate:1 1 udp 1 unit.local 1234 typ host\r\n";
function invite(body:string) {
  return "zhan-link-1."+btoa(JSON.stringify({pair:crypto.randomUUID(),type:"offer",until:2000,sdp:body}));
}
rejects(()=>checkLocalAddresses(sdp,"complete"),"本机浏览器没有提供同网地址");
rejects(()=>checkLocalAddresses(sdp,"gathering"),"超时");
rejects(()=>parseInvite(invite(sdp),"offer",1000),"配对资料缺少同网地址");
checkLocalAddresses(sdp+local,"complete");
parseInvite(invite(sdp+local),"offer",1000);
rejects(()=>parseInvite(invite(sdp+local),"offer",2000),"已过期");
rejects(()=>parseInvite(invite(sdp+local),"answer",1000),"无效");
for (const invalid of [local.replace("unit.local","outside.invalid"),local.replace("typ host","typ relay")])
  rejects(()=>parseInvite(invite(sdp+invalid),"offer",1000),"仅支持同一局域网");

// Node-only transport double. Real pairing and downloads belong to the Firefox case.
function check(ok:unknown,label:string) {
  if (!ok) throw Error("直传状态错误 · "+label);
}
let blocked=false;
const chunks:number[]=[];
const lane={
  readyState:"connecting",onopen(){},onmessage(_event:{data:unknown}){},close(){},
  send(value:string|ArrayBuffer) {
    if (blocked) throw Error("模拟通道繁忙");
    if (value instanceof ArrayBuffer) chunks.push(value.byteLength);
  },
};
class LocalPeer {
  iceGatheringState="complete";
  localDescription={sdp:sdp+local};
  createDataChannel(){return lane;}
  createOffer(){}
  setLocalDescription(){}
  setRemoteDescription(){lane.readyState="open";lane.onopen();}
  close(){}
}
const command=(value:object)=>lane.onmessage({data:JSON.stringify(value)});
const reports:Connection[]=[];
const status=()=>reports.at(-1)!;
const link=new DeviceLink(view=>reports.push(view));
check(!("window" in globalThis) && !("RTCPeerConnection" in globalThis),"请用 Node 运行");
Object.assign(globalThis,{window:globalThis,RTCPeerConnection:LocalPeer});
try {
  await link.create();
  const offer=parseInvite(status().outgoing!,"offer");
  await link.finish("zhan-link-1."+btoa(JSON.stringify({...offer,type:"answer"})));
  link.confirm();
  command({op:"match"});
  const file=new File([("x".repeat(1023)+"\n").repeat(16)+"x"],"两块.txt");
  blocked=true;
  await link.propose(file).then(()=>check(false,"失败后不应排队"),e=>check(e.message==="模拟通道繁忙","发送失败"));
  check(!status().sending,"失败后保留发送入口");
  blocked=false;
  await link.propose(file);
  const info=status().sending!;
  const {id,sha256}=info;
  check(!chunks.length && status().progress===undefined,"同意前不发送正文");
  command({op:"next",at:0,id});
  check(status().progress===0 && chunks.join()==="16384","首块未确认");
  command({op:"next",at:16384,id});
  check(status().progress===16384 && chunks.join()==="16384,1" && !status().sent,"末块待核验");
  command({op:"received",id,sha256});
  check(status().sent===info && !status().sending && status().progress===undefined,"核验后送达");
  command({op:"offer",file:{...info,id:crypto.randomUUID()}});
  blocked=true;
  rejects(()=>link.accept(true),"模拟通道繁忙");
  rejects(()=>link.accept(false),"模拟通道繁忙");
  blocked=false;
  link.accept(true);
  lane.onmessage({data:new ArrayBuffer(16384)});
  check(status().progress===16384 && !status().received,"未收齐不能下载");
  link.close();
  check(status().phase==="closed" && !status().incoming && !status().sent && !status().received,"中断清空副本和回执");
} finally {
  link.close();
  Reflect.deleteProperty(globalThis,"window");
  Reflect.deleteProperty(globalThis,"RTCPeerConnection");
}
