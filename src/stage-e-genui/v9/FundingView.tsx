import {useState} from "react";
import {parseFunding, sourceInfo, stamp, type Source} from "./fundingView";
import "./styles/funding-view.css";

function Snapshot({source,label}:{source:Source;label:string}) {
  return <section aria-label={label}>
    <h4>{label}</h4>
    <p className="org-hint">{sourceInfo(source)}</p>
    {source.groups.map((group,i)=><details key={i} open={i===0}>
      <summary>{group.title}</summary>
      {group.title==="渠道估算" && <p className="org-hint">按旧版配置估算，分币种列示。实付请核对厂商账单。</p>}
      {group.title==="旧账署名（美元）" && <p className="org-hint">沿用旧账姓名，未与当前成员身份匹配。负数表示冲正。</p>}
      <dl>{group.rows.map((r,n)=><div key={n}>
        <dt>{r.name}</dt><dd>{r.value}</dd>
        {(r.note || r.at!==null) && <dd className="funding-note">{r.note}{r.at!==null && "　"+stamp(r.at)}</dd>}
      </div>)}</dl>
    </details>)}
  </section>;
}

export function FundingView({read}:{read:(body?:unknown)=>Promise<unknown>}) {
  const [open,expand] = useState(false);
  const [data,show] = useState<ReturnType<typeof parseFunding>>();
  const [busy,wait] = useState(false);
  const [error,warn] = useState(false);
  async function load() {
    wait(true); warn(false); show(undefined);
    try {show(parseFunding(await read({})));}
    catch {warn(true);}
    finally {wait(false);}
  }
  return <section className="funding-view" aria-label="旧版额度与费用">
    <button type="button" className="org-link" disabled={busy} aria-expanded={open}
      onClick={()=>{expand(!open); if (!open) void load(); else show(undefined);}}>额度与费用</button>
    {open && <>
      {(busy || error) && <p role="status" className="org-hint">{busy ? "正在读取本机快照…" : "暂时无法读取，请核对个人空间权限与快照目录。"}</p>}
      {data && (data.connected ? <>
        <p className="org-hint">只读旧版快照，未连接厂商。以下按原记录范围展示，不受上方日期或成员筛选影响。</p>
        <Snapshot source={data.cost} label="费用快照"/>
        <Snapshot source={data.quota} label="额度快照"/>
        <p className="org-hint">本机读取时间　{stamp(data.readAt)}</p>
      </> : <p className="org-hint">尚未选择旧版快照目录。请在启动本机服务时指定本人专用的快照目录。无需在此填写凭证。</p>)}
      <button type="button" className="org-link" disabled={busy} onClick={()=>void load()}>重新读取快照</button>
    </>}
  </section>;
}
