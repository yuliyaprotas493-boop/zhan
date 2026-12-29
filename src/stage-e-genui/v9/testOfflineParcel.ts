import {requestParcel,readAddress,packFile,receiveFile,codeOf} from "./offlineParcel.ts";
function check(ok:boolean) { if (!ok) throw new Error("离线文件验收未通过"); }
async function reject(attempt:()=>Promise<unknown>) {
  try { await attempt(); } catch { return; }
  throw new Error("应当拒绝这次读取");
}

const a=await requestParcel(), b=await requestParcel();
const target=await readAddress(a.request);
check(!a.privateKey.extractable && !b.privateKey.extractable && a.address.id===target.id);
check(codeOf(target)!==codeOf(b.address) && !/private/i.test(await a.request.text()));
const file=new File(["器材交接\r\n展板 A12，留存原件。\n"],"展板交接.md",{type:"application/octet-stream"});
const {parcel,info}=await packFile(target,file);
const raw=await parcel.text();
check(!raw.includes("展板") && !raw.includes(file.name) && raw.split(".").length===5);
const verified=await receiveFile(a,parcel);
check(verified.file.name===file.name && await verified.file.text()===await file.text() && info.sha256===verified.info.sha256);
await reject(()=>receiveFile(b,parcel));
await reject(()=>receiveFile(a,new File([raw.slice(0,-39)],"缺页.jwe")));
await reject(()=>packFile({...target,until:Date.now()-1},file));
await reject(()=>packFile(target,new File(["private"],"API-key.txt")));
await reject(()=>packFile(target,new File([new Uint8Array(530000)],"清单.png")));
await reject(()=>packFile(target,new File([new Uint8Array([2,0,255])],"清单.md",{type:"application/octet-stream"})));
await reject(()=>packFile(target,new File(["password=example"],"清单.md",{type:"application/octet-stream"})));
const max=new Uint8Array(512*1024);
max.set([137,80,78,71,13,10,26,10]);
const image=await packFile(target,new File([max],"上限.png"));
check((await receiveFile(a,image.parcel)).file.size===max.length);
console.log("离线收件申请、内容校验、错收件人、过期、残缺、文件限制与上限复核通过");
