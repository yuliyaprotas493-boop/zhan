import {useLayoutEffect,useState} from "react";
import {FilePreview} from "./RoomFiles";
import {canPreviewFile,previewFile,type RoomFile} from "./roomFileIndex";
import {sha} from "./roomTransfers";

export type DraftTarget={topic:string;insert:(text:string)=>boolean};

// Input is always a File produced after the receiver checked the original bytes.
// No render of HTML or active content. Reuse the personal file reader and its limits.
export function ReceivedText({file,target}:{file:File;target:DraftTarget}) {
  const [open,toggle]=useState(false);
  const [reading,set]=useState<{item:RoomFile;lines:string[];digest:string}>();
  const [error,warn]=useState(false);
  useLayoutEffect(()=>{
    set(undefined);warn(false);
    if(!open)return;
    let current=true;
    async function read(){
      const item={file,name:file.name,folder:""};
      const lines=await previewFile(item);
      const digest=await sha(await file.arrayBuffer());
      if(current)set({item,lines,digest});
    }
    void read().catch(()=>{if(current)warn(true);});
    return ()=>{current=false;};
  },[open,file]);
  if(!canPreviewFile(file))return null;
  if(!open)return <button type="button" onClick={()=>toggle(true)}>预览并选取文字</button>;
  if(reading?.item.file!==file)return <div>
    <p role="status">{error?"未能读取文字，原件仍可下载。":"正在读取文字…"}</p>
    <button type="button" onClick={()=>toggle(false)}>收起预览</button>
  </div>;
  return <div className="dt-excerpt">
    <p>选段将带上文件名、行号和原件摘要，放入「<bdi>{target.topic}</bdi>」的空白草稿。不会发送。清空互传页时保留你选入的草稿。</p>
    <FilePreview item={reading.item} lines={reading.lines} hits={[]} back={()=>toggle(false)}
      insert={quote=>target.insert(quote+"\n\n互传原件 SHA-256　"+reading.digest)}/>
  </div>;
}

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
