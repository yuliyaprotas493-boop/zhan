import {addCrewFiles,crewCounts,crewQuestion,crewQuestions,crewReply} from "./crew_results.ts";

function check(ok:unknown,why:string):asserts ok {if (!ok) throw Error(why);}
async function rejects(f:()=>Promise<unknown>) {
  let failed=false;
  try {await f();} catch {failed=true;}
  check(failed,"无效的文件未被拒绝");
}
// Source fields from the native zero-budget CLI response. No fabricated reply.
const denied={
  id:"20261230-124348-2c788b",ts:"2026-12-30T12:43:48+08:00",kind:"ask",
  member:"opencode-free",member_zh:"OpenCode免费",funding:"OpenCode 免费模型 (OPENCODE_FREE_MODEL 指定)",
  message:"读书会想用已有的书和场地办一场活动，给我一句建议",ok:false,reply:"[error] provider error",exit:1,
  duration_s:15.9,error:"[error] provider error",dispatchStarted:true,model:"zhan/Qwen3-4B-Q4_K_M",
  command:"opencode-free <private arguments>",stderr_tail:"",
};
const log=(...rows:unknown[])=>new File([rows.map(r=>JSON.stringify(r)).join("\n")+"\n"],"messages.jsonl");
const result=(row:typeof denied)=>new File([JSON.stringify(row,null,2)],row.id+".json");
const hash=await crewQuestion(new File([denied.message],"question.txt"));
check(hash==="231143d82b6dae04b978a59fb302dbeb6193da0db63f16354423898286895267","保留提问原件");
const left=await addCrewFiles(undefined,[log(denied)]);
const right=await addCrewFiles(undefined,[result(denied)]);
check(crewQuestions(left).questions.get(hash)?.[0].status==="缺结果原件","单份日志不足以确认回复");
check(crewQuestions(right).questions.get(hash)?.[0].status==="缺消息日志","单份结果不足以认领日志");
const joined=await addCrewFiles(left,[log(denied),result(denied),result(denied)]);
const rows=crewQuestions(joined).questions.get(hash)!;
check(joined.duplicate===2 && rows.length===1 && rows[0].status==="未回复","配对记录去重，拒绝无回复");
check(rows[0].member==="OpenCode" && rows[0].local && !rows[0].answer && rows[0].method==="单问","本机原生适配器");
check(crewCounts(rows).failed===1 && !crewCounts(rows).answered,"未生成回复不可计入成功");
for (const secret of [denied.id,denied.message,denied.reply,denied.funding,denied.command,denied.model])
  check(!JSON.stringify([...joined.pairs]).includes(secret),"仅保留标签与摘要");
const conflict=await addCrewFiles(joined,[result({...denied,reply:""})]);
check(crewQuestions(conflict).conflicts===1 && !crewQuestions(conflict).questions.size,"同编号内容冲突不得归属");
check(crewQuestions(joined).questions.size===1,"增量核对不修改先前的选择");
const contradicted={...denied,ok:true};
const uncertain=await addCrewFiles(undefined,[log(contradicted),result(contradicted)]);
check(crewQuestions(uncertain).questions.get(hash)?.[0].status==="待核对","成功标志与退出码冲突");
const different={...denied,id:"20261230-124348-2c788c",message:denied.message+"\n"};
const compare=await addCrewFiles(joined,[log(different)]);
check(crewQuestions(compare).questions.size===2,"换行不同的原文不能合并");
const doubled=JSON.stringify(denied).replace('"ok":false','"ok":true,"ok":false');
for (const file of [new File([doubled],"messages.jsonl"),new File(["{}"],"messages.jsonl"),
  new File([JSON.stringify(denied)],different.id+".json"),new File(["{}"],"receipt.json"),
  new File([],"messages.jsonl"),new File([new Uint8Array([255])],"messages.jsonl"),
  new File([" ".repeat(4*1024*1024+1)],"messages.jsonl"),log({...denied,member:"unknown"}),
  log({...denied,id:"bad-id"}),log({...denied,message:"\ud800"}),log({...denied,extra:{}})])
  await rejects(()=>addCrewFiles(undefined,[file]));
await rejects(()=>addCrewFiles(undefined,[log(denied)],()=>false));
// Structural checks only. These extra record kinds deliberately have no
// successful reply. The browser check uses the original two CLI receipts.
const steps=[
  ["handoff-draft","交接初稿","qoder-cn",{}],
  ["handoff-review","交接复核","gemini",{handoff_from:"qoder-cn"}],
  ["handoff-revise","交接修订","qoder-cn",{handoff_review_by:"gemini"}],
  ["template","模板提问","claude-code",{}],
  ["queue-bridge","队列问答","minimax-mcode",{queue_id:"private-queue",queue_from:"private-owner"}],
] as const;
for (const [kind,method,member,meta] of steps) {
  const sample={...denied,kind,member,...meta};
  const pair=await addCrewFiles(undefined,[log(sample),result(sample)]);
  const row=crewQuestions(pair).questions.get(hash)![0];
  check(row.method===method && row.status==="未回复" && !row.local && !row.answer,"历史步骤仅按原件核对");
  check(!JSON.stringify([...pair.pairs]).includes("private-"),"队列身份不能暴露");
  await rejects(()=>crewReply(row,new File([sample.reply],"reply.txt")));
  if (Object.keys(meta).length) {
    const missing={...denied,kind,member};
    const incomplete=await addCrewFiles(undefined,[log(missing),result(missing)]);
    check(crewQuestions(incomplete).questions.get(hash)![0].status==="待核对","缺交接或队列来源需核对");
  }
}
const skipped=await addCrewFiles(undefined,[log({...denied,kind:"unknown"})]);
check(skipped.excluded===1 && !skipped.pairs.size,"未知类型不计作回复");
console.log("CrewVela 配对、交接步骤、模板、队列、缺件、重复和冲突核对通过。");
