import {useEffect,useRef,useState} from "react";
import {BillError,money,type FocusBill} from "./focusBill.ts";
import {readStatement,type Statement} from "./statementEntries.ts";
import {parsePortion,recoverMatch,saveMatch,settle,summaryCsv,type Matching} from "./billSettlement.ts";

type Props={
  bill:FocusBill;people:Map<string,string>;match:Matching;group:number;
  statement?:Statement;setStatement:(s?:Statement)=>void;setMatch:(value:Matching)=>void;
};

function download(name:string,text:string,type:string) {
  const node=document.createElement("a");
  node.href=URL.createObjectURL(new Blob([text],{type}));
  node.download=name;node.click();
  window.setTimeout(()=>URL.revokeObjectURL(node.href),30000);
}

export function BillSettlement({bill,match,people,group,statement,setStatement,setMatch}:Props) {
  const [note,tell]=useState(""),[busy,wait]=useState(false);
  const [pos,select]=useState(0),[part,change]=useState(""),[page,browse]=useState(0);
  const [preview,show]=useState<Matching>();
  const [display,extend]=useState(10);
  const next=useRef<HTMLInputElement>(null),saved=useRef<HTMLInputElement>(null);
  const generation=useRef(0);
  const owners=match.owners;
  const ready=owners.size>0;
  useEffect(()=>{generation.current++;show(undefined);tell("");wait(false);change("");select(0);browse(0);
    return ()=>{generation.current++};},[group,match,statement]);
  const base=bill.groups[group];
  const {byGroup,byEntry,totals}=settle(bill,statement,match,people);
  const owned=owners.get(group);
  const equal=statement?.entries.filter(e=>e.currency===base.currency)??[];
  const entry=equal.find(e=>e.position===pos);
  const remaining=entry?entry.value-(byEntry.get(entry.position)??0n):0n;
  const attached=match.allocations.filter(a=>a.group===group);
  const linked=byGroup.get(group);
  const position=statement?.kind==="银行"?"笔":"行";
  async function run(task:(valid:()=>boolean)=>Promise<void>){
    if(busy)return;
    const token=++generation.current;
    const valid=()=>generation.current===token;
    tell("");show(undefined);wait(true);
    try{await task(valid);}
    catch(e){if(valid())tell(e instanceof BillError?e.message:"无法核对这份文件，请检查格式和原件。");}
    finally{if(valid())wait(false);}
  }
  function allocate() {
    if(!entry||!owned||busy)return;
    try{
      const value=part?parsePortion(part,entry):remaining;
      const result={owners,allocations:[...match.allocations,{group,position:pos,value}]};
      settle(bill,statement,result,people);
      setMatch(result);
    }catch(e){tell(e instanceof BillError?e.message:"请核对分配数额。");}
  }
  return <details className="bill-settlement">
    <summary>对照扣款流水，保存核对结果</summary>
    <p className="org-hint">只在本页比对。请选择本人有权核对的微信支付、支付宝明细 CSV 或银行 camt.053 XML，每份限 6 MiB、10,000 笔。</p>
    <p className="org-hint">请对照原件按行号指定，金额相同也不会自动连到成员。流水和归属由你提供，无法核实文件真伪。</p>
    <input ref={next} hidden type="file" accept=".csv,.xml" aria-label="选择入账原件" onChange={e=>{
      const file=e.currentTarget.files?.[0];e.currentTarget.value="";
      if(file&&!statement)void run(async valid=>{
        const s=await readStatement(file);
        if(valid())setStatement(s);
      });
    }}/>
    {!statement?<button type="button" disabled={busy} className="org-link" onClick={()=>next.current?.click()}>选择扣款流水</button>:<>
      <p role="status">{statement.kind} · 可核对 {statement.entries.length} 笔，排除 {statement.omitted} 笔</p>
      <p className="org-hint">{statement.kind==="银行"?"按原件入账顺序计数。只取已记账且未标冲正的条目，支出为正、入账为负，入账可能与退款无关。":
        "只取状态明确的成功支出和退款。退款作负数，其余状态和无关收入未计入。行号从文件开头算起。"}</p>
      <p className="org-hint">入账原件摘要　{statement.sha256}</p>
      <button type="button" disabled={busy} className="org-link" onClick={()=>{
        setStatement(undefined);setMatch({owners,allocations:[]});
      }}>移除流水及其分配</button>
      {owned?<section aria-label="当前组流水">
        <p>第 {group+1} 组 · <bdi>{people.get(owned)}</bdi> · {money(base.currency,base.amount)}</p>
        {linked!==undefined?<p role="status">已关联 {money(base.currency,linked)} · {linked===base.amount?"金额相符":
          "差额 "+money(base.currency,base.amount-linked)}</p>:<p>这组尚未关联入账流水。</p>}
        {attached.map(a=><div className="bill-locate" key={a.position}>
          <span>第 {a.position} {position} · {money(base.currency,a.value)}</span>
          <button type="button" className="org-link" aria-label={"解除第 "+a.position+" "+position+"的关联"} onClick={()=>{
            setMatch({owners,allocations:match.allocations.filter(x=>x!==a)});
          }}>解除</button>
        </div>)}
        {!equal.length?<p>原件中没有 {base.currency} 流水，不能跨币种抵扣。</p>:<>
          <label className="statement-person">同币种入账流水
            <select className="org-field" value={pos} disabled={busy}
              onChange={e=>{select(Number(e.target.value));change("");tell("");}}>
              <option value={0}>对照原件选择一笔</option>
              {equal.slice(page,page+100).map(e=><option key={e.position} value={e.position}
                disabled={byEntry.get(e.position)===e.value||attached.some(x=>x.position===e.position)}>
                第 {e.position} {position} · {e.date} · {money(e.currency,e.value)}
                {byEntry.has(e.position)?" · 已分配 "+money(e.currency,byEntry.get(e.position)!):""}
              </option>)}
            </select>
          </label>
          {page>0&&<button type="button" className="org-link" onClick={()=>{browse(page-100);select(0);change("");}}>上一页流水</button>}
          {page+100<equal.length&&<button type="button" className="org-link" onClick={()=>{browse(page+100);select(0);change("");}}>下一页流水</button>}
          {entry&&<>
            <p>剩余可分配 {money(entry.currency,remaining)}。留空使用全部余款，拆分只填正数。</p>
            <label>本组分配金额
              <input className="org-field" inputMode="decimal" autoComplete="off" value={part}
                maxLength={31} onChange={e=>{change(e.target.value);tell("");}}/>
            </label>
            <button type="button" className="org-link" disabled={busy} onClick={allocate}>关联到第 {group+1} 组</button>
          </>}
        </>}
      </section>:<p>先在上方选择这组费用的成员，然后再关联流水。</p>}
      {ready&&<section aria-label="按人核对流水">
        <h4>按人核对 · 各币种单列</h4>
        {totals.slice(0,display).map(t=><p key={t.id+t.currency}><bdi>{people.get(t.id)}</bdi> · 计费 {money(t.currency,t.recorded)}
          <br/>关联净支出 {money(t.currency,t.net)} · 差额 {money(t.currency,t.recorded-t.net)}
          <br/>{t.groups} 组中 {t.open} 组待核</p>)}
        {totals.length>display&&<button type="button" className="org-link" onClick={()=>extend(display+10)}>继续查看</button>}
      </section>}
    </>}
    <p className="org-hint">核对单只保存原件摘要、行号、成员标识摘要和手工拆分金额。再次使用时，先选回同一份原件。请妥善保管下载的文件。</p>
    {ready&&<>
      <button type="button" className="org-link" disabled={busy} onClick={()=>void run(async valid=>{
        const data=await saveMatch(bill,statement,match,people);
        if(valid())download("核对单-"+bill.sha256.slice(0,12)+".json",data,"application/json");
      })}>下载核对单</button>
      <button type="button" className="org-link" disabled={busy} onClick={()=>
        download("按人核对-"+bill.sha256.slice(0,12)+".csv",summaryCsv(bill,statement,match,people),"text/csv;charset=utf-8")}>
        导出明细 CSV（含姓名与金额）</button>
    </>}
    <input ref={saved} hidden type="file" accept=".json" aria-label="选择原核对单" onChange={e=>{
      const file=e.currentTarget.files?.[0];e.currentTarget.value="";
      if(file&&!ready)void run(async valid=>{
        const result=await recoverMatch(file,bill,statement,people);
        if(valid())show(result);
      });
    }}/>
    {!ready&&<button type="button" className="org-link" disabled={busy} onClick={()=>saved.current?.click()}>读入原核对单</button>}
    {preview&&<div>
      <p>原件摘要与当前名册中的身份吻合。将恢复 {preview.owners.size} 组归属、{preview.allocations.length} 条流水分配。只采纳自己信任的核对单。</p>
      <button type="button" className="org-link" disabled={busy} onClick={()=>setMatch(preview)}>恢复本页归属</button>
      <button type="button" className="org-link" onClick={()=>show(undefined)}>取消恢复</button>
    </div>}
    {busy&&<p role="status">正在本页核对…</p>}
    {note&&<p role="alert">{note}</p>}
  </details>;
}
