export type FundingRow = {name:string;value:string;note:string;at:number|null};
export type FundingGroup = {title:string;rows:FundingRow[]};
const reasons = {
  snapshot:"", historical:"历史快照，时效待核对", failed:"旧版采集失败，无法核对",
  missing:"所选来源没有这份快照", invalid:"快照不可用，请核对内容与权限",
};
export type Source = {state:keyof typeof reasons;at:number|null;groups:FundingGroup[]};
type Funding = {version:1;actionAllowed:false;readAt:number} &
  ({connected:false}|{connected:true;quota:Source;cost:Source});

const date = (v:number|null) => v===null || Number.isSafeInteger(v) && Math.abs(v)<8.64e15;
const text = (v:string,allowEmpty=false) => typeof v==="string" && v.length<=192 && (allowEmpty || !!v.trim());
function valid(s:Source) {
  return s && typeof s.state==="string" && Object.hasOwn(reasons,s.state) && date(s.at) &&
    (s.state!=="snapshot" || s.at!==null) && Array.isArray(s.groups) && s.groups.length<=5 &&
    (["snapshot","historical"].includes(s.state) || !s.groups.length) &&
    s.groups.every(g=>g && text(g.title) && Array.isArray(g.rows) && g.rows.length<=1024 &&
      g.rows.every(r=>r && text(r.name) && text(r.value) && text(r.note,true) && date(r.at)));
}
export function parseFunding(data:unknown):Funding {
  const f=data as Funding;
  if (f?.version!==1 || f.actionAllowed!==false || !date(f.readAt) || !f.readAt ||
      typeof f.connected!=="boolean" || f.connected && !(valid(f.quota) && valid(f.cost)))
    throw Error("额度与费用记录不完整，请重新核对。");
  return f;
}
export const stamp = (ms:number) => new Date(ms).toLocaleString("zh-CN",{hour12:false});
export function sourceInfo(s:Source) {
  const reason = reasons[s.state] || (s.groups.length ? "" : "未提供记录");
  return [s.at!==null && stamp(s.at), reason].filter(Boolean).join("　");
}
