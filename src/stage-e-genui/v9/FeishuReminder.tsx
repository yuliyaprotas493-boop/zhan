import { useLayoutEffect, useRef, useState } from "react";
import {readFeishuStatus,reminderId} from "./externalIntake";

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
  const [receipt,show]=useState("");
  const picker=useRef<HTMLInputElement>(null);
  const load=useRef(0);
  const schema="zhan.feishu-reminder/v1";
  const local=JSON.stringify([schema,kind,...source]);
  const deadline=kind!=="approval" ? Infinity : typeof expiresAtMs==="number" && Number.isSafeInteger(expiresAtMs)
    ? Math.floor(expiresAtMs/1000) : 0;
  useLayoutEffect(()=>{
    tell("");show("");setBusy(false);
    return ()=>{version.current++;load.current++;};
  },[local,deadline,disabled]);
  async function read(file:File) {
    const ticket=++load.current;
    show("");
    try {
      const result=await readFeishuStatus(file,await reminderId(local));
      if (ticket===load.current) show("导出于 "+new Date(result.checkedAt*1000).toLocaleString("zh-CN")+"。"+result.message);
    } catch {
      if (ticket===load.current) show("无法核对此提醒，请选本事项的脱敏发送记录。");
    }
  }
  const expired="申请已到截止时间或无法核实有效期，未下载。请回原客户端核对。";
  async function download() {
    if (busy || disabled) return;
    if (Date.now()>=deadline*1000) {tell(expired);return;}
    const token=version.current;
    setBusy(true);
    try {
      const id=await reminderId(local);
      if (token!==version.current) return;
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
  return <details onToggle={e=>{
    if (e.target===e.currentTarget && !e.currentTarget.open) {load.current++;show("");}
  }}>
    <summary>飞书提醒</summary>
    <p>文件只含事项类型、时间和识别码，最长有效 5 分钟{kind==="approval" && "，不超过审批截止时间"}。请在外部工单中查看绑定步骤。飞书回复不能审批。</p>
    <button type="button" disabled={disabled || busy} onClick={()=>void download()}>下载提醒文件</button>
    {message && <p role="status">{message}</p>}
    <details onToggle={e=>{if (!e.currentTarget.open) {load.current++;show("");}}}>
      <summary>核对提醒记录</summary>
      <p>用随包工具加 <code>--status --report</code> 导出脱敏记录。记录无签名，仅在本机核对，不会补发。</p>
      <input hidden ref={picker} type="file" accept=".json" onChange={e=>{
        const file=e.currentTarget.files?.[0];e.currentTarget.value="";
        if (file) void read(file);
      }}/>
      <button type="button" onClick={()=>picker.current?.click()}>选入提醒记录</button>
      {receipt && <p role="status">{receipt}</p>}
    </details>
  </details>;
}
