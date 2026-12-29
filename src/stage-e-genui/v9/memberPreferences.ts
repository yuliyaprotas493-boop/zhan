import type {MembersClient} from "./membersClient";

export const limits = {instruction:240, note:2000};
export type Field = keyof typeof limits;
export type Change = {field:Field; text:string} | {restore:number};
type Entry = {revision:number; at:number; author:"owner"; field:Field; text:string; previous:string; source:number|null};
export type Preferences = {
  version:1; actionAllowed:false; actor:string; revision:number; stamp:string; editable:boolean;
  current:Record<Field,string>; history:Entry[]; next:number|null;
};

const positive = (n:number) => Number.isSafeInteger(n) && n > 0;
const valid = (field:Field, text:string) => typeof text === "string" && Array.from(text).length <= limits[field];

export async function preferences(client:MembersClient, actor:string, options:
  {before?:number} | {version:string; change:Change; requestId:string} = {}):Promise<Preferences> {
  const page = await client.rooms.readTool("preferences",{actor,...options}) as Preferences;
  if (page?.actor !== actor || page.version !== 1 || page.actionAllowed !== false ||
      typeof page.editable !== "boolean" || !/^[0-9a-f]{64}$/.test(page.stamp) ||
      !(page.revision === 0 || positive(page.revision)) ||
      !valid("instruction",page.current?.instruction) || !valid("note",page.current?.note) ||
      !Array.isArray(page.history) || page.history.length > 8 ||
      !page.history.every((r,i) => r && positive(r.revision) && r.revision <= page.revision &&
        (!i || r.revision === page.history[i-1].revision-1) && positive(r.at) && r.author === "owner" &&
        (r.field === "instruction" || r.field === "note") && valid(r.field,r.text) && valid(r.field,r.previous) &&
        (r.source === null || positive(r.source) && r.source < r.revision)) ||
      !(page.next === null || positive(page.next) && page.next === page.history.at(-1)?.revision))
    throw new Error("档案记录不完整，请重新核对。");
  return page;
}
