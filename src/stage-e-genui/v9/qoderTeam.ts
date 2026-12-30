import {decode} from "./externalIntake.ts";
import {amount} from "./focusBill.ts";
import type {FundingRow} from "./fundingView";

type RecordFields=Record<string,unknown>;
function verify(ok:unknown):asserts ok {if(!ok)throw Error("未能核对组织额度原件。");}
function fields(v:unknown,expected:string) {
  verify(v && typeof v==="object" && !Array.isArray(v) &&
    Object.keys(v).sort().join(" ")===expected.split(" ").sort().join(" "));
  return v as RecordFields;
}
function utc(value:unknown) {
  verify(typeof value==="string" && /^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(?:\.\d{6})?\+00:00$/.test(value));
  const ms=Date.parse(value);
  verify(Number.isFinite(ms) && new Date(ms).toISOString().slice(0,19)===value.slice(0,19));
  return value.slice(0,-6).replace("T"," ");
}
function points(v:unknown) {
  verify(typeof v==="number" && v>=0 && v<=Number.MAX_SAFE_INTEGER);
  return amount(String(v),1);
}

// The issuer provides reset boundaries, never a capture time. Keep this
// historical organizational report apart from personal live quota and balances.
export async function teamReport(file:File) {
  verify(file.name==="qoder-team.json" && file.size>0 && file.size<=8192);
  const doc=fields(decode(new TextDecoder("utf-8",{fatal:true}).decode(await file.arrayBuffer())),
    "schema fetched_at stale providers pending");
  verify(doc.schema==="zhan.qoder-team/v1" && doc.fetched_at===null && doc.stale===true &&
    Array.isArray(doc.providers) && doc.providers.length===1);
  const row=fields(doc.providers[0],"provider ok status period_start period_end lanes");
  verify(row.provider==="qoder-team" && Array.isArray(row.lanes));
  const start=utc(row.period_start), end=utc(row.period_end);
  verify(start<end);
  const rows:FundingRow[]=[];
  const active=row.status==="ok";
  const pending=fields(doc.pending,active?"":"qoder-team");
  if (!active) {
    verify(row.ok===false && row.status==="restricted" && pending["qoder-team"]==="组织已限制该成员使用服务" &&
      !row.lanes.length);
    return {start,end,rows};
  }
  verify(row.ok===true && row.lanes.length>=2 && row.lanes.length<=4);
  const order=row.lanes.map(v=>v?.window).join(",");
  verify(/^plan,(?:resource,)?total(?:,shared)?$/.test(order));
  let used=0n,total=0n;
  for(const entry of row.lanes) {
    const shared=entry.window==="shared",unlimited=shared&&entry.unlimited===true;
    fields(entry,unlimited?"window used unlimited":"window used total");
    const taken=points(entry.used),limit=unlimited?undefined:points(entry.total);
    verify(limit===undefined || limit>=taken);
    if(entry.window==="total")verify(taken===used && limit===total);
    else if(!shared){used+=taken;total+=limit!;}
    const labels={plan:"套餐",resource:"资源包",total:"成员合计",shared:"团队共享"};
    rows.push({name:labels[entry.window as keyof typeof labels],
      value:`已用 ${entry.used} · ${unlimited?"无上限":"上限 "+entry.total}`,at:null,
      note:shared?"单列，不计入成员合计":""});
  }
  return {start,end,rows};
}
