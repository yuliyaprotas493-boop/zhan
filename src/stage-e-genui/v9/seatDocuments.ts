export const filenames = ["MEMORY.md","SOUL.md"] as const;
export type Filename = typeof filenames[number];
export type DocumentRef = {actor:string;document:Filename;revision:number;seal:string};
type Version = {revision:number;at:number;source:number|null};
export type Scope = {room:string;actor:string;document:Filename};
export type Page = Scope & {
  version:1;actionAllowed:false;editable:boolean;stamp:string;latest:number;limit:number;
  shown:(Version & {text:string;seal:string})|null;history:Version[];next:number|null;
};
export const size = (text:string) => new TextEncoder().encode(text).length;
const valid = (text:string) => typeof text==="string" && !text.includes("\0") && size(text)<=65536;
const number = (n:number) => Number.isSafeInteger(n) && n>0;
const stamp = (s:string) => typeof s==="string" && /^[0-9a-f]{64}$/.test(s);
const row = (r:Version) => r && number(r.at) && number(r.revision) &&
  (r.source===null || number(r.source) && r.source<r.revision);

export function parsePage(raw:unknown, scope:Scope) {
  const p=raw as Page;
  if (p?.version!==1 || p.actionAllowed!==false || p.actor!==scope.actor || p.room!==scope.room ||
      p.document!==scope.document || typeof p.editable!=="boolean" || !stamp(p.stamp) || p.limit!==1200 ||
      !(p.latest===0 ? p.shown===null : number(p.latest) && row(p.shown!) &&
        p.shown!.revision<=p.latest && stamp(p.shown!.seal) && valid(p.shown!.text)) ||
      !Array.isArray(p.history) || p.history.length>12 || !p.history.every(r=>row(r) && r.revision<=p.latest) ||
      !(p.next===null || number(p.next) && p.history.at(-1)?.revision===p.next))
    throw Error("资料版本不完整，请刷新核对。");
  return p;
}

// Unlike a line comparison, a round trip must preserve BOM, CRLF and trailing whitespace.
export async function importOriginal(file:File,name:Filename) {
  if (file.name!==name || file.size>65536) throw Error("请选择 64 KB 以内的 "+name+" 原件。");
  const data = await file.arrayBuffer();
  let text:string;
  try {text = new TextDecoder("utf-8",{fatal:true,ignoreBOM:true}).decode(data);}
  catch {throw Error("原件无法按 UTF-8 读取。");}
  if (!valid(text) || size(text)!==file.size) throw Error("文件不是完整的 UTF-8 文本。");
  if (/-----BEGIN [\w ]*PRIVATE KEY-----|["']?(?:password|api[_-]?key|access[_-]?token|secret)["']?\s*[:=]\s*\S+/i.test(text))
    throw Error("请先移除文件中的敏感信息。");
  return text;
}

export function exportOriginal(name:Filename,text:string) {
  const a=document.createElement("a");
  a.download=name;
  a.href=URL.createObjectURL(new Blob([new TextEncoder().encode(text)],{type:"text/markdown;charset=utf-8"}));
  try {a.click();} finally {setTimeout(()=>URL.revokeObjectURL(a.href),30000);}
}
