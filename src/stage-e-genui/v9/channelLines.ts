/** A selected public OpenCode receipt must never imply that this workbench invoked a model. */
export const acpLabels={check:"本机已建会话，未提问",denied:"零额度，已拒绝提问",prompt:"本机记录收到回复"};
export type LocalACP={
  schema:"zhan-acp-local/v1";mode:keyof typeof acpLabels;model:"Qwen3-4B-Q4_K_M";network:"loopback";
  requests:number;calls:number;limit:number;maxOutput:64;elapsedMs:number;firstChunkMs:number|null;
  inferenceMs:number|null;usage:{prompt:number;completion:number;total:number}|null;
  error:"budget_denied"|null;requestDigest:string|null;replyDigest:string|null;
};
const fields=["schema","mode","model","network","requests","calls","limit","maxOutput","elapsedMs",
  "firstChunkMs","inferenceMs","usage","error","requestDigest","replyDigest"];
const exact=(value:unknown,keys:string[])=>!!value && typeof value==="object" && !Array.isArray(value) &&
  Object.keys(value).length===keys.length && keys.every(k=>Object.hasOwn(value,k));
const digest=(v:unknown)=>typeof v==="string" && /^[0-9a-f]{64}$/.test(v);
const positive=(n:number|null):n is number=>typeof n==="number" && Number.isSafeInteger(n) && n>0;

export function validLocalACP(value:unknown,label:string):value is LocalACP {
  if (!exact(value,fields)) return false;
  const row=value as LocalACP;
  const {mode,usage,firstChunkMs,inferenceMs,elapsedMs}=row;
  if (row.schema!=="zhan-acp-local/v1" || row.model!=="Qwen3-4B-Q4_K_M" || row.network!=="loopback" ||
      typeof mode!=="string" || !Object.hasOwn(acpLabels,mode) || label!==acpLabels[mode] ||
      row.maxOutput!==64 || !positive(elapsedMs) || elapsedMs>1200000 ||
      row.requests!==Number(mode!=="check") || row.calls!==Number(mode==="prompt") || row.limit!==row.calls ||
      row.error!==(mode==="denied"?"budget_denied":null) ||
      (mode==="check" ? row.requestDigest!==null : !digest(row.requestDigest))) return false;
  if (mode!=="prompt") return usage===null && firstChunkMs===null && inferenceMs===null && row.replyDigest===null;
  return digest(row.replyDigest) && positive(firstChunkMs) && positive(inferenceMs) &&
    inferenceMs<=firstChunkMs && firstChunkMs<=elapsedMs && !!usage && exact(usage,["prompt","completion","total"]) &&
    positive(usage.prompt) && usage.prompt<=4096-64 && positive(usage.completion) && usage.completion<=64 &&
    usage.total===usage.prompt+usage.completion;
}

export const seconds=(ms:number)=>(ms/1000).toFixed(3)+" 秒";

// Hash the exact bytes on this device. Do not read file names, decode text or send a request.
export async function matchesOriginal(file:Blob,expected:string,question:boolean) {
  if (!digest(expected) || !file.size || file.size>(question?256:131072)) throw new Error();
  const bytes=await file.arrayBuffer();
  if (bytes.byteLength!==file.size) throw new Error();
  const hash=new Uint8Array(await crypto.subtle.digest("SHA-256",bytes));
  return Array.from(hash,n=>n.toString(16).padStart(2,"0")).join("")===expected;
}
