// A recipient supplies only an expiring public key. The parcel is compact JWE
// (RFC 7516) using the browser's RSA-OAEP-256 and A256GCM implementations.
import {checkedOriginal,sha} from "./roomTransfers.ts";

const ttl=30*60*1000;
const enc=new TextEncoder();
const dec=new TextDecoder("utf-8",{fatal:true});
const rsa={name:"RSA-OAEP",hash:"SHA-256"};
const generic="无法核对这个文件，请使用与本次收件申请对应的完整文件。";
function check(value:unknown,message=generic):asserts value { if (!value) throw new Error(message); }
function encode(v:Uint8Array) {
  let binary="";
  for (let i=0;i<v.length;i+=16384) binary+=String.fromCharCode(...v.subarray(i,i+16384));
  return btoa(binary).replaceAll("+","-").replaceAll("/","_").replace(/=+$/,"");
}
function decode(s:string) {
  check(typeof s==="string" && /^[A-Za-z0-9_-]+$/.test(s));
  const bytes=Uint8Array.from(atob(s.replaceAll("-","+").replaceAll("_","/")),ch=>ch.charCodeAt(0));
  check(encode(bytes)===s);
  return bytes;
}
export type Address={id:string;until:number;key:CryptoKey};
export type Receiving={address:Address;privateKey:CryptoKey;request:File};
export function codeOf(address:Address) {
  return address.id.slice(0,16).toUpperCase().match(/.{4}/g)!.join(" ");
}
function valid(until:number) {
  const now=Date.now();
  check(Number.isSafeInteger(until) && until>now && until<=now+ttl+60000,
        "收件申请已过期或两端时钟不一致，请核对时间后重新申请。");
}
export async function requestParcel():Promise<Receiving> {
  const pair=await crypto.subtle.generateKey({...rsa,modulusLength:2048,publicExponent:new Uint8Array([1,0,1])},
    false,["wrapKey","unwrapKey"]);
  const spki=encode(new Uint8Array(await crypto.subtle.exportKey("spki",pair.publicKey)));
  const until=Date.now()+ttl;
  const bytes=enc.encode(JSON.stringify({kind:"zhan-receive-v1",until,spki}));
  const address={id:await sha(bytes.buffer),until,key:pair.publicKey};
  return {address,privateKey:pair.privateKey,request:new File([bytes],"绽-收件申请.zreq")};
}
export async function readAddress(request:File):Promise<Address> {
  check(request.size>0 && request.size<=2048,"请选择收件方导出的 .zreq 申请。");
  const bytes=await request.arrayBuffer();
  const {kind,until,spki}=JSON.parse(dec.decode(bytes));
  check(kind==="zhan-receive-v1" && typeof spki==="string" && spki.length===392);
  valid(until);
  const key=await crypto.subtle.importKey("spki",decode(spki),rsa,false,["wrapKey"]);
  const algo=key.algorithm as RsaHashedKeyAlgorithm;
  check(algo.modulusLength===2048 && String(algo.publicExponent)==="1,0,1");
  return {id:await sha(bytes),until,key};
}
function header(a:Address) {
  return encode(enc.encode(JSON.stringify({alg:"RSA-OAEP-256",enc:"A256GCM",kid:a.id,cty:"application/vnd.zhan.file-v1"})));
}
export async function packFile(a:Address,file:File) {
  valid(a.until);
  const {info,raw}=await checkedOriginal(file);
  const key=await crypto.subtle.generateKey({name:"AES-GCM",length:256},true,["encrypt"]);
  const wrapped=await crypto.subtle.wrapKey("raw",key,a.key,rsa);
  const iv=crypto.getRandomValues(new Uint8Array(12)), protectedHeader=header(a);
  const payload=await new Blob([JSON.stringify(info),"\n",raw]).arrayBuffer();
  const sealed=new Uint8Array(await crypto.subtle.encrypt({name:"AES-GCM",iv,
    additionalData:enc.encode(protectedHeader)},key,payload));
  const text=[protectedHeader,encode(new Uint8Array(wrapped)),encode(iv),encode(sealed.subarray(0,-16)),
    encode(sealed.subarray(-16))].join(".");
  valid(a.until);
  return {info,parcel:new File([text],"绽-加密文件.jwe",{type:"application/jose"})};
}
export async function receiveFile(r:Receiving,parcel:File) {
  valid(r.address.until);
  check(parcel.size>400 && parcel.size<=710000,"请选择发件方导出的完整 .jwe 文件。");
  const parts=(await parcel.text()).split(".");
  check(parts.length===5 && parts[0]===header(r.address),
        "这份文件不属于本次收件申请，或文件头已损坏。");
  const [wrapped,iv,body,tag]=parts.slice(1).map(decode);
  check(wrapped.length===256 && iv.length===12 && tag.length===16);
  const key=await crypto.subtle.unwrapKey("raw",wrapped,r.privateKey,rsa,{name:"AES-GCM",length:256},false,["decrypt"]);
  const raw=await crypto.subtle.decrypt({name:"AES-GCM",iv,additionalData:enc.encode(parts[0])},
    key,await new Blob([body,tag]).arrayBuffer());
  const cut=new Uint8Array(raw).indexOf(10);
  check(cut>0 && cut<=1024);
  const info=JSON.parse(dec.decode(raw.slice(0,cut)));
  check(typeof info.name==="string" && info.size===raw.byteLength-cut-1);
  const file=new File([raw.slice(cut+1)],info.name);
  const checked=await checkedOriginal(file);
  check(checked.info.sha256===info.sha256);
  valid(r.address.until);
  return {file,info:checked.info};
}
