import {useEffect,useRef,useState} from "react";
import {SnapshotFiles,type SnapshotControls} from "./SnapshotFiles";
import {SubscriptionQuota,TeamQuota} from "./SubscriptionQuota";
import {BillReconciliation} from "./BillReconciliation";
import type {LocalActivity} from "./focusBill";
import type {Member} from "./membersClient";
import {LedgerError,parseFunding,prepareLedger,sourceInfo,stamp,type FundingRow,type Ledger,type Source} from "./fundingView";
import "./styles/funding-view.css";

function Rows({rows}:{rows:FundingRow[]}) {
  return <dl>{rows.map((r,n)=><div key={n}>
    <dt>{r.name}</dt><dd>{r.value}</dd>
    {(r.note || r.at!==null) && <dd className="funding-note">{r.note}{r.at!==null && "　"+stamp(r.at)}</dd>}
  </div>)}</dl>;
}

function Snapshot({source,label,quota=false}:{source:Source;label:string;quota?:boolean}) {
  const [checked,tick]=useState(Date.now);
  // A local file never triggers a platform refresh. Age it even in a tab left open.
  const now=Math.max(checked,Date.now());
  useEffect(()=>{
    if (!quota) return;
    const advance=()=>tick(Date.now());
    const limits=source.groups.flatMap(g=>g.rows.map(r=>r.at));
    if (source.validUntil) limits.push(source.validUntil);
    const next=limits.reduce<number>((end,v)=>v && v>now ? Math.min(v,end) : end,Infinity);
    const alarm=Number.isFinite(next) ? window.setTimeout(advance,Math.max(10,Math.min(next-Date.now()+1,2_147_483_647))) : undefined;
    document.addEventListener("visibilitychange",advance);
    window.addEventListener("pageshow",advance);
    return ()=>{
      window.clearTimeout(alarm);
      document.removeEventListener("visibilitychange",advance);
      window.removeEventListener("pageshow",advance);
    };
  },[quota,source,now]);
  const stale=quota && (source.state==="historical" || source.validUntil!==undefined && source.validUntil<=now);
  function display(row:FundingRow) {
    if (row.at && row.at<=now) return {...row,value:"此期已结束",note:"原件重置时间"};
    if (stale && /剩余|已用|总额|无此限制/.test(row.value)) return {...row,value:"历史记录 · "+row.value};
    return row;
  }
  return <section aria-label={label}>
    <h4>{label}</h4>
    <p className="org-hint">{sourceInfo(stale ? {...source,state:"historical"} : source)}</p>
    {stale && <p className="org-hint">此文件只反映当时用量，无法确认当前可用额度。</p>}
    {source.groups.map((group,i)=><details key={i} open={i===0}>
      <summary>{group.title}</summary>
      {group.title==="渠道估算" && <p className="org-hint">按原配置分币种估算。预付套餐按月费摊销或积分折算，账本期可能跨月。是否已付款请查厂商账单。</p>}
      {group.title==="旧账署名（美元）" && <p className="org-hint">这是旧账计价，未与当前成员身份匹配。负数表示冲正。可在「核对费用明细」中查原件行号和差额。</p>}
      {group.title==="按旧代号看用量与牌价" && <p className="org-hint">用量与估算分别来自旧表。同名行不合并，也不计入成员实付。</p>}
      <Rows rows={quota ? group.rows.map(display) : group.rows}/>
    </details>)}
  </section>;
}

function Statement({ledger}:{ledger:Ledger}) {
  const [person,filter]=useState("");
  const [limit,extend]=useState(20);
  const rows=ledger.entries.filter(e=>!person || String(e.person)===person);
  const summary=person ? [ledger.people[Number(person)]] : ledger.people;
  return <>
    <Rows rows={ledger.checks}/>
    {ledger.people.length>0 && <>
      <label className="statement-person">按旧账署名查看
        <select className="org-field" value={person} onChange={e=>{filter(e.target.value);extend(20);}}>
          <option value="">全部署名</option>
          {ledger.people.map((item,i)=><option key={i} value={i}>{item.name}</option>)}
        </select>
      </label>
      <Rows rows={summary}/>
    </>}
    <p className="org-hint">差额按快照减所选明细计算。快照可能包含其他账源。旧文件只说明当时的计价，实付请查厂商账单。本机模型的授权和实际费用需另核调用记录。</p>
    {rows.length>0 && <details open={!!person}>
      <summary>原件计价行 · {rows.length} 条</summary>
      <dl>{rows.slice(0,limit).map(r=><div key={r.line}>
        <dt>第 {r.line} 行 · {ledger.people[r.person].name}</dt>
        <dd>{r.credit && "冲正 "}{r.amount}</dd>
        <dd className="funding-note">{r.channel} · {r.model} · {r.at===null ? "时间待核" : stamp(r.at)}</dd>
      </div>)}</dl>
      {limit<rows.length && <button type="button" className="org-link"
        onClick={()=>extend(limit+20)}>继续看明细</button>}
    </details>}
  </>;
}

export function FundingView({read,picker,initial=false,bots=[],activity}:{
  initial?:boolean;read:(body?:unknown)=>Promise<unknown>;picker?:SnapshotControls;bots?:Member[];activity?:LocalActivity;
}) {
  const [open,expand] = useState(initial);
  const [data,show] = useState<ReturnType<typeof parseFunding>>();
  const [busy,wait] = useState(false);
  const [error,warn] = useState("");
  const [comparing,compare] = useState(false);
  const field=useRef<HTMLInputElement>(null);
  const seq=useRef(0);
  async function load(file?:File) {
    const id=++seq.current;
    wait(true); warn(""); show(undefined);
    try {
      const payload=file ? await prepareLedger(file) : undefined;
      if (id!==seq.current) return;
      const next=parseFunding(await read(payload??{}),payload?.sha256);
      if (id===seq.current) show(next);
    }
    catch (e) {
      if (id===seq.current) warn(e instanceof LedgerError ? e.message :
        "暂时无法读取，请核对个人空间权限和文件格式。");
    }
    finally {if (id===seq.current) wait(false);}
  }
  useEffect(()=>{
    if (!open) return;
    let current=true;
    void Promise.resolve().then(()=>{if(current) void load();});
    return ()=>{current=false;seq.current++;};
  },[open]);
  return <section className="funding-view" aria-label="旧版额度与费用">
    <button type="button" className="org-link" disabled={busy} aria-expanded={open}
      onClick={()=>{expand(!open);show(undefined);compare(false);warn("");}}>额度与费用</button>
    {open && <>
      {(busy || error) && <p role="status" className="org-hint">{busy ? "正在读取本机记录…" : error}</p>}
      <SubscriptionQuota read={read} render={rows=><Rows rows={rows}/>}/>
      <TeamQuota render={rows=><Rows rows={rows}/>}/>
      {data && <BillReconciliation scope={data.matchScope} members={bots} activity={activity} key={JSON.stringify(bots.map(b=>[b.id,b.name,b.status]))}/>}
      <section aria-label="核对费用明细" className="funding-compare">
        <button type="button" className="org-link" disabled={busy} aria-expanded={comparing}
          onClick={()=>{compare(!comparing);if(comparing && (data?.ledger || error)) void load();}}>核对费用明细</button>
        {comparing && <>
          <p className="org-hint">先选费用快照 cost-live.json，再选本人的 cost-ledger.jsonl。只选明细也能查原文件记载的美元计价。负数为冲正。</p>
          <p className="org-hint">请先移除凭据和私密资料。限 700 KiB、1,024 条记录。浏览器仅向本机提交行号、署名、计价、模型、渠道和时间，不传原文、备注或任务编号。</p>
          <input ref={field} type="file" accept=".jsonl" hidden disabled={busy} aria-label="选择旧账明细文件"
            onChange={e=>{
              const file=e.currentTarget.files?.[0]; e.currentTarget.value="";
              if(file) void load(file);
            }}/>
          <button type="button" className="btn-touch btn-ghost" disabled={busy}
            onClick={()=>field.current?.click()}>{data?.ledger?"更换明细":"选择旧账明细"}</button>
          {data?.ledger && <>
            <button type="button" className="org-link" disabled={busy} onClick={()=>void load()}>移除本次明细</button>
            <Statement key={data.ledger.sha256} ledger={data.ledger}/>
          </>}
        </>}
      </section>
      {data && (data.connected ? <>
        <p className="org-hint">旧版快照只反映原记录范围内的计价和估算。实付金额请用上方的厂商账单和支付流水核对。</p>
        <Snapshot source={data.cost} label="费用快照"/>
        <Snapshot quota source={data.quota} label="额度快照"/>
        <p className="org-hint">本机读取时间　{stamp(data.readAt)}</p>
      </> : <>
        <p className="org-hint">尚未读入旧版额度或费用。请选择 quota-live.json 或 cost-live.json，不需要提供账号或密钥。</p>
      </>)}
      {picker && <SnapshotFiles read={picker.read} changed={()=>{picker.changed();void load();}}/>}
      {data?.ledger && <p className="org-hint">更换或重读快照后需重新选择明细。</p>}
      <button type="button" className="org-link" disabled={busy} onClick={()=>void load()}>重新读取快照</button>
    </>}
  </section>;
}
