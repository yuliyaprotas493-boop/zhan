import { useLayoutEffect, useRef, useState } from "react";
import { stageERequest } from "../stageEClient";
import { discardScope, type DeliveryScope } from "./deliveryJournal";

const wish = "zhan.v9.wish.reload";
const book = "zhan.v9.book.reload";
// One slot spans many 30,000-character documents. Bound the unencrypted JSON
// below one origin's usual sessionStorage allowance even for CJK and base64.
const bookLimit=768*1024;
const changed=book+".pending";
const data = new TextEncoder();
const isReload = () => (performance.getEntriesByType("navigation")[0] as PerformanceNavigationTiming | undefined)?.type === "reload";

export function clearWishDraft() {
  erase(wish);
  clearBookDraft();
}

let currentBox="";
export function clearBookDraft() {
  erase(book);
  erase(changed);
  if (currentBox) void discardScope(currentBox).catch(()=>{ /* Session removal also destroys the key. */ });
  currentBox="";
}

function hasReloadBook() {
  try { return isReload() && !!sessionStorage.getItem(book); }
  catch { return false; }
}

function erase(slot:string) {
  try { sessionStorage.removeItem(slot); } catch { /* Browser storage may be disabled. */ }
}

async function currentKey(discussionView?:string): Promise<DeliveryScope | null> {
  if (!globalThis.crypto?.subtle) return null;
  const reply = await stageERequest("/api/stage-e/session/draft-key", "", undefined, 5000,discussionView);
  const raw = reply.body?.key;
  if (reply.status !== 200 || typeof raw !== "string" || !/^[0-9a-f]{64}$/.test(raw)) return null;
  const bytes = Uint8Array.from(raw.match(/../g)!, b => parseInt(b, 16));
  const key=await crypto.subtle.importKey("raw", bytes, "AES-GCM", false, ["encrypt", "decrypt"]);
  const box=reply.body.box;
  return {key,box:typeof box==="string" && /^[0-9a-f]{32}$/.test(box) ? box : ""};
}

async function recover(key: CryptoKey,slot:string,limit:number) {
  const raw = sessionStorage.getItem(slot);
  if (!raw || raw.length > limit*5+128 || !isReload()) return "";
  const bytes = Uint8Array.from(atob(raw), ch => ch.charCodeAt(0));
  const plain = await crypto.subtle.decrypt(
    {name: "AES-GCM", iv: bytes.slice(0,12), additionalData: data.encode(slot)}, key, bytes.slice(12));
  return new TextDecoder("utf-8", {fatal:true}).decode(plain);
}

/** Only an authenticated reload may refill an untouched editor. Never submit or overwrite a new edit. */
export function useWishDraft(enabled: boolean, hidden: boolean, text: string, setText: (draft: string) => void) {
  return useSealedDraft(wish,4096,enabled,hidden,text,setText).saved;
}

export function useBookDraft(enabled:boolean, text:string, restore:(state:string)=>void,discussionView?:string) {
  return useSealedDraft(book,bookLimit,enabled,false,text,restore,discussionView);
}

function useSealedDraft(slot:string, limit:number, enabled:boolean, hidden:boolean, text:string,
                        setText:(state:string)=>void,discussionView?:string) {
  const [scope, setKey] = useState<DeliveryScope | null>(null);
  const key=scope?.key;
  const [saved, setSaved] = useState("");
  const [writeError, failed] = useState(false);
  const [previous, reloaded] = useState(false);
  // The book is one envelope containing many rooms and unknown receipts.
  // Editing a different room before opening it could replace the whole envelope.
  const [recovery,status] = useState<"ready"|"reading"|"failed">(()=>
    slot===book && (discussionView || hasReloadBook()) ? "reading" : "ready");
  const [attempt,bump] = useState(0);
  const retry = () => { status("reading"); bump(n=>n+1); };
  const pristine = useRef(true);
  useLayoutEffect(() => {
    if (text || hidden) pristine.current = false;
    if (hidden) erase(slot);
  }, [text, hidden,slot]);

  useLayoutEffect(() => {
    if (!enabled) { setKey(null); if (discussionView) status("reading"); return; }
    let alive = true;
    const unavailable = () => {
      if (alive && slot===book) status(discussionView || (pristine.current && hasReloadBook()) ? "failed" : "ready");
    };
    void currentKey(discussionView).then(async next => {
      if (!alive) return;
      if (!next || (discussionView && !next.box)) { unavailable(); return; }
      let restored = "";
      if (pristine.current) {
        try { restored = await recover(next.key,slot,limit); } catch { /* A different session cannot read this draft. */ }
      }
      if (!alive) return;
      if (pristine.current && restored) {
        if (slot===book) {
          try { reloaded(sessionStorage.getItem(changed)==="1"); } catch { reloaded(true); }
        }
        setText(restored);
      }
      if (slot===book) currentBox=next.box;
      status("ready");
      setKey(next);
    }).catch(unavailable);
    return () => { alive = false; };
  }, [enabled, setText, slot, limit,attempt,discussionView]);

  useLayoutEffect(() => {
    if (!enabled || !key) return;
    setSaved("");
    failed(false);
    if (!text || hidden) {
      erase(slot);
      if (slot===book) erase(changed);
      return;
    }
    // setItem replaces a value atomically. Never delete all previous rooms
    // before encryption, size checks or a quota failure. The one-bit marker
    // lets an interrupted reload distinguish the last good copy from current edits.
    if (slot===book) {
      try { sessionStorage.setItem(changed,"1"); } catch { /* The payload may still fit. */ }
    } else erase(slot);
    if (text.length > limit) {failed(true); return;}
    let alive = true;
    const iv = crypto.getRandomValues(new Uint8Array(12));
    void crypto.subtle.encrypt({name:"AES-GCM", iv, additionalData:data.encode(slot)}, key, data.encode(text))
      .then(cipher => {
        if (!alive) return;
        const bytes = new Uint8Array(12 + cipher.byteLength);
        bytes.set(iv);
        bytes.set(new Uint8Array(cipher),12);
        let raw = "";
        for (let offset = 0; offset < bytes.length; offset += 16384)
          raw += String.fromCharCode(...bytes.subarray(offset, offset+16384));
        sessionStorage.setItem(slot, btoa(raw));
        if (slot===book) {
          try {sessionStorage.setItem(changed,"0");} catch {erase(changed);}
        }
        setSaved(text);
      }).catch(() => { if (alive) failed(true); });
    return () => { alive = false; };
  }, [enabled, key, hidden, text, slot, limit]);
  return {saved:enabled && !hidden && !!key && !!text && text === saved,recovery,retry,
    warning:enabled && !!key && slot===book && (writeError ?
      "草稿未能完整保存。请先下载文稿或复制新内容，再刷新页面。" :
      previous ? "上次写入中断，已恢复最后保存的草稿。发送前请核对内容。" : ""),
    acknowledge:()=>reloaded(false),scope:enabled && scope?.box ? scope : undefined};
}
