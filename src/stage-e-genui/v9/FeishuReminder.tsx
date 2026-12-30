import { useLayoutEffect, useRef, useState } from "react";

type Props = {
  kind:"approval"|"compression"|"interruption";
  source:(number|string)[];
  disabled?:boolean;
  expiresAtMs?:number|null;
};

export function FeishuReminder({kind,source,disabled,expiresAtMs}:Props) {
  const [message,tell]=useState("");
  const [busy,setBusy]=useState(false);
  const version=useRef(0);
  const schema="zhan.feishu-reminder/v1";
  const local=JSON.stringify([schema,kind,...source]);
  const deadline=kind!=="approval" ? Infinity : typeof expiresAtMs==="number" && Number.isSafeInteger(expiresAtMs)
    ? Math.floor(expiresAtMs/1000) : 0;
  useLayoutEffect(()=>{
    tell("");setBusy(false);
    return ()=>{version.current++;};
  },[local,deadline,disabled]);
  const expired="申请已到截止时间或无法核实有效期，未下载。请回原客户端核对。";
  async function download() {
    if (busy || disabled) return;
    if (Date.now()>=deadline*1000) {tell(expired);return;}
    const token=version.current;
    setBusy(true);
    try {
      const hash=await crypto.subtle.digest("SHA-256",new TextEncoder().encode(local));
      if (token!==version.current) return;
      const id=Array.from(new Uint8Array(hash),b=>b.toString(16).padStart(2,"0")).join("");
      const issuedAt=Math.floor(Date.now()/1000);
      const expiresAt=Math.min(deadline,issuedAt+300);
      if (issuedAt>=expiresAt) {tell(expired);return;}
      const file=new Blob([JSON.stringify({schema,id,issuedAt,expiresAt,kind})+"\n"],
        {type:"application/json"});
      const link=document.createElement("a");
      const url=URL.createObjectURL(file);
      try {
        link.download="zhan-reminder-"+id.slice(0,10)+".json";
        link.href=url;
        if (Date.now()>=expiresAt*1000) {tell(expired);return;}
        link.click();
        tell("已请求下载，"+new Date(expiresAt*1000).toLocaleTimeString("zh-CN",{hour12:false})+" 前有效。未发送到飞书。");
      } finally {
        setTimeout(()=>URL.revokeObjectURL(url),30000);
      }
    } catch {
      if (token===version.current) tell("无法生成文件，请检查浏览器下载权限。");
    } finally { if (token===version.current) setBusy(false) }
  }
  return <details>
    <summary>飞书提醒</summary>
    <p>文件只含事项类型、时间和识别码，最长有效 5 分钟{kind==="approval" && "，不超过审批截止时间"}。发送前须用随包工具核对目标群。飞书回复不能审批。</p>
    <p>随包提醒工具加 <code>--status</code> 可离线查看本机发送记录，不会补发。</p>
    <button type="button" disabled={disabled || busy} onClick={()=>void download()}>下载提醒文件</button>
    {message && <p role="status">{message}</p>}
  </details>;
}
