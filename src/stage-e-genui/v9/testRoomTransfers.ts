/** Real browser-compatible File/Blob + WebCrypto primitives. No uploads or model calls. */
import { confirmed, page, prepare, verifiedBytes, type Receipt } from "./roomTransfers.ts";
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
