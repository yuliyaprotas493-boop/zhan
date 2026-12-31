import {ReviewStrip} from "./ReviewStrip";
import {useEffect,useRef,useState} from "react";
import {actions,CopyError,copyName,downloadAttachment,inspectCopy,parseEvidence,phases,
  readCopyFile,readFileParts,seats,states,treePhases} from "./orcaEvidence";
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
  const [error,warn]=useState("");
  const [note,tell]=useState("");
  const [selected,pick]=useState<File>();
  const [pin,enter]=useState("");
  const field=useRef<HTMLInputElement>(null);
  const [data,show]=useState<ReturnType<typeof parseEvidence>>();
  const [preview,view]=useState<{index:number;content:string|Blob}>();
  const [progress,report]=useState<string>();
  const request=useRef<AbortController|null>(null);
  function cancel() {
    request.current?.abort();
    report(undefined); wait(false);
  }
  function clear() {cancel(); show(undefined); view(undefined); pick(undefined); enter(""); tell(""); warn("");}
  useEffect(()=>()=>request.current?.abort(),[]);
  useEffect(()=>{
    if (!data?.connected) return;
    let timer:number;
    function expire(end:number) {
      const delay=end-Date.now();
      if (delay<=0) {clear(); warn("目标已过期，请从原宿主重新核对。");}
      else timer=window.setTimeout(()=>expire(end),Math.min(delay,2_000_000_000));
    }
    expire(data.expires);
    return ()=>clearTimeout(timer);
  },[data]);
  async function load({index,save,copy}:{index?:number;save?:boolean;copy?:boolean}={}) {
    request.current?.abort();
    const controller=new AbortController();
    request.current=controller;
    const {signal}=controller;
    wait(true); warn(""); tell("");
    if (!save) view(undefined);
    try {
      if (index===undefined) {
        if (copy && selected) {
          const expected=data?.connected ? data.snapshot : pin.trim().toLowerCase();
          report("正在核对所选副本…");
          const record=await inspectCopy(read,selected,expected,signal);
          if (!signal.aborted) {show(record); enter("");}
        } else {
          show(undefined); pick(undefined); enter("");
          const record=parseEvidence(await read({}));
          if (record.connected && record.mode) throw Error();
          if (!signal.aborted) show(record);
        }
      }
      else if (data?.connected) {
        const file=data.files[index];
        const update=(n:number)=>report("正在核对附件 "+(index+1)+" · "+n.toLocaleString()+" / "+file.size.toLocaleString()+" 字节");
        update(0);
        const result=data.mode==="copy" ? await readCopyFile(read,selected!,data,index,signal) :
          await readFileParts(read,data,index,file,signal,update);
        if (!signal.aborted && Date.now()<data.expires) {
          if (save) {
            downloadAttachment(result.original,file,index);
            tell("已再次核对完整字节并请求下载。保存结果请查看浏览器下载记录。");
          } else view({index,content:result.content});
        }
      }
    } catch (e) {
      if (!signal.aborted) {
        if (data?.connected || !copy) clear();
        warn(e instanceof CopyError ? e.message :
          "暂时无法查看。请核对个人空间权限、目标期限、独审版本和原件摘要。");
      }
    }
    finally {if (!signal.aborted) {wait(false); report(undefined);}}
  }
  return <section className="orca-evidence" aria-label="旧版目标与独审">
    <button className="org-link" type="button" aria-expanded={open} disabled={busy}
      onClick={()=>{expand(!open); if (!open) void load(); else clear();}}>旧版目标与独审</button>
    {open && <>
      {busy && <p className="org-hint" role="status">{progress || "正在核对本机记录…"}
        {progress && <button className="org-link" type="button" onClick={cancel}>取消读取</button>}</p>}
      {error && <p role="alert">{error}</p>}
      {data && (data.connected ? <>
        <p>Orca 离线记录 · {data.mode==="copy" ? "本次选择的副本" : "启动时绑定的目标"}</p>
        <p className="org-hint">导出于 {new Date(data.at).toLocaleString("zh-CN")}，有效至 {new Date(data.expires).toLocaleString("zh-CN")}。
          摘要一致只说明文件与所给摘要相符。未核实审查人身份、签名或之后的改动与撤权。</p>
        <p className="org-hint">导出文件 SHA-256　<code>{data.snapshot}</code></p>
        <p>计划第 {data.planRevision} 版 · 已调度 {data.dispatchCount} 次 · {data.phase==="user_accepted" && "副本记载"}{phases[data.phase]}</p>
        <ol>{data.steps.map((step,i)=><li key={i}>
          <div>{seats[step.seat]} · {actions[step.action]}　{step.state==="accepted" && "副本记载"}{states[step.state]}</div>
          <div className="org-hint">步骤版本 {step.revision}
            {!!step.repairs && " · 返工 "+step.repairs+" 次"}
            {!!step.depends.length && " · 前置步骤 "+step.depends.map(n=>n+1).join("、")}</div>
          {step.returns && step.returns.length>1 && <ReviewStrip label="逐版看退回理由"
            pages={step.returns.map(item=>({title:"第 "+item.revision+" 版",body:item.reason || "本次导出未提供理由"}))}/>}
          {step.returns?.map((item,n)=><details key={item.revision}>
            <summary>{item.revision===step.revision ? "本版" : "第 "+(n+1)+" 次返工前"} ·
              {item.decision==="conditional" ? "有条件，未通过" : "未通过"} · 查看依据</summary>
            <p>作者在第 {item.claimRevision} 版领取任务，门下{item.method==="model" ? "模型" : "人工"}在第 {item.revision} 版退回。</p>
            {item.reason ? <p>原记录理由　{item.reason}</p> : <p>本次导出未提供可显示的理由，请核对原记录。</p>}
            <p>退回成果 SHA-256　<code>{item.outputDigest}</code></p>
            <p>审核依据 SHA-256　<code>{item.evidenceDigest}</code></p>
          </details>)}
          {!step.returns && (!!step.repairs || step.state==="review_rejected") &&
            <p className="org-hint">本次导出没有可核对的退回依据。</p>}
          {data.files.map((file,j)=>file.step===i && file.arithmetic && <div key={j} role="alert" className="orca-mismatch">
            <strong>附件 {j+1} 的算式有误，请先核对</strong>
            {file.arithmetic.map((issue,n)=><p key={n}>{issue}</p>)}
            <small>原审查回执保留。仅复算附件中的明确等式，未代你签收。</small>
          </div>)}
          {step.review && <details>
            <summary>门下独审 · {step.review.method==="model" ? "模型审核" : "人工审核"}</summary>
            <p>副本记载通过，绑定本步骤第 {step.revision} 版。只读核对，未重新签署。</p>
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
              onClick={()=>{tell(""); if (preview?.index===j) view(undefined); else void load({index:j});}}>
              {preview?.index===j ? "收起" : "查看"}附件 {j+1} · {file.kind.toUpperCase()} · {file.size.toLocaleString()} 字节
            </button>
            {preview?.index===j && <>
              <p className="org-hint">完整字节已核对 · SHA-256　<code>{file.sha256}</code></p>
              <button type="button" className="org-link" disabled={busy}
                onClick={()=>void load({index:j,save:true})}>核对并下载附件 {j+1}</button>
              {note && <p role="status">{note}</p>}
              {typeof preview.content==="string" ? <TextPages content={preview.content}/> : <Media file={preview.content}/>}
            </>}
          </div>)}
        </li>)}</ol>
        {!data.files.length && <p className="org-hint">本次导出没有可查看的附件。</p>}
      </> : <div className="orca-select">
        <p>选择原版导出的 <code>{copyName}</code>（最多 16 MiB），填写导出时另存的摘要。</p>
        <p className="org-hint">仅发给这台电脑上的个人空间核对。收起本栏或离开后需重新选择。不会派工、审批或签收。</p>
        <input ref={field} hidden type="file" accept=".json" aria-label="选择目标副本文件"
          disabled={busy} onChange={e=>{
            const next=e.currentTarget.files?.[0]; e.currentTarget.value="";
            if (next) {pick(next); warn("");}
          }}/>
        <button type="button" className="btn-touch btn-ghost" disabled={busy}
          onClick={()=>field.current?.click()}>{selected?"更换副本":"选择目标副本"}</button>
        {selected && <p>{selected.name===copyName ? copyName+" · "+selected.size.toLocaleString()+" 字节" :
          "文件名不符，请选择 "+copyName+"。"}</p>}
        <label>导出时保存的 SHA-256
          <input className="org-field" type="text" autoComplete="off" spellCheck={false} autoCapitalize="none" value={pin} disabled={busy}
            placeholder="粘贴 64 位摘要" onChange={e=>{enter(e.currentTarget.value);warn("");}}/>
        </label>
        <button type="button" className="btn-touch btn-primary" disabled={busy || !selected || !pin.trim()}
          onClick={()=>void load({copy:true})}>核对并查看</button>
      </div>)}
      {data?.connected && data.mode==="copy" ? <>
        <button type="button" className="org-link" disabled={busy} onClick={()=>void load({copy:true})}>重新核对副本</button>
        <button type="button" className="org-link" disabled={busy} onClick={()=>void load()}>断开此副本</button>
      </> : (!data || data.connected) &&
        <button type="button" className="org-link" disabled={busy} onClick={()=>void load()}>重新读取目标</button>}
    </>}
  </section>;
}
