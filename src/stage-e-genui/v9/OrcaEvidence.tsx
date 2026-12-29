import {useEffect,useRef,useState} from "react";
import {actions,parseEvidence,phases,readFileParts,seats,states,treePhases} from "./orcaEvidence";
import "./styles/orca-evidence.css";

function Media({file}:{file:Blob}) {
  const [url,set]=useState("");
  const [bad,fail]=useState(false);
  useEffect(()=>{
    const src=URL.createObjectURL(file);
    set(src);
    return ()=>URL.revokeObjectURL(src);
  },[file]);
  if (!url) return null;
  if (file.type==="application/pdf") return <a className="org-link" target="_blank" rel="noopener noreferrer" href={url}>
    在新标签页查看 PDF
  </a>;
  return bad ? <p role="alert">图片无法解码。</p> :
    <img alt="本步骤的成果附件" src={url} onError={()=>fail(true)}/>;
}

type Reader = (body?:unknown)=>Promise<unknown>;
function TextPages({content}:{content:string}) {
  const [page,setPage]=useState(0);
  const width=65536;
  const count=Math.ceil(content.length/width);
  // Keep both halves of a surrogate pair together at page boundaries.
  function boundary(n:number) {
    const index=n*width;
    const code=content.charCodeAt(index);
    return code>=0xdc00 && code<=0xdfff ? index-1 : index;
  }
  return <>
    <pre key={page}>{content.slice(boundary(page),boundary(page+1))}</pre>
    {count>1 && <div>
      <button className="org-link" type="button" disabled={!page} onClick={()=>setPage(page-1)}>上一页</button>
      <span role="status"> 第 {page+1} / {count} 页 </span>
      <button className="org-link" type="button" disabled={page+1>=count} onClick={()=>setPage(page+1)}>下一页</button>
    </div>}
  </>;
}

export function OrcaEvidence({read}:{read:Reader}) {
  const [open,expand]=useState(false);
  const [busy,wait]=useState(false);
  const [error,warn]=useState(false);
  const [data,show]=useState<ReturnType<typeof parseEvidence>>();
  const [preview,view]=useState<{index:number;content:string|Blob}>();
  const [progress,report]=useState<string>();
  const request=useRef<AbortController|null>(null);
  function cancel() {
    request.current?.abort();
    report(undefined); wait(false);
  }
  function clear() {cancel(); show(undefined); view(undefined);}
  useEffect(()=>()=>request.current?.abort(),[]);
  useEffect(()=>{
    if (!data?.connected) return;
    let timer:number;
    function expire(end:number) {
      const delay=end-Date.now();
      if (delay<=0) {clear(); warn(true);}
      else timer=window.setTimeout(()=>expire(end),Math.min(delay,2_000_000_000));
    }
    expire(data.expires);
    return ()=>clearTimeout(timer);
  },[data]);
  async function load(index?:number) {
    request.current?.abort();
    const controller=new AbortController();
    request.current=controller;
    const {signal}=controller;
    wait(true); warn(false); view(undefined);
    try {
      if (index===undefined) {
        show(undefined);
        const record=parseEvidence(await read({}));
        if (!signal.aborted) show(record);
      }
      else if (data?.connected) {
        const file=data.files[index];
        const update=(n:number)=>report("正在核对附件 "+(index+1)+" · "+n.toLocaleString()+" / "+file.size.toLocaleString()+" 字节");
        update(0);
        const content=await readFileParts(read,data,index,file,signal,update);
        if (!signal.aborted && Date.now()<data.expires) view({index,content});
      }
    } catch {if (!signal.aborted) {clear(); warn(true);}}
    finally {if (!signal.aborted) {wait(false); report(undefined);}}
  }
  return <section className="orca-evidence" aria-label="旧版目标与独审">
    <button className="org-link" type="button" aria-expanded={open} disabled={busy}
      onClick={()=>{expand(!open); if (!open) void load(); else clear();}}>旧版目标与独审</button>
    {open && <>
      {busy && <p className="org-hint" role="status">{progress || "正在核对本机记录…"}
        {progress && <button className="org-link" type="button" onClick={cancel}>取消读取</button>}</p>}
      {error && <p role="alert">暂时无法查看。请核对个人空间权限、目标期限和原件摘要。</p>}
      {data && (data.connected ? <>
        <p className="org-hint">Orca 离线记录，导出于 {new Date(data.at).toLocaleString("zh-CN")}。摘要仅核对导出原件。未连接原宿主，无法确认之后的改动或撤权。</p>
        <p>计划第 {data.planRevision} 版 · 已调度 {data.dispatchCount} 次 · {phases[data.phase]}</p>
        <ol>{data.steps.map((step,i)=><li key={i}>
          <div>{seats[step.seat]} · {actions[step.action]}　{states[step.state]}</div>
          <div className="org-hint">步骤版本 {step.revision}
            {!!step.repairs && " · 返工 "+step.repairs+" 次"}
            {!!step.depends.length && " · 前置步骤 "+step.depends.map(n=>n+1).join("、")}</div>
          {step.returns?.map((item,n)=><details key={item.revision}>
            <summary>{item.revision===step.revision ? "本版" : "第 "+(n+1)+" 次返工前"} ·
              {item.decision==="conditional" ? "有条件，未通过" : "未通过"} · 查看依据</summary>
            <p>门下{item.method==="model" ? "模型" : "人工"}审核记录 · 第 {item.claimRevision} 版领取，第 {item.revision} 版退回。</p>
            {item.reason ? <p>原记录理由　{item.reason}</p> : <p>本次导出未提供可显示的理由，请核对原记录。</p>}
            <p>退回成果 SHA-256　<code>{item.outputDigest}</code></p>
            <p>审核依据 SHA-256　<code>{item.evidenceDigest}</code></p>
          </details>)}
          {!step.returns && (!!step.repairs || step.state==="review_rejected") &&
            <p className="org-hint">本次导出没有可核对的退回依据。</p>}
          {step.review && <details>
            <summary>门下独审 · {step.review.method==="model" ? "模型审核" : "人工审核"}</summary>
            <p>原记录通过，绑定本步骤第 {step.revision} 版。仅供核对，未重新签署。</p>
            <p>成果 SHA-256　<code>{step.outputDigest}</code></p>
            <p>审核依据 SHA-256　<code>{step.review.evidenceDigest}</code></p>
          </details>}
          {step.delivery && <details>
            <summary>补丁交付 · {step.delivery.filesVerified} 个文件 · {treePhases[step.delivery.phase]}</summary>
            <p>原版已验证补丁可应用。导出时只读核对交付文件和工作树记录，未检查 Git 暂存区，未运行项目测试或发布。</p>
            <p>基准提交　<code>{step.delivery.baseCommit}</code></p>
            <p>补丁 SHA-256　<code>{step.delivery.patchSha256}</code></p>
            <p>交付回执　<code>{step.delivery.deliveryId}</code></p>
          </details>}
          {data.files.map((file,j)=>file.step===i && <div key={j}>
            <button type="button" className="org-link" disabled={busy} aria-expanded={preview?.index===j}
              onClick={()=>preview?.index===j ? view(undefined) : void load(j)}>
              {preview?.index===j ? "收起" : "查看"}附件 {j+1} · {file.kind.toUpperCase()} · {file.size.toLocaleString()} 字节
            </button>
            {preview?.index===j && <>
              <p className="org-hint">完整字节已核对 · SHA-256　<code>{file.sha256}</code></p>
              {typeof preview.content==="string" ? <TextPages content={preview.content}/> : <Media file={preview.content}/>}
            </>}
          </div>)}
        </li>)}</ol>
        {!data.files.length && <p className="org-hint">本次导出没有可查看的附件。</p>}
      </> : <p className="org-hint">请在启动个人空间时指定本人的旧版快照目录和导出时保存的目标文件摘要。</p>)}
      <button type="button" className="org-link" disabled={busy} onClick={()=>void load()}>重新读取目标</button>
    </>}
  </section>;
}
