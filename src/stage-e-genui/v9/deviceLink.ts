import {checkedOriginal, validInfo, type FileInfo} from "./roomTransfers.ts";

// A single disposable data channel, without signalling, relay or discovery services.
// Peer codes contain temporary connection data. Never log or persist them.
type Role="offer"|"answer";
type Invite={pair:string;until:number;type:Role;sdp:string};
type Offer=FileInfo & {id:string};
type Draft={info:Offer; bytes:ArrayBuffer};
type Incoming={info:Offer; bytes?:Uint8Array<ArrayBuffer>;at:number};
type Phase="ready"|"preparing"|"inviting"|"joining"|"checking"|"connected"|"closed";
export type Connection={
  phase:Phase; outgoing?:string; compare?:string; local?:boolean; remote?:boolean;
  warning?:string; until?:number; progress?:number; notice?:string;
  incoming?:Offer; sent?:Offer; received?:File; sending?:Offer; verifying?:boolean;
};
const prefix="zhan-link-1.";
const idle=20*60_000, lifetime=4*60_000, chunk=16*1024;
const validId=(s:unknown)=>typeof s==="string" && /^[a-f0-9-]{36}$/.test(s);
const error="配对资料无效或已过期，请让对方重新发起。";
const disconnected="连接已中断。未收到完整校验结果的文件不算送达。";
function check(ok:unknown,msg=error):asserts ok {
  if (!ok) throw new Error(msg);
}

function withinLAN(name:string) {
  return /^[a-zA-Z0-9-]{1,120}\.local\.?$/.test(name) ||
    /^(?:10\.|127\.|169\.254\.|192\.168\.|172\.(?:1[6-9]|2\d|3[01])\.)/.test(name) && /^(\d{1,3}\.){3}\d{1,3}$/.test(name) ||
    /^(?:::1|f[cd][a-f0-9]{2}:[0-9a-f:]+|fe[89ab][0-9a-f]:[0-9a-f:]+)$/i.test(name);
}

// A browser may finish ICE without exposing any host addresses. That is
// different from malformed peer data and cannot be fixed by relaying it.
export function checkLocalAddresses(sdp:string,state:RTCIceGatheringState) {
  check(/^a=candidate:/m.test(sdp),state==="complete"
    ? "本机浏览器没有提供同网地址。即使连着同一局域网，浏览器或网络也可能限制直连。"
    : "等待本机同网地址超时。请检查局域网连接，或改用离线文件互传。");
}

export function parseInvite(input:string,role:Role,at=Date.now()):Invite {
  check(input.length<32_768 && input.startsWith(prefix));
  let copy:Invite;
  try { copy=JSON.parse(atob(input.slice(prefix.length))); }
  catch {throw new Error(error);}
  check(copy && Object.keys(copy).sort().join()==="pair,sdp,type,until" && validId(copy.pair) &&
        copy.type===role && Number.isSafeInteger(copy.until) && copy.until>at && copy.until<=at+lifetime+60_000 &&
        typeof copy.sdp==="string" && copy.sdp.length<=20_480 && !copy.sdp.includes("\0"));
  const lines=copy.sdp.split(/\r?\n/);
  const media=lines.filter(x=>x.startsWith("m="));
  check(media.length===1 && /^m=application \d+ UDP\/DTLS\/SCTP webrtc-datachannel$/.test(media[0]));
  check(lines.some(l=>/^a=fingerprint:sha-256 [a-f0-9:]{95}$/i.test(l)));
  const candidates=lines.filter(l=>l.startsWith("a=candidate:"));
  check(candidates.length>0,"这份配对资料缺少同网地址，请让对方重新发起。");
  check(candidates.length<=48);
  for (const line of candidates) {
    const words=line.split(" ");
    check(words[6]==="typ" && words[7]==="host" && withinLAN(words[4]),
          "仅支持同一局域网的直连邀请。");
  }
  for (const line of lines.filter(l=>l.startsWith("c="))) {
    const address=line.trim().split(" ").at(-1);
    check(address && (address==="0.0.0.0" || address==="::" || withinLAN(address)));
  }
  return {pair:copy.pair,until:copy.until,type:role,sdp:copy.sdp};
}

async function matchCode(offer:string,answer:string) {
  const bytes=await crypto.subtle.digest("SHA-256",new TextEncoder().encode(offer+"\n"+answer));
  const code=[...new Uint8Array(bytes).slice(0,5)].map(n=>n.toString(16).padStart(2,"0")).join("").toUpperCase();
  return code.slice(0,5)+" "+code.slice(5);
}

export class DeviceLink {
  private pc?:RTCPeerConnection;
  private lane?:RTCDataChannel;
  private pending?:Draft;
  private inbox?:Incoming;
  private counter?:number;
  private expiry=0;
  private ack=0;
  private offer="";
  private timer=0;
  private finishGather?:()=>void;
  private verification="";
  private state:Connection={phase:"ready"};
  private report:(s:Connection)=>void;
  constructor(report:(s:Connection)=>void) {this.report=report;}

  private patch(delta:Partial<Connection>) {
    if (this.state.phase==="closed") return;
    this.state={...this.state,...delta};
    this.report(this.state);
  }
  close(note="已断开，配对和临时文件已清空。") {
    if (this.state.phase==="closed") return;
    clearTimeout(this.timer);
    clearTimeout(this.counter);
    this.finishGather?.();
    this.state={phase:"closed",notice:note};
    this.offer=this.verification="";
    this.inbox=this.pending=undefined;
    this.lane?.close();
    this.pc?.close();
    this.report(this.state);
  }
  private lifetime(until:number) {
    clearTimeout(this.timer);
    this.expiry=until;
    this.timer=window.setTimeout(()=>this.close("连接已到期，请重新配对。"),Math.max(1,until-Date.now()));
    this.patch({until});
  }
  private deadline() {
    clearTimeout(this.counter);
    this.counter=window.setTimeout(()=>this.close("等待文件确认超时，已断开。"),90_000);
  }
  private open() {
    check(this.pc && this.state.phase!=="closed" && this.expiry>Date.now());
  }
  private ready() {
    this.open();
    check(this.state.phase==="connected" && this.state.local && this.state.remote && this.lane?.readyState==="open");
  }
  private send(value:object) {
    this.open();
    check(this.lane?.readyState==="open");
    this.lane.send(JSON.stringify(value));
  }
  private async setup(input?:Invite) {
    check(this.state.phase==="ready");
    this.patch({phase:"preparing"});
    const pc=new RTCPeerConnection({iceServers:[],bundlePolicy:"max-bundle"});
    this.pc=pc;
    const pair=input?.pair || crypto.randomUUID(),until=input?.until || Date.now()+lifetime;
    this.lifetime(until);
    pc.onconnectionstatechange=()=>{
      if (["closed","disconnected","failed"].includes(pc.connectionState)) this.close(disconnected);
    };
    if (input) {
      pc.ondatachannel=({channel})=>{
        if (this.lane || channel.label!=="zhan.file.v1") {channel.close();this.close(disconnected);}
        else this.attach(channel);
      };
      await pc.setRemoteDescription({type:input.type,sdp:input.sdp});
    } else this.attach(pc.createDataChannel("zhan.file.v1",{ordered:true}));
    this.open();
    const local=input ? await pc.createAnswer() : await pc.createOffer();
    this.open();
    await pc.setLocalDescription(local);
    if (pc.iceGatheringState!=="complete") {
      await new Promise<void>(resolve=>{
        const wait=window.setTimeout(resolve,6500);
        this.finishGather=()=>{clearTimeout(wait);resolve();};
        pc.onicegatheringstatechange=()=>{if(pc.iceGatheringState==="complete") this.finishGather?.();};
      });
      pc.onicegatheringstatechange=null;
      this.finishGather=undefined;
    }
    this.open();
    const sdp=pc.localDescription?.sdp;
    check(sdp);
    checkLocalAddresses(sdp,pc.iceGatheringState);
    const type=input ? "answer":"offer";
    const copy=prefix+btoa(JSON.stringify({type,pair,until,sdp}));
    parseInvite(copy,type);
    return copy;
  }
  async create() {
    const copy=await this.setup();
    this.open();
    this.offer=copy;
    this.patch({phase:"inviting",outgoing:copy});
  }
  async join(copy:string) {
    const invitation=parseInvite(copy,"offer");
    const reply=await this.setup(invitation);
    this.verification=await matchCode(copy,reply);
    this.open();
    this.patch({phase:"joining",outgoing:reply});
  }
  validateReply(copy:string) {
    this.open();
    check(this.state.phase==="inviting");
    const original=parseInvite(this.offer,"offer");
    const reply=parseInvite(copy,"answer");
    check(reply.pair===original.pair && reply.until===original.until,"这份回应与当前邀请不符，请重新核对。");
    return reply;
  }
  async finish(copy:string) {
    const reply=this.validateReply(copy);
    check(this.pc);
    this.verification=await matchCode(this.offer,copy);
    this.open();
    this.patch({phase:"joining",outgoing:undefined});
    await this.pc.setRemoteDescription({type:reply.type,sdp:reply.sdp});
  }

  private attach(channel:RTCDataChannel) {
    this.lane=channel;
    channel.binaryType="arraybuffer";
    channel.onclose=channel.onerror=()=>this.close(disconnected);
    const opened=()=>{
      if (this.state.phase==="closed") {channel.close();return;}
      channel.onopen=null;
      if (!this.verification || this.expiry<=Date.now()) {this.close(disconnected);return;}
      this.offer="";
      this.patch({phase:"checking",outgoing:undefined,compare:this.verification});
    };
    channel.onopen=opened;
    if (channel.readyState==="open") opened();
    channel.onmessage=e=>{
      void this.receive(e.data).catch(()=>this.close("收到不匹配的资料，已停止传输并断开。"));
    };
  }
  private agree() {
    if (this.state.local && this.state.remote && this.state.phase==="checking") {
      this.lifetime(Date.now()+idle);
      this.patch({phase:"connected",compare:undefined,notice:"已配对。只有你选定并确认发送的文件才会离开本机。"});
    }
  }
  confirm() {
    check(this.state.phase==="checking" && !this.state.local);
    this.send({op:"match"});
    this.patch({local:true});
    this.agree();
  }
  async propose(file:File) {
    this.ready();
    check(!this.inbox && !this.pending && !this.state.verifying);
    const {info,raw}=await checkedOriginal(file);
    this.ready();
    check(!this.inbox && !this.pending);
    const offer={...info,id:crypto.randomUUID()};
    // A synchronous send failure must leave the same user action available.
    this.send({op:"offer",file:offer});
    this.pending={info:offer,bytes:raw};
    this.ack=0;
    this.deadline();
    this.patch({sending:offer,progress:undefined,notice:"已发送文件名、长度和摘要，等对方接受。"});
  }
  accept(yes:boolean) {
    this.ready();
    check(this.inbox && !this.inbox.bytes && !this.state.verifying);
    const {info}=this.inbox;
    if (yes) {
      const bytes=new Uint8Array(info.size);
      this.send({op:"next",id:info.id,at:0});
      this.inbox.bytes=bytes;
      this.deadline();
      this.patch({progress:0,notice:"正在接收文件…"});
    } else {
      this.send({op:"declined",id:info.id});
      clearTimeout(this.counter);
      this.inbox=undefined;
      this.patch({incoming:undefined,notice:"已拒绝，本机没有接收文件正文。"});
    }
  }
  private async receive(value:unknown) {
    this.open();
    if (value instanceof ArrayBuffer) {
      this.ready();
      const entry=this.inbox;
      check(entry?.bytes && !this.state.verifying);
      const {bytes,info}=entry;
      check(value.byteLength===Math.min(chunk,info.size-entry.at) && value.byteLength>0);
      bytes.set(new Uint8Array(value),entry.at);
      entry.at+=value.byteLength;
      this.deadline();
      this.patch({progress:entry.at});
      if (entry.at<info.size) {
        this.send({op:"next",id:info.id,at:entry.at});
        return;
      }
      this.patch({verifying:true,notice:"正在核对文件格式与摘要…"});
      const file=new File([bytes.buffer],info.name,{type:"application/octet-stream"});
      const verified=await checkedOriginal(file);
      this.ready();
      check(this.inbox===entry && info.sha256===verified.info.sha256);
      this.inbox=undefined;
      clearTimeout(this.counter);
      this.send({op:"received",id:info.id,sha256:info.sha256});
      this.patch({incoming:undefined,progress:undefined,verifying:false,received:file,notice:"原件已核对。请在断开前保存到本机。"});
      return;
    }
    check(typeof value==="string" && value.length<2048);
    const command=JSON.parse(value);
    if (command.op==="match") {
      check(this.state.phase==="checking" && !this.state.remote);
      this.patch({remote:true});
      this.agree();
      return;
    }
    this.ready();
    if (command.op==="offer") {
      const f=command.file;
      validInfo(f);
      check(validId(f.id));
      if (this.inbox || this.pending || this.state.received) {
        this.send({op:"declined",id:f.id,reason:this.state.received?"retained":"busy"});
        return;
      }
      this.inbox={info:{id:f.id,name:f.name,size:f.size,sha256:f.sha256},at:0};
      this.deadline();
      this.patch({incoming:this.inbox.info,notice:"对方想发来文件。请先核对名称和大小。"});
      return;
    }
    const outgoing=this.pending;
    check(outgoing && outgoing.info.id===command.id);
    if (command.op==="declined") {
      check(this.ack===0);
      const notice=command.reason==="retained" ? "对方未接收，请等对方保存并移除上一份副本，再发一次。" :
        command.reason==="busy" ? "对方未接收，另一份文件正在传输，请稍后再发。" :
        "对方未接收，本次没有发送文件正文。";
      this.patch({sending:undefined,progress:undefined,notice});
    } else if (command.op==="next") {
      check(this.lane && command.at===this.ack && this.ack<outgoing.info.size);
      this.deadline();
      // Receiver-driven flow control bounds the outstanding data to one 16 KiB chunk.
      const end=Math.min(this.ack+chunk,outgoing.info.size);
      this.lane.send(outgoing.bytes.slice(this.ack,end));
      this.ack=end;
      // next.at is the peer's byte count. The final chunk needs a verified receipt.
      this.patch({progress:command.at,notice:end===outgoing.info.size ?
        "文件已发出，等待对方校验原件。" : "正在发送文件…"});
      return;
    } else {
      check(command.op==="received" && this.ack===outgoing.info.size && command.sha256===outgoing.info.sha256);
      this.patch({sent:outgoing.info,sending:undefined,progress:undefined,notice:"对方已确认收到并核对原件，是否保存由对方决定。"});
    }
    this.pending=undefined;
    clearTimeout(this.counter);
  }
  forget() {
    this.patch({received:undefined,notice:"已从本页移除接收副本。"});
  }
}
