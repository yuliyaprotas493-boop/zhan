import {useEffect,useMemo,useRef,useState} from "react";
import {BillError,money,type FocusBill} from "./focusBill.ts";
import {addStatements,fileLimit,type Statement} from "./statementEntries.ts";
import {entryKey,parsePortion,recoverMatch,saveMatch,settle,summaryCsv,validScope,type Matching} from "./billSettlement.ts";

type Props={
  bill:FocusBill;people:Map<string,string>;match:Matching;group:number;scope?:string;
  statements:Statement[];setStatements:(s:Statement[])=>void;setMatch:(value:Matching)=>void;
};

function download(name:string,text:string,type:string) {
  const node=document.createElement("a");
  node.href=URL.createObjectURL(new Blob([text],{type}));
  node.download=name;node.click();
  window.setTimeout(()=>URL.revokeObjectURL(node.href),30000);
}

const sourceLabel=(s:Statement)=>s.kind+" · "+s.sha256.slice(0,12);
const unit=(s:Statement)=>s.kind==="银行"?"笔":"行";

function Totals({totals,people,preview=false}:{totals:ReturnType<typeof settle>["totals"];people:Map<string,string>;preview?:boolean}) {
  const [display,extend]=useState(10);
  return <section aria-label={preview?"按人预览恢复结果":"按人核对流水"}>
    <h4>{preview?"恢复预览":"按人核对"} · 各币种单列</h4>
    <p className="org-hint">差额为计费减关联净支出。未关联的组按零支出计算，仍需核对。</p>
    {totals.slice(0,display).map(t=><p key={t.id+t.currency}><bdi>{people.get(t.id)}</bdi> · 计费 {money(t.currency,t.recorded)}
      <br/>关联净支出 {money(t.currency,t.net)} · 差额 {money(t.currency,t.recorded-t.net)}
      <br/>{t.groups} 组中 {t.open} 组待核
      {t.suspect>0&&<>，其中 {t.suspect} 组疑似跨渠道重复，已计入关联净支出</>}</p>)}
    {totals.length>display&&<button type="button" className="org-link" onClick={()=>extend(display+10)}>继续查看</button>}
  </section>;
}

export function BillSettlement({bill,match,people,group,scope,statements,setStatements,setMatch}:Props) {
  const [note,tell]=useState(""),[busy,wait]=useState(false);
  const [pos,select]=useState(0),[part,change]=useState(""),[page,browse]=useState(0);
  const [selected,pick]=useState(""),[shown,more]=useState(20);
  const [restore,show]=useState<{match:Matching;files:Statement[]}>();
  const next=useRef<HTMLInputElement>(null),saved=useRef<HTMLInputElement>(null);
  const generation=useRef(0);
  const owners=match.owners;
  const ready=owners.size>0;
  const statement=statements.find(s=>s.sha256===selected)??statements[0];
  const multi=statements.length>1;
  const mixed=new Set(statements.map(s=>s.kind)).size>1;
  useEffect(()=>{generation.current++;show(undefined);tell("");wait(false);change("");select(0);browse(0);more(20);
    return ()=>{generation.current++};},[group,match,statements,statement]);
  const base=bill.groups[group];
  const {byGroup,byEntry,totals,warnings,suspect}=useMemo(()=>settle(bill,statements,match,people),[bill,statements,match,people]);
  const preview=restore?.files===statements&&!ready?restore.match:undefined;
  const pending=useMemo(()=>preview&&settle(bill,statements,preview,people),[bill,statements,preview,people]);
  const owned=owners.get(group);
  const equal=statement?.entries.filter(e=>e.currency===base.currency)??[];
  const entry=equal.find(e=>e.position===pos);
  const used=(position:number)=>byEntry.get(entryKey(statement.sha256,position));
  const remaining=entry?entry.value-(used(entry.position)??0n):0n;
  const attached=match.allocations.filter(a=>a.group===group);
  const assigned=new Set(attached.filter(a=>a.source===statement?.sha256).map(a=>a.position));
  const linked=byGroup.get(group);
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
      const result={owners,allocations:[...match.allocations,{group,source:statement.sha256,position:pos,value}]};
      settle(bill,statements,result,people);
      setMatch(result);
    }catch(e){tell(e instanceof BillError?e.message:"请核对分配数额。");}
  }
  return <details className="bill-settlement">
    <summary>对照扣款流水，保存核对结果</summary>
    <p className="org-hint">只在本页比对。请选择本人有权核对的微信支付、支付宝明细 CSV 或银行 camt.053 XML。最多 {fileLimit} 份，每份限 6 MiB，合计限 12 MiB、10,000 笔（含排除项）。</p>
    <p className="org-hint">请对照原件按行号指定，金额相同也不会自动连到成员。流水和归属由你提供，无法核实文件真伪。</p>
    <input ref={next} hidden multiple type="file" accept=".csv,.xml" aria-label="选择入账原件" onChange={e=>{
      const files=Array.from(e.currentTarget.files??[]);e.currentTarget.value="";
      if(files.length)void run(async valid=>{
        const result=await addStatements(statements,files,valid);
        if(valid()){setStatements(result);pick(result[result.length-1].sha256);}
      });
    }}/>
    <button type="button" disabled={busy||statements.length>=fileLimit} className="org-link"
      onClick={()=>next.current?.click()}>{statement?"添加扣款流水":"选择扣款流水"}</button>
    {mixed&&<p className="org-hint">跨渠道无法自动去重。银行卡和支付平台可能记录同一笔扣款，请只关联其中一笔。</p>}
    {multi&&<label className="statement-person">切换入账原件（共 {statements.length} 份）
      <select className="org-field" value={statement.sha256} disabled={busy} onChange={e=>pick(e.target.value)}>
        {statements.map(s=><option key={s.sha256} value={s.sha256}>{sourceLabel(s)} · {s.entries.length} 笔</option>)}
      </select>
    </label>}
    {statement&&<>
      <p role="status">{statement.kind} · 可核对 {statement.entries.length} 笔，排除 {statement.omitted} 笔</p>
      <p className="org-hint">{statement.kind==="银行"?"按原件入账顺序计数。只取已记账且未标冲正的条目，支出为正、入账为负，入账可能与退款无关。":
        "只取状态明确的成功支出和退款。退款作负数，其余状态和无关收入未计入。行号从文件开头算起。"}</p>
      <p className="org-hint">入账原件摘要　{statement.sha256}</p>
      <button type="button" disabled={busy} className="org-link" onClick={()=>{
        setStatements(statements.filter(s=>s!==statement));
        setMatch({owners,allocations:match.allocations.filter(a=>a.source!==statement.sha256)});
      }}>{multi?"移除这份流水及其分配":"移除流水及其分配"}</button>
      {owned?<section aria-label="当前组流水">
        <p>第 {group+1} 组 · <bdi>{people.get(owned)}</bdi> · {money(base.currency,base.amount)}</p>
        {linked!==undefined?<p role="status">已关联 {money(base.currency,linked)} · {suspect.has(group)?"疑似跨渠道重复，待核 · 差额 "+money(base.currency,base.amount-linked):
          linked===base.amount?"金额相符":"差额 "+money(base.currency,base.amount-linked)}</p>:<p>这组尚未关联入账流水。</p>}
        {attached.slice(0,shown).map(a=>{
          const source=statements.find(s=>s.sha256===a.source)!;
          const location=(multi?sourceLabel(source)+" ":"")+"第 "+a.position+" "+unit(source);
          return <div className="bill-locate" key={entryKey(a.source,a.position)}>
            <span>{location} · {money(base.currency,a.value)}
              {warnings.has(entryKey(a.source,a.position))&&" · 跨渠道待核"}</span>
            <button type="button" className="org-link" aria-label={"解除"+location+"的关联"} onClick={()=>{
              setMatch({owners,allocations:match.allocations.filter(x=>x!==a)});
            }}>解除</button>
          </div>;
        })}
        {attached.length>shown&&<button type="button" className="org-link" onClick={()=>more(shown+20)}>继续查看关联</button>}
        {!equal.length?<p>原件中没有 {base.currency} 流水，不能跨币种抵扣。</p>:<>
          <label className="statement-person">同币种入账流水
            <select className="org-field" value={pos} disabled={busy}
              onChange={e=>{select(Number(e.target.value));change("");tell("");}}>
              <option value={0}>对照原件选择一笔</option>
              {equal.slice(page,page+100).map(e=><option key={e.position} value={e.position}
                disabled={used(e.position)===e.value||assigned.has(e.position)}>
                第 {e.position} {unit(statement)} · {e.date} · {money(e.currency,e.value)}
                {used(e.position)!==undefined?" · 已分配 "+money(e.currency,used(e.position)!):""}
              </option>)}
            </select>
          </label>
          {page>0&&<button type="button" className="org-link" onClick={()=>{browse(page-100);select(0);change("");}}>上一页流水</button>}
          {page+100<equal.length&&<button type="button" className="org-link" onClick={()=>{browse(page+100);select(0);change("");}}>下一页流水</button>}
          {entry&&<>
            {warnings.has(entryKey(statement.sha256,entry.position))&&<p role="alert">
              其他渠道已关联同日、同币种、同方向且原金额相同的流水。若是同一笔，请勿重复关联。确为两笔可继续关联，相关组将标为待核。
            </p>}
            <p>剩余可分配 {money(entry.currency,remaining)}。留空使用全部余款，拆分只填正数。{entry.currency==="CNY"&&"人民币最多两位小数。"}</p>
            <label>本组分配金额
              <input className="org-field" inputMode="decimal" autoComplete="off" value={part}
                maxLength={31} onChange={e=>{change(e.target.value);tell("");}}/>
            </label>
            <button type="button" className="org-link" disabled={busy} onClick={allocate}>关联到第 {group+1} 组</button>
          </>}
        </>}
      </section>:<p>先在上方选择这组费用的成员，然后再关联流水。</p>}
    </>}
    {ready&&<Totals totals={totals} people={people}/>}
    {validScope(scope)?<p className="org-hint">核对单只保存空间、成员标识和原件的摘要，以及行号、分配金额。恢复时请在同一空间选回全部原件，顺序不限。请妥善保管下载的文件。</p>:
      <p className="org-hint">无法确认当前个人空间，暂不能保存或恢复核对单。</p>}
    {ready&&<>
      {validScope(scope)&&<button type="button" className="org-link" disabled={busy} onClick={()=>void run(async valid=>{
        const data=await saveMatch(bill,statements,match,people,scope);
        if(valid())download("核对单-"+bill.sha256.slice(0,12)+".json",data,"application/json");
      })}>下载核对单</button>}
      <button type="button" className="org-link" disabled={busy} onClick={()=>
        download("按人核对-"+bill.sha256.slice(0,12)+".csv",summaryCsv(bill,statements,match,people),"text/csv;charset=utf-8")}>
        导出明细 CSV（含姓名与金额）</button>
    </>}
    {!ready&&validScope(scope)&&<>
      <input ref={saved} hidden type="file" accept=".json" aria-label="选择原核对单" onChange={e=>{
        const file=e.currentTarget.files?.[0];e.currentTarget.value="";
        if(file)void run(async valid=>{
          const result=await recoverMatch(file,bill,statements,people,scope);
          if(valid())show({match:result,files:statements});
        });
      }}/>
      <button type="button" className="org-link" disabled={busy} onClick={()=>saved.current?.click()}>读入原核对单</button>
      {preview&&pending&&<>
        <p>空间、原件摘要与当前名册中的身份吻合。将恢复 {preview.owners.size} 组归属、{preview.allocations.length} 条流水分配。只采纳自己信任的核对单。</p>
        <Totals totals={pending.totals} people={people} preview/>
        <details><summary>查看各组归属与差额</summary>
          {[...preview.owners].slice(0,shown).map(([i,id])=>{
            const {currency,amount}=bill.groups[i],net=pending.byGroup.get(i);
            return <p key={i}>第 {i+1} 组 · <bdi>{people.get(id)}</bdi> · 计费 {money(currency,amount)}
              <br/>{net===undefined?"未关联":"关联净支出 "+money(currency,net)} · 差额 {money(currency,amount-(net??0n))}
              {pending.suspect.has(i)&&" · 疑似跨渠道重复，待核"}</p>;
          })}
          {preview.owners.size>shown&&<button type="button" className="org-link" onClick={()=>more(shown+20)}>继续查看归属</button>}
        </details>
        <button type="button" className="org-link" disabled={busy} onClick={()=>setMatch(preview)}>恢复本页归属</button>
        <button type="button" className="org-link" onClick={()=>show(undefined)}>取消恢复</button>
      </>}
    </>}
    {busy&&<p role="status">正在本页核对…</p>}
    {note&&<p role="alert">{note}</p>}
  </details>;
}
