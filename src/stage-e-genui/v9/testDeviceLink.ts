import {checkLocalAddresses,parseInvite} from "./deviceLink.ts";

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
