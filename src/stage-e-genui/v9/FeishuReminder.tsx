import { useState } from "react";

type Props = {
  kind:"approval"|"compression"|"interruption";
  source:(number|string)[];
  disabled?:boolean;
};

export function FeishuReminder({kind,source,disabled}:Props) {
  const [message,tell]=useState("");
  const [busy,setBusy]=useState(false);
  async function download() {
    if (busy || disabled) return;
    setBusy(true);
    try {
      const schema="zhan.feishu-reminder/v1";
      const local=JSON.stringify([schema,kind,...source]);
      const hash=await crypto.subtle.digest("SHA-256",new TextEncoder().encode(local));
      const id=Array.from(new Uint8Array(hash),b=>b.toString(16).padStart(2,"0")).join("");
      const issuedAt=Math.floor(Date.now()/1000);
      const file=new Blob([JSON.stringify({schema,id,issuedAt,expiresAt:issuedAt+300,kind})+"\n"],
        {type:"application/json"});
      const link=document.createElement("a");
      const url=URL.createObjectURL(file);
      try {
        link.download="zhan-reminder-"+id.slice(0,10)+".json";
        link.href=url;
        link.click();
        tell("已请求下载，5 分钟内有效。未发送到飞书。");
      } finally {
        setTimeout(()=>URL.revokeObjectURL(url),30000);
      }
    } catch {
      tell("无法生成文件，请检查浏览器下载权限。");
    } finally { setBusy(false) }
  }
  return <details>
    <summary>飞书提醒</summary>
    <p>这里只生成本机文件，含事项类型、时间和识别码，不含对话原文。要发送，需在本机用随包工具核对目标群。飞书回复不能审批。</p>
    <button type="button" disabled={disabled || busy} onClick={()=>void download()}>下载提醒文件</button>
    {message && <p role="status">{message}</p>}
  </details>;
}
