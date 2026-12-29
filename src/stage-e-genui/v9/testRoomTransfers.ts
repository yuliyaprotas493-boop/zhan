/** Real browser-compatible File/Blob + WebCrypto primitives. No uploads or model calls. */
import { confirmed, downloadOriginal, memberLabel, recipientLabel, transferAccess, page, prepare, quotable, transferDraft, transferLines, verifiedBytes, type Receipt } from "./roomTransfers.ts";
import type { Topic } from "./conversationClient";

function check(ok:boolean, why:string) {
  if (!ok) throw new Error(why);
}
async function rejects(work:()=>unknown, why:string) {
  try {await work();} catch {return;}
  throw new Error(why);
}

const id=crypto.randomUUID();
const room:Topic={id:crypto.randomUUID(),kind:"group",title:"讨论",revision:0,people:["a","b","c"]};
const original=new File(["\ufeff原件\r\n含空格  \n"],"材料.md",{type:"text/markdown"});
const file=await prepare(original);
const info={name:file.name,sha256:file.sha256,size:file.size};
const recipients=[{actor:"b",name:"同名",verified:null},{actor:"a",name:"同名",verified:null}];
const receipt:Receipt={...info,id,turn:1,at:1234,recipients,source:null};
const result={version:1,actionAllowed:false,room:room.id,session:crypto.randomUUID(),revision:1,
  archived:false,rows:[receipt],next:null,receipt};
const expected={file,to:["b","a"]};
check(confirmed(result,room,id,expected)===receipt,"核对有序收件名单和原始字节");
check(confirmed({...result,receipt:null},room,id)===null,"待核请求在数据库中确实未登记");
check(page(result,room).rows.length===1,"收件列表");
await rejects(()=>page({...result,rows:[receipt,receipt]},room),"拒绝重复项");
await rejects(()=>page({...result,room:crypto.randomUUID()},room),"拒绝其他话题");
await rejects(()=>page({...result,actionAllowed:true},room),"不得隐式取得行动权");
await rejects(()=>confirmed({...result,receipt:null},room,id,expected),"空回执不等于发送成功");
await rejects(()=>confirmed(result,room,id,{...expected,to:["a","b"]}),"同名成员不可错配");
await rejects(()=>confirmed(result,room,crypto.randomUUID(),expected),"拒绝过期请求");
await rejects(()=>confirmed(result,room,id,{...expected,file:{...file,size:file.size+1}}),"长度变化");
const transfer={...result,bytes:file.bytes,proof:crypto.randomUUID(),actor:"a"};
const found=await verifiedBytes(transfer,room,receipt,"a");
check(found.proof===transfer.proof && found.file.size===original.size &&
  new Uint8Array(await found.file.arrayBuffer()).join()===new Uint8Array(await original.arrayBuffer()).join(),
  "BOM、回车、空格和换行均保留");
await rejects(()=>verifiedBytes({...transfer,bytes:"AA"+file.bytes.slice(2)},room,receipt,"a"),"下载内容被替换");
await rejects(()=>verifiedBytes({...transfer,actor:"c"},room,receipt,"c"),"不向非收件人提供下载");
await rejects(()=>verifiedBytes({...transfer,actor:"b"},room,receipt,"a"),"不串用取回凭据");
await rejects(()=>verifiedBytes({...transfer,proof:""},room,receipt,"a"),"拒绝空凭据");
for (const unusable of [new File([""],"空.md"),new File(["123"],".env.txt"),
  new File(["x"],"x/y.txt"),new File(["text"],"图片.png"),new File(["password=示意"],"材料.txt"),
  new File(["x".repeat(4097)],"长文.txt"),new File(["x".repeat(512*1024+1)],"过大.pdf")])
  await rejects(()=>prepare(unusable),"拒绝不受支持的输入");
const binary=new File([Uint8Array.of(137,80,78,71,13,10,26,10),new Uint8Array(512*1024-8)],"图.png");
const maximum=await prepare(binary);
check(maximum.size===512*1024 && maximum.bytes.length<900000,"最大文件不会超过单次请求上限");
console.log("通过：上传前校验、回执绑定、跨话题拒绝、原件取回、摘要校验和规模限制。");

const current={...room,revision:result.revision};
const lines=await transferLines(transfer,current,receipt,"a",result.session);
check(lines.join("|")==="原件|含空格  |","按 UTF-8 原始行号读取，BOM 与换行按既有浏览器规则处理");
check(quotable(receipt) && !quotable({...receipt,name:"照片.png"}),"仅文本支持引用");
const draft=transferDraft(current,receipt,"a",lines,new Set([1,0]));
check(draft.actor==="a" && draft.room===current.id && draft.id===receipt.id && draft.revision===current.revision &&
  draft.text.includes(receipt.sha256) && draft.text.includes("同名（话题第 1 位）") &&
  draft.text.startsWith("《材料.md》第 1–2 行\n> 原件\n> 含空格  ") && !draft.text.includes(transfer.proof),
  "引用绑定收件人而非显示名，保留出处、次序和空格，不带取回证明");
check(recipients.every(p=>p.verified===null),"预览和生成草稿不改变取回状态");
const another=await prepare(new File(["甲\n未选择\n丙"],"材料.md"));
const other={...receipt,id:crypto.randomUUID(),size:another.size,sha256:another.sha256};
const otherLines=await transferLines({...transfer,receipt:other,actor:"b",bytes:another.bytes},current,other,"b",result.session);
const selection=transferDraft(current,other,"b",otherLines,new Set([2,0]));
check(selection.text.includes("第 1 行\n> 甲\n\n《材料.md》第 3 行\n> 丙") &&
  !selection.text.includes("未选择") && selection.text.includes("话题第 2 位"),"不连续选段各有出处，同名收件箱可区分");
for (const change of [{session:crypto.randomUUID()},{revision:2},{archived:true},{actor:"b"},
  {receipt:{...receipt,at:500}},{receipt:{...receipt,recipients:recipients.slice(1)}},
  {receipt:{...receipt,recipients:[...recipients].reverse()}},{receipt:{...receipt,source:{id,actor:"c",name:"别人"}}},
  {bytes:file.bytes.slice(0,-4)+"AAAA"}])
  await rejects(()=>transferLines({...transfer,...change},current,receipt,"a",result.session),"拒绝过期会话、归档、换人、转交来源或字节变化");
for (const bad of [new Set([2]),new Set([0,-1]),new Set([3]),new Set([0.5]),new Set<number>()])
  await rejects(()=>transferDraft(current,receipt,"a",lines,bad),"拒绝空白及无效行号");
await rejects(()=>transferDraft(current,receipt,"a",["字".repeat(1200)],new Set([0])),"出处计入 1200 字上限");
await rejects(()=>transferDraft(current,receipt,"c",lines,new Set([0])),"非收件人不得引用");
for (const bytes of [new Uint8Array([255,255]),new TextEncoder().encode("password=example")]) {
  const rawHash=await crypto.subtle.digest("SHA-256",bytes);
  const sha256=[...new Uint8Array(rawHash)].map(x=>x.toString(16).padStart(2,"0")).join("");
  const bad={...receipt,sha256,size:bytes.byteLength};
  await rejects(()=>transferLines({...transfer,receipt:bad,bytes:btoa(String.fromCharCode(...bytes))},
    current,bad,"a",result.session),"即使摘要正确也不引用无效 UTF-8 或疑似凭据");
}
console.log("通过：原件选段、同名收件人、原行号、字节与权限变化、内容和篇幅限制。");

const sole={...receipt,recipients:[recipients[0]]};
check(memberLabel(current,"a","同名")==="同名（话题第 1 位）" &&
  recipientLabel(current,sole,"b")==="同名（话题第 2 位）" &&
  recipientLabel(current,sole,"b","新名字")==="同名（话题第 2 位），现名 新名字" &&
  transferDraft(current,sole,"b",lines,new Set([0]),"新名字").text.includes("同名（话题第 2 位），现名 新名字"),
  "勾选、单收件回执、改名后的选段均按话题原位次标识");
const scope={room:current,visible:true,archived:false,responding:false,connection:result.session};
check(transferAccess(scope,result).send && transferAccess(scope,result).read,"当前收件箱允许读写");
for (const changes of [{archived:true},{visible:false},{connection:undefined},{connection:crypto.randomUUID()},
                       {room:{...current,revision:2}}]) {
  const state=transferAccess({...scope,...changes},result);
  check(!state.read && !state.send,"归档、隐藏、连接或话题变化禁用收发");
}
check(!transferAccess({...scope,responding:true},result).send && !transferAccess({...scope,blocked:true},result).send &&
  !transferAccess(scope,{...result,archived:true}).read,"回复过程中禁止投递，已归档回执不可读取");

const confirmation={...result,receipt:{...receipt,recipients:recipients.map(r=>r.actor==="a" ? {...r,verified:5678} : r)}};
for (const hideAt of ["fetch","confirm","never"]) {
  let visible=true;
  const requests:string[]=[];
  const download=await downloadOriginal(async fields=>{
    const op=String(fields.op);
    requests.push(op);
    await Promise.resolve();
    if (op===hideAt) visible=false;
    return op==="fetch" ? transfer : confirmation;
  },()=>visible,current,receipt,"a",result.session);
  check(!!download===(hideAt==="never"),"切页后不得触发下载");
  check(requests.join(",")===(hideAt==="fetch" ? "fetch" : "fetch,confirm"),"切页后不发新的确认、不重发已提交动作");
}
for (const changes of [{session:crypto.randomUUID()},{archived:true},{revision:2}]) {
  const calls:unknown[]=[];
  await rejects(()=>downloadOriginal(async fields=>{calls.push(fields.op);return {...transfer,...changes};},
    ()=>true,current,receipt,"a",result.session),"取回响应的会话、归档和版本也须核对");
  check(calls.join(",")==="fetch","过期原件不提交确认");
  await rejects(()=>downloadOriginal(async fields=>fields.op==="fetch" ? transfer : {...confirmation,...changes},
    ()=>true,current,receipt,"a",result.session),"过期确认不能继续下载");
}
console.log("通过：切页停用、回复中禁投递、归档与会话变化拦截、单收件人与改名消歧。");
