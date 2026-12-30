export type FundingRow = {name:string;value:string;note:string;at:number|null};
export type FundingGroup = {title:string;rows:FundingRow[]};
const reasons = {
  snapshot:"", historical:"历史快照，时效待核对", failed:"旧版采集失败，无法核对",
  missing:"所选来源没有这份快照", invalid:"快照不可用，请核对内容与权限",
};
export type Source = {state:keyof typeof reasons;at:number|null;validUntil?:number;groups:FundingGroup[]};
type Line={line:number;person:number;amount:string;credit:boolean;channel:string;model:string;at:number|null};
export type Ledger={sha256:string;entries:Line[];checks:FundingRow[];people:FundingRow[]};
type Funding = {version:1;actionAllowed:false;readAt:number;matchScope?:string;ledger?:Ledger} &
  ({connected:false}|{connected:true;quota:Source;cost:Source});

const date = (v:number|null) => v===null || Number.isSafeInteger(v) && Math.abs(v)<8.64e15;
const text = (v:string,allowEmpty=false) => typeof v==="string" && v.length<=192 && (allowEmpty || !!v.trim());
const row = (r:FundingRow)=>r && text(r.name) && text(r.value) && text(r.note,true) && date(r.at);
function valid(s:Source) {
  return s && typeof s.state==="string" && Object.hasOwn(reasons,s.state) && date(s.at) &&
    (s.validUntil===undefined || s.state==="snapshot" && s.at!==null && date(s.validUntil) && s.validUntil>s.at && s.validUntil<=s.at+900_000) &&
    (s.state!=="snapshot" || s.at!==null) && Array.isArray(s.groups) && s.groups.length<=5 &&
    (["snapshot","historical"].includes(s.state) || !s.groups.length) &&
    s.groups.every(g=>g && text(g.title) && Array.isArray(g.rows) && g.rows.length<=1024 &&
      g.rows.every(row));
}
function validLedger(ledger:Ledger|undefined,digest:string) {
  return ledger && /^[a-f0-9]{64}$/.test(digest) && ledger.sha256===digest &&
    Array.isArray(ledger.checks) && ledger.checks.length>=2 && ledger.checks.length<=3 && ledger.checks.every(row) &&
    Array.isArray(ledger.people) && ledger.people.length<=1225 && ledger.people.every(row) &&
    Array.isArray(ledger.entries) && ledger.entries.length<=1024 && ledger.entries.every((r,i,a)=>
      r && Number.isSafeInteger(r.line) && r.line>(i?a[i-1].line:0) && r.line<=2048 &&
      Number.isSafeInteger(r.person) && r.person>=0 && r.person<ledger.people.length &&
      typeof r.credit==="boolean" && text(r.amount) && /^USD -?\d+(?:\.\d+)?(?:E-\d+)?$/.test(r.amount) &&
      r.credit===r.amount.startsWith("USD -") && text(r.model) && text(r.channel) && date(r.at));
}
export function parseFunding(data:unknown, expected?:string):Funding {
  const f=data as Funding;
  if (f?.version!==1 || f.actionAllowed!==false || !date(f.readAt) || !f.readAt ||
      (f.matchScope!==undefined && (typeof f.matchScope!=="string" || !/^[a-f0-9]{64}$/.test(f.matchScope))) ||
      f.readAt<0 || typeof f.connected!=="boolean" ||
      (f.connected ? ![f.quota,f.cost].every(s=>valid(s) &&
        (s.state!=="snapshot" || (s.at!==null && s.at>0 && s.at<=f.readAt))) :
        "quota" in f || "cost" in f) ||
      (expected===undefined ? f.ledger!==undefined : !validLedger(f.ledger,expected)))
    throw Error("额度与费用记录不完整，请重新核对。");
  return f;
}

export class LedgerError extends Error {}
const limit=700*1024;
const channels=new Set(["subscription","metered","free","preset"]);
function safeLabel(value:unknown) {
  return typeof value==="string" && value.trim()===value && /^[一-龥a-zA-Z0-9 ·（）()._-]{1,40}$/.test(value) &&
    !/bearer|token|api[\W_]*key|password|passwd|secret|cookie|credential|private|authorization|signature|session|密钥|令牌|密码|凭据|口令|签名|会话标识|[a-z0-9_=-]{32,}|\d{7}|sk-[a-z0-9_-]{9,}| {2}|traceback/i.test(value) &&
    !/(?:^|[ .(（_-])(?:sk-|gh[pousr]_|github_pat_|eyJ|AKIA|ASIA|xox[abprs]-)|^(unknown|none|null|未记录|未知|未能归属|已隐藏署名)$/i.test(value)
    ? value : "";
}
function chargeLine(source:string,line:number) {
  const invalid={kind:"invalid",line};
  try {
    const r=JSON.parse(source);
    if (!r || typeof r!=="object" || Array.isArray(r)) return invalid;
    // The original manual USD format is flat. Reject duplicate keys and mixed
    // estimate/charge rows before dropping private fields from the upload.
    const usage=["countInTotals","sourceCostUsd","sourceCostCumulativeUsd","estimatedCostUsd","tokens",
      "actualPaidUsd","cost_source","isEstimate","costKnown","spanId","promptTokens","completionTokens"]
      .some(k=>Object.hasOwn(r,k)) || r.schema==="cost-ledger/v1" || r.kind==="ccusage-daily-estimate";
    if (!Object.hasOwn(r,"costUsd")) return usage ? {kind:"excluded",line} : invalid;
    if (usage || ("currency" in r && r.currency!=="USD") || typeof r.costUsd!=="number" ||
      !Number.isFinite(r.costUsd) || Math.abs(r.costUsd)>Number.MAX_SAFE_INTEGER) return invalid;
    const fields=Array.from(source.matchAll(/"(?:[^"\\]|\\.)*"\s*:?/g)).filter(m=>m[0].endsWith(":"));
    if (fields.length!==Object.keys(r).length) return invalid;
    const who=safeLabel(r.who);
    const kind=who ? "named" : r.who==null || r.who==="" ? "unknown" : "hidden";
    const ts=typeof r.ts==="string" && /^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}(?::\d{2}(?:\.\d{1,9})?)?(?:Z|[+-]\d{2}:\d{2})$/.test(r.ts)
      && Number.isFinite(Date.parse(r.ts)) ? r.ts : null;
    return {kind,line,who,model:safeLabel(r.model),channel:channels.has(r.channel)?r.channel:"",ts,costUsd:r.costUsd};
  } catch {return invalid;}
}

export async function prepareLedger(file:File) {
  if (file.name!=="cost-ledger.jsonl" || !file.size || file.size>limit)
    throw new LedgerError("请选用原版 cost-ledger.jsonl，最多 700 KiB。");
  let content;
  try {content=new TextDecoder("utf-8",{fatal:true}).decode(await file.arrayBuffer());}
  catch {throw new LedgerError("无法读出 UTF-8 明细，请核对文件。");}
  const lines=[];
  for (const [index,line] of content.split(/\r\n?|\n/).entries()) {
    if (!line.trim() || line.trimStart().startsWith("#")) continue;
    if (index>=2048 || lines.length>=1024)
      throw new LedgerError("单次最多 1,024 条记录，原件行号不能超过 2,048。");
    lines.push(chargeLine(line,index+1));
  }
  if (!lines.length) throw new LedgerError("这份文件没有明细行。");
  // Only the projected fields leave this tab. Never submit raw lines or a path.
  const bytes=new TextEncoder().encode(JSON.stringify({schema:"v9-charge-lines/v1",lines}));
  if (bytes.length>limit) throw new LedgerError("核对字段过多，请减少明细行数。");
  const hash=await crypto.subtle.digest("SHA-256",bytes);
  const sha256=Array.from(new Uint8Array(hash),x=>x.toString(16).padStart(2,"0")).join("");
  const blocks=[];
  for(let i=0;i<bytes.length;i+=24576) blocks.push(btoa(String.fromCharCode(...bytes.subarray(i,i+24576))));
  return {op:"reconcile",name:file.name,size:bytes.length,sha256,data:blocks.join("")};
}
export const stamp = (ms:number) => new Date(ms).toLocaleString("zh-CN",{hour12:false});
export function sourceInfo(s:Source) {
  const reason = reasons[s.state] || (s.groups.length ? "" : "未提供记录");
  return [s.at!==null && stamp(s.at), reason].filter(Boolean).join("　");
}
