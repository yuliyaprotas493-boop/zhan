/** A progress result never delegates work. Keep the public projection minimal. */
import { shelfSession } from "./projectShelf.ts";
import type { stageERequest } from "./stageEClient.ts";

function assert(condition: unknown): asserts condition {
  if (!condition) throw new Error("个人页错误接受了工单进度");
}
const row = {id:"a".repeat(64), topicId:"d-"+"2".repeat(24), revision:2,
  title:"成员名册", phase:"recorded", link:"b".repeat(64), changed:true};
const stages = ["author","candidate","review","reviewClaimed","reviewHeld","reviewReply","reviewIssue","reviewUnresolved","receipt","processing"];
let lastPath = "", value:unknown = row;
let writes = 0;
const request:typeof stageERequest = async (path, _, body) => {
  if (body !== undefined) writes++;
  lastPath = path;
  return {status:200,body:{items:[value],blocked:0}};
};
const bind = shelfSession(()=>"desk",request,()=>{ writes++; });
const app = bind({mode:"personal",session:"d".repeat(32),followUps:true},true);
assert(app?.mode === "personal" && app.followUps);
const reader = app.followUps;
async function refused(item:unknown, simple=false) {
  value=item;
  let held=false;
  try { await reader.read(simple ? undefined : "progress"); } catch { held=true; }
  assert(held);
}
assert((await reader.read()).items[0].link === row.link && lastPath.endsWith("/follow-ups"));
assert(!(await reader.read("progress")).items[0].progress &&
  lastPath.endsWith("/follow-ups?view=progress"));
for (const step of stages) {
  const progress = {step,round:2};
  value = {...row,progress};
  const fresh = (await reader.read("progress")).items[0];
  assert(fresh.changed && fresh.progress?.step === step && fresh.progress.round === 2);
  assert(Object.isFrozen(fresh.progress));
  progress.round=1;
  assert(fresh.progress.round === 2);
  await refused({...row,progress},true);
  await refused({...row,progress,phase:"returned"});
  await refused({...row,progress,phase:"attention"});
  await refused({...row,progress,phase:"accepted"});
  for (const phase of ["queued","working"]) {
    value = {...row,progress,phase};
    const active = (await reader.read("progress")).items[0];
    assert(active.phase===phase && active.progress?.round===1 && active.progress.step===step);
  }
}
for (const extra of [{usage:0}, {decision:"pass"}, {answer:"原始答复"}]) {
  await refused({...row, progress:{step:"reviewUnresolved", round:1, ...extra}});
}
for (const progress of [null,{},[],false,{step:"review",round:"1"},{step:"review",round:0},
  {step:"author",round:3},{step:"accepted",round:1},{step:"review",round:1,original:"个人原话"}]) {
  await refused({...row,progress});
}
assert(writes === 0);
console.log("PASS 轮次与等待岗位逐项核对，拒收原话、混合状态或越界字段。未打开或派工。");
