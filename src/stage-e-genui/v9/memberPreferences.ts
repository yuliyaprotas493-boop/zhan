import type {MembersClient} from "./membersClient";

export const limits = {instruction:240, note:2000};
export const depths = {auto:"按需", brief:"简洁", detailed:"详细"};
export type Depth = keyof typeof depths;
export type Field = keyof typeof limits;
export type Change = {field:Field; text:string} | {field:"answerDepth";text:Depth} | {restore:number};
type Entry = {revision:number; at:number; author:"owner"; field:Field|"answerDepth"; text:string; previous:string; source:number|null};
type Engine = {primary:string|null; enabled:boolean; remaining:number; backup:null};
export type Preferences = {
  version:1; actionAllowed:false; actor:string; revision:number; stamp:string; editable:boolean;
  engine:Engine; current:Record<Field,string> & {answerDepth:Depth}; history:Entry[]; next:number|null;
};

const positive = (n:number) => Number.isSafeInteger(n) && n > 0;
const valid = (field:Entry["field"], text:string) => typeof field === "string" && typeof text === "string" && (field === "answerDepth"
  ? Object.hasOwn(depths,text) : Object.hasOwn(limits,field) && Array.from(text).length <= limits[field]);
const engineValid = (e:Engine) => e?.backup === null && typeof e.enabled === "boolean" &&
  (e.primary === null || typeof e.primary === "string" && /^[a-zA-Z0-9._-]{1,80}$/.test(e.primary)) &&
  Number.isSafeInteger(e.remaining) && e.remaining >= 0 && e.remaining <= 10000 &&
  (e.enabled ? !!e.primary : e.remaining === 0);

export function engineSummary(e:Engine) {
  const state = !e.primary ? "未接入" : " "+e.primary + (e.enabled ? "，共享额度剩 "+e.remaining+" 次" : "，未启用");
  return "主用模型"+state+"。无备用模型。"+
    (e.remaining ? "不可用时不会自动重试。" : "可先记笔记，在「本机模型与用量」查看连接和额度。");
}

export function historyText(field:Entry["field"], text:string) {
  return field === "answerDepth" ? depths[text as Depth] : text || "空白";
}

export async function preferences(client:MembersClient, actor:string, options:
  {before?:number} | {version:string; change:Change; requestId:string} = {}):Promise<Preferences> {
  const page = await client.rooms.readTool("preferences",{actor,...options}) as Preferences;
  if (page?.actor !== actor || page.version !== 1 || page.actionAllowed !== false ||
      typeof page.editable !== "boolean" || !/^[0-9a-f]{64}$/.test(page.stamp) ||
      !(page.revision === 0 || positive(page.revision)) ||
      !valid("instruction",page.current?.instruction) || !valid("note",page.current?.note) ||
      !valid("answerDepth",page.current?.answerDepth) || !engineValid(page.engine) ||
      !Array.isArray(page.history) || page.history.length > 8 ||
      !page.history.every((r,i) => r && positive(r.revision) && r.revision <= page.revision &&
        (!i || r.revision === page.history[i-1].revision-1) && positive(r.at) && r.author === "owner" &&
        valid(r.field,r.text) && valid(r.field,r.previous) &&
        (r.source === null || positive(r.source) && r.source < r.revision)) ||
      !(page.next === null || positive(page.next) && page.next === page.history.at(-1)?.revision))
    throw new Error("档案记录不完整，请重新核对。");
  return page;
}
