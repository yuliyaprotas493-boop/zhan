/** Run with Node 24. No files or credentials may come from the browser. */
import { shelfSession, type VersionRef } from "./projectShelf.ts";
import type { stageERequest } from "./stageEClient.ts";

function check(ok: unknown): asserts ok {
  if (!ok) throw new Error("签收版来源、范围或授权不一致。");
}
async function refused(task:Promise<unknown>) {
  try { await task; } catch { return; }
  throw new Error("不应允许此续修操作。");
}
const session="1".repeat(32), title="使用说明", child="使用说明 · 续修";
const id="1".repeat(64), preview="2".repeat(64);
const ref:VersionRef={goal:"g-012345abcd",trial:"3".repeat(64),capsuleSha256:"4".repeat(64)};
const origin={...ref,id:"5".repeat(64),title,trialArchiveSha256:"6".repeat(64)};
const engineer={member:"local-text-editor",family:"rust-text-edit-v1",public_key:"01".repeat(32),
  instance:"engineer-72cd6e8422c407fb6d098690f1130b7d"};
const reviewer={member:"local-text-auditor",family:"python-text-check-v1",public_key:"02".repeat(32),
  instance:"reviewer-75877bb41d393b5fb8455ce60ecd8dda"};
const plan={title:child,engineer,reviewer,id,preview,basedOn:origin,remaining:1,orders:1,
  files:[{path:"说明.md",sha256:"9".repeat(64),size:80}]};
const ordinary={commissioned:true,orders:2,files:1,sources:1,model:"受托工程作者",calls:0} as const;
const local={...ordinary,localText:true} as const;
const grant={session,mode:"project",title,versioning:true,continueWork:true};
const desk={mode:"personal",session};
const calls:{op:string;payload:unknown}[]=[], pages:string[]=[];
let patch:Record<string,unknown>={};
const request:typeof stageERequest=async (path,_,payload)=>{
  const op=path.split("/project-shelf/")[1];
  calls.push({op,payload});
  if(op==="versions/create")return {status:200,body:{launch:"http://127.0.0.1:55431/stage-e-genui.html#launch="+"r".repeat(43)}};
  check(op==="versions/preview" || op===id);
  return {status:200,body:structuredClone({...plan,...patch})};
};
const bind=shelfSession(()=>"current",request,url=>pages.push(url));
check(!bind(grant,false,ordinary));
check(!bind({...desk,versioning:true},true));
check(!bind({...grant,versioning:false},false,local));
check(!bind({...grant,basedOn:origin},false,local));
const initial=bind(grant,false,local);
check(initial?.mode==="project" && initial.version && !initial.basedOn);
const start=initial.version;
for (const name of [title,""," 有空格","../目录","a".repeat(41)]) await refused(start.preview(ref,name));
await refused(start.preview({...ref,goal:"x"},child));
await refused(start.preview({...ref,trial:"x"},child));
await refused(start.preview({...ref,capsuleSha256:"x"},child));
await refused(start.preview({...ref,files:[]} as VersionRef,child));
check(!calls.length);
for (patch of [
  {basedOn:undefined},{basedOn:{...origin,title:"别的工程"}},{orders:3},{remaining:0},{title:"未核对"},
  {basedOn:{...origin,id}},{basedOn:{...origin,goal:"g-112345abcd"}},
  {basedOn:{...origin,capsuleSha256:"c".repeat(64)}},{basedOn:{...origin,trial:"f".repeat(64)}},
  {basedOn:{...origin,trialArchiveSha256:"?"}},{basedOn:{...origin,auth:"bad"}},
  {engineer:{...engineer,public_key:"3".repeat(64)}},{contents:[]},
]) await refused(start.preview(ref,child));
patch={};
const offer=await start.preview(ref,child);
check(Object.isFrozen(offer) && Object.isFrozen(offer.basedOn) && Object.isFrozen(offer.files));
await refused(start.open({...offer}));
const newer=bind({...grant,session:"a".repeat(32)},false,local);
check(newer?.mode==="project" && newer.version);
await refused(start.open(offer));
await refused(newer.version.open(offer));
check(calls.every(c=>c.op==="versions/preview" && JSON.stringify(c.payload)===JSON.stringify({session,...ref,title:child})));
const previewed=await newer.version.preview(ref,child);
await newer.version.open(previewed);
await refused(newer.version.open(previewed));
check(pages.length===1 && calls.at(-1)?.op==="versions/create" &&
  JSON.stringify(calls.at(-1)?.payload)===JSON.stringify({session:"a".repeat(32),...ref,title:child,preview}));
const shelf=bind(desk,true);
check(shelf?.mode==="personal" && (await shelf.inspect(id)).basedOn?.trial===ref.trial);
const v2=bind({...grant,title:child,basedOn:origin},false,{...local,orders:1});
check(v2?.mode==="project" && v2.version && Object.isFrozen(v2.basedOn) && v2.basedOn?.goal===ref.goal);
const competing=shelfSession(()=>"current",async (path,token,data)=>
  path.endsWith("/versions/create") ? {status:409,body:{switchBusy:true}} : request(path,token,data),
  url=>pages.push(url))(grant,false,local);
check(competing?.mode==="project" && competing.version);
const duplicate=await competing.version.preview(ref,child);
const message=await competing.version.open(duplicate).then(()=>"",(error:Error)=>error.message);
check(message.includes("正在切换工作区") && pages.length===1);
console.log("PASS 续修只接受已核对的来源与新工程名，拒绝改包、跨会话和重复确认。");
