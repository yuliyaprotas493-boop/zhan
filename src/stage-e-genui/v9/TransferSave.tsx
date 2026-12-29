import {useLayoutEffect,useState} from "react";

export function transferSize(n:number) {
  if (n===0) return "0 KB";
  if (n<1024) return "不足 1 KB";
  return (n/1024).toLocaleString("zh-CN",{maximumFractionDigits:1})+" KB";
}

export function TransferSave({file,label="下载原件",until}:{file:File;label?:string;until?:number}) {
  const [url,show]=useState("");
  useLayoutEffect(()=>{
    const href=URL.createObjectURL(file);
    show(href);
    return ()=>URL.revokeObjectURL(href);
  },[file]);
  return url ? <a href={url} download={file.name} onClick={e=>{
    if (until && Date.now()>=until) e.preventDefault();
  }}>{label}</a> : null;
}
