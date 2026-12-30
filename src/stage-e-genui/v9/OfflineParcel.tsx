import {useEffect,useRef,useState} from "react";
import {TransferSave,transferSize,ReceivedText,type DraftTarget} from "./TransferSave.tsx";
import {accept,typesHint,type FileInfo} from "./roomTransfers.ts";
import {codeOf,packFile,readAddress,receiveFile,requestParcel,type Address,type Receiving} from "./offlineParcel.ts";

function Choose({label,types,on,busy}:{label:string;types:string;on:(file:File)=>void;busy:boolean}) {
  return <label className="dt-choose">{label}
    <input type="file" aria-label={label} accept={types} disabled={busy} onChange={e=>{
      const file=e.target.files?.[0];
      e.target.value="";
      if (file) on(file);
    }}/>
  </label>;
}
type Step={phase:"open"} | {phase:"receive";local:Receiving} | {phase:"send";remote:Address} |
  {phase:"packed";file:File;info:FileInfo;until:number} | {phase:"received";file:File;info:FileInfo};

export function OfflineParcel({close,target}:{close:()=>void;target:DraftTarget}) {
  const [step,set]=useState<Step>({phase:"open"});
  const [file,pick]=useState<File>();
  const [busy,wait]=useState(false);
  const [note,tell]=useState("");
  const [agreed,agree]=useState(false);
  const nonce=useRef(0);
  const address=step.phase==="receive" ? step.local.address : step.phase==="send" ? step.remote : undefined;
  const until=step.phase==="packed" ? step.until : address?.until;
  function clear(reason="") {
    nonce.current++;
    set({phase:"open"});pick(undefined);agree(false);wait(false);tell(reason);
  }
  useEffect(()=>{
    const leave=()=>clear();
    window.addEventListener("pagehide",leave);
    return ()=>{window.removeEventListener("pagehide",leave);nonce.current++;};
  },[]);
  useEffect(()=>{
    if (!until) return;
    const id=window.setTimeout(()=>clear("申请已过期。重新生成后，请对方重新打包。"),
      Math.max(0,until-Date.now()));
    return ()=>window.clearTimeout(id);
  },[until]);
  async function run(work:()=>Promise<Step>) {
    const token=++nonce.current;
    wait(true);tell("");
    try {
      const next=await work();
      if (token===nonce.current) { set(next);pick(undefined);agree(false); }
    } catch(e) {
      if (token===nonce.current) tell(e instanceof Error && /^[一-龥]/.test(e.message) ?
        e.message : "文件格式、收件申请或完整性核对未通过，没有生成可下载的内容。");
    } finally {if (token===nonce.current) wait(false);}
  }
  const select=(f:File)=>{pick(f);tell("");agree(false);};
  return <section className="device-transfer" aria-label="离线互传">
    <div className="dt-title">
      <h3>离线互传</h3>
    </div>
    {step.phase==="open" && <>
      <p>两边不用连同一个网络。收件人先导出申请，发件人再用它加密一份原件。可以用 U 盘传递。</p>
      <div className="dt-row">
        <button type="button" disabled={busy}
          onClick={()=>void run(async()=>({phase:"receive",local:await requestParcel()}))}>我要收文件</button>
        <Choose label="导入对方的收件申请" types=".zreq" busy={busy}
          on={given=>void run(async()=>({phase:"send",remote:await readAddress(given)}))}/>
      </div>
      <small>仅在两端本地处理，不上传、不连接账号。只和你认识的人交换文件。</small>
    </>}
    {address && <>
      <p>{step.phase==="receive" ? "把申请交给发件人，另用可信方式和对方核对这组号码。" :
        "请向收件人核对这组号码。号码只能核对申请，无法证明对方身份。"}</p>
      <strong className="dt-code" aria-label="收件申请编号">{codeOf(address)}</strong>
      <small>有效至 {new Date(address.until).toLocaleTimeString("zh-CN",{hour12:false})}，离开本页或刷新将清空本次操作。</small>
    </>}
    {step.phase==="receive" && <>
      <TransferSave file={step.local.request} until={until} label="保存收件申请"/>
      <p>保留此页面。拿到对方的 .jwe 文件后，在这里打开。其他页面无法解开。</p>
      <Choose label="选择收到的加密文件" types=".jwe" busy={busy} on={select}/>
      {file && <>
        <small>收到 {transferSize(file.size)} 的加密文件。请确认来源。</small>
        <button type="button" disabled={busy} onClick={()=>void run(async()=>{
          const received=await receiveFile(step.local,file);
          return {phase:"received",...received};
        })}>接收并核对原件</button>
      </>}
    </>}
    {step.phase==="send" && <>
      <p>{typesHint}</p>
      <Choose label="选择要加密的原件" types={accept} busy={busy} on={select}/>
      {file && <>
        <p><bdi>{file.name}</bdi> · {transferSize(file.size)}</p>
        <label className="dt-agree">
          <input type="checkbox" checked={agreed} disabled={busy} onChange={e=>agree(e.target.checked)}/>
          已和收件人核对编号，同意交出这份原件
        </label>
        <button type="button" disabled={busy || !agreed} onClick={()=>void run(async()=>{
          const {parcel,info}=await packFile(step.remote,file);
          return {phase:"packed",file:parcel,info,until:step.remote.until};
        })}>生成加密文件</button>
      </>}
    </>}
    {(step.phase==="packed" || step.phase==="received") && <>
      <p>{step.phase==="packed" ? "已加密。请在申请到期前交给对方，尚未确认送达。" :
        "原件完整，已结束本次收件。请与发件人核对下方指纹，确认来源后再打开。"}</p>
      {step.phase==="packed" && <p>请在 {new Date(step.until).toLocaleTimeString("zh-CN",{hour12:false})} 前收取。</p>}
      <p><bdi>{step.info.name}</bdi> · {transferSize(step.info.size)}</p>
      <details><summary>核对文件指纹</summary><small>SHA-256　{step.info.sha256}</small></details>
      <TransferSave file={step.file} until={until} label={step.phase==="packed" ? "保存加密文件" : "下载已核对的原件"}/>
    </>}
    {step.phase==="received" && <ReceivedText file={step.file} target={target}/>}
    {(busy || note) && <p role="status">{busy?"本机正在核对…":note}</p>}
    {step.phase!=="open" && <div className="dt-row">
      <button type="button" onClick={()=>clear("已清空本页。已保存到设备的文件不受影响。")}>
        {step.phase==="receive" ? "取消收件并清空" : "结束并清空"}
      </button>
    </div>}
    <button type="button" onClick={()=>{clear();close();}}>返回设备互传</button>
  </section>;
}
