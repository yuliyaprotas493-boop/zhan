import {useEffect, useRef, useState} from "react";
import {activityHint, balances, BillError, checkCostReceipt, locateCharge, memberLabels, money, readFocus, sameBillingSource,
  type FocusBill, type LocalActivity} from "./focusBill.ts";
import {BillSettlement} from "./BillSettlement";
import {emptyMatch,validScope,type Matching} from "./billSettlement.ts";
import type {Statement} from "./statementEntries.ts";
import type {Member} from "./membersClient";

type Context={members:Member[];activity?:LocalActivity;scope?:string};

type Work={bill:FocusBill;match:Matching;statements:Statement[]};
type BillProps=Context & Work & {setMatch:(value:Matching)=>void;setStatements:(files:Statement[])=>void};

function CostCheck({bill}:{bill:FocusBill}) {
  const input=useRef<HTMLInputElement>(null);
  const current=useRef(0);
  const [result,report]=useState<{pages?:number;error?:boolean}>();
  useEffect(()=>()=>{current.current++;},[]);
  async function read(file:File) {
    const id=++current.current;
    report({});
    try {
      const pages=await checkCostReceipt(file,bill);
      if(id===current.current)report({pages});
    } catch {
      if(id===current.current)report({error:true});
    }
  }
  return <div>
    <input ref={input} type="file" hidden accept=".json" aria-label="选择成本核对文件" onChange={e=>{
      const file=e.currentTarget.files?.[0];e.currentTarget.value="";
      if(file)void read(file);
    }}/>
    <button type="button" className="org-link" onClick={()=>input.current?.click()}>比对同批次的 receipt.json</button>
    {result?.error?<p role="alert">核对文件与当前明细不符或内容不全。请核实原件，暂勿据此分账。</p>:
      <p className="org-hint" role="status">{result?.pages?`CSV 摘要、区间、行号和金额与核对文件一致，共 ${result.pages} 页、${bill.count} 行。`:
        result?"正在本机比对…":"尚未比对核对文件。单看 CSV 无法判断是否缺尾页。"}</p>}
    <p className="org-hint">两份文件相符也不能证明平台导出没有筛选或漏页。</p>
  </div>;
}

function Bill({bill,members,activity,scope,match,setMatch,statements,setStatements}:BillProps) {
  const links=match.owners;
  const [index,pick]=useState(0);
  const [limit,extend]=useState(20);
  const [shown,more]=useState(12);
  const [line,enter]=useState("");
  const [located,mark]=useState<ReturnType<typeof locateCharge>>();
  const [missing,warn]=useState(false);
  const pendingLine=!!line && !located;
  const names=memberLabels(members);
  const chosen=activity && names.get(activity.actor);
  const totals=balances(bill,links,new Set(names.keys()));
  const groups=bill.groups, group=groups[index];
  const current=links.get(index)??"";
  const offset=Math.floor(index/100)*100;
  const linked=match.allocations.some(a=>a.group===index);
  const peers=current&&group.canGroup?groups.flatMap((g,i)=>
    !links.has(i)&&sameBillingSource(group,g)?[i]:[]):[];
  function associate() {
    if(pendingLine||!names.has(current))return;
    const next=new Map(links);
    peers.forEach(i=>next.set(i,current));
    setMatch({...match,owners:next});
  }
  function clearLine() {enter("");mark(undefined);warn(false);}
  function choose(i:number) {pick(i);extend(20);clearLine();}
  function find() {
    const hit=locateCharge(bill,line);
    if (hit) {pick(hit.index);extend(20);}
    mark(hit);warn(!hit);
  }
  function link(id:string) {
    if (pendingLine||linked) return;
    const next=new Map(links);
    if (!id) next.delete(index);
    else if (names.has(id)) next.set(index,id);
    setMatch({...match,owners:next});
  }
  function nextUnmatched() {
    for (let j=1;j<=groups.length;j++) {
      const i=(index+j)%groups.length;
      if (!links.has(i)) return choose(i);
    }
  }
  return <>
    <p role="status">{bill.count} 行 · {groups.length} 组 · 已手工归属 {links.size} 组</p>
    {bill.costs&&<p className="org-hint">{bill.byActor
      ?"Anthropic 组织记录成本，按用量归属核对。这里是折扣后、抵扣前的费用。平台用户、服务账号和密钥分别标记，联合身份或归属未明的按行核对，部分身份可能因权限不可见。未列出的日期不推断为零。"
      :bill.costProvider==="Anthropic"
      ?"Anthropic 组织记录成本，按工作区核对。可能缺少优先服务费用及最新一天的明细。没有工作区的行请单独核对。"
      :"OpenAI 组织记录成本，可按项目核对。没有项目的行请单独核对。"}
      这里的日期是查询区间，金额不代表发票或实付。</p>}
    {bill.costs&&<CostCheck bill={bill}/>}
    {bill.byActor&&<p className="org-hint">要找对应的行，可在私有终端用 --locate-actor 核对。密钥归属只列平台计入该密钥本身的费用。服务账号和密钥可能共用，请确认后再归给成员。</p>}
    {bill.identical>0 && <p role="alert">有 {bill.identical} 行和前面的记录完全相同。已逐行计入，未自动去重，请核对原件。</p>}
    <section aria-label="按账期与成员核对">
      <dl>{totals.slice(0,shown).map(t=><div key={t.period+t.currency}>
        <dt>{t.period}</dt><dd>{money(t.currency,t.amount)}</dd>
        <dd className="funding-note">未匹配 {t.unmatched.count} 行 · {money(t.currency,t.unmatched.amount)}</dd>
        {Array.from(t.members,([id,m])=><dd key={id} className="funding-note">
          <bdi>{names.get(id)}</bdi> {m.count} 行 · {money(t.currency,m.amount)}
        </dd>)}
      </div>)}</dl>
      {totals.length>shown && <button type="button" className="org-link"
        onClick={()=>more(shown+12)}>继续查看账期</button>}
      <p className="org-hint">按币种和账期分别合计。账期采用 UTC，结束时刻不计入。负数按原值冲减。</p>
    </section>
    <label className="statement-person">选择要核对的一组
      <select className="org-field" value={index} onChange={e=>choose(Number(e.target.value))}>
        {groups.slice(offset,offset+100).map((g,i)=><option key={i+offset} value={i+offset}>
          第 {i+offset+1} 组 · {bill.byActor&&g.source.split(" · ").at(-1)+" · "}第 {g.rows[0].line} 行起 · {money(g.currency,g.amount)} · {names.get(links.get(i+offset)??"")??"未匹配"}
        </option>)}
      </select>
    </label>
    {offset>0 && <button type="button" className="org-link" onClick={()=>choose(offset-100)}>上一页分组</button>}
    {offset+100<groups.length && <button type="button" className="org-link" onClick={()=>choose(offset+100)}>下一页分组</button>}
    {groups.length>1 && links.size<groups.length && <button type="button" className="org-link"
      onClick={nextUnmatched}>下一个未匹配组</button>}
    <details onToggle={e=>{if (!e.currentTarget.open && pendingLine) clearLine();}}>
      <summary>按原件行号定位</summary>
      <p className="org-hint">从 CSV 文件首行开始数。遇到跨行明细，输入它的起始行号。</p>
      <div className="bill-locate">
        <input className="org-field" aria-label="原件行号" inputMode="numeric" maxLength={8}
          placeholder="原件行号" value={line} autoComplete="off"
          onChange={e=>{enter(e.target.value);mark(undefined);warn(false);}}
          onKeyDown={e=>{if (e.key==="Enter" && !e.nativeEvent.isComposing) {e.preventDefault();find();}}}/>
        <button type="button" className="btn-touch btn-ghost" disabled={!line} onClick={find}>定位</button>
      </div>
      {pendingLine && <p role="status">{missing ? "这一行没有明细起始记录，当前组和归属未变。" : "请先定位。"}清空行号可继续核对当前组。</p>}
    </details>
    <section aria-label="所选账单组">
      <p><strong>第 {index+1} 组</strong>　{group.source}{!bill.costs&&" · 开票方 "+group.issuer}<br/>{group.period} · {group.rows.length} 行 · {money(group.currency,group.amount)}</p>
      {located && <p role="status">已定位到第 {located.row.line} 行 · {located.row.type}
        {located.row.correction && " · 前期更正"} · {money(group.currency,located.row.amount)}
        <br/>计费区间　{located.row.start} 至 {located.row.end}</p>}
      <details key={index+":"+(located?.row.line??"")}>
        <summary>查看原件行号与计费</summary>
        <dl>{group.rows.slice(0,limit).map(r=><div key={r.line}>
          <dt>第 {r.line} 行 · {r.type}{r.correction && " · 前期更正"}</dt><dd>{money(group.currency,r.amount)}</dd>
          <dd className="funding-note">计费区间　{r.start} 至 {r.end}</dd>
        </div>)}</dl>
        {group.rows.length>limit && <button type="button" className="org-link"
          onClick={()=>extend(limit+20)}>继续查看计费行</button>}
      </details>
      <p className="org-hint">账户编号仅供本次区分。同一来源、开票方、账户、子账户、账期和币种才合组。缺少子账户时逐行列出。</p>
      <p className="org-hint">请先对照原件。选择成员即将本组全部明细归给该成员，选回「未匹配」可撤销。共享费用请留在未匹配。</p>
      {activity && chosen ? <section aria-label="对照本机用量">
        <p><strong>本机活动　<bdi>{chosen}</bdi></strong><br/>{activityHint(activity)}</p>
        <p className="org-hint">按本机发起时间统计，仅供对照，不能据此认定费用归属。</p>
        {!current && <button type="button" className="org-link" disabled={pendingLine}
          onClick={()=>link(activity.actor)}>将本组归给<bdi>{chosen}</bdi></button>}
      </section> : names.size>0 && <p className="org-hint">可在下方筛选成员，回到这里对照本机用量。</p>}
      <label className="statement-person">第 {index+1} 组归属
        <select className="org-field" value={current} disabled={pendingLine||linked} onChange={e=>link(e.target.value)}>
          <option value="">未匹配</option>
          {Array.from(names,([id,name])=><option key={id} value={id}>{name}</option>)}
        </select>
      </label>
      {linked&&<p className="org-hint">这组已有流水分配。更换成员前请在下方解除关联。</p>}
      {peers.length>0&&<button className="org-link" type="button" disabled={pendingLine} onClick={associate}>
        同一账期、子账户、开票方和币种的其余 {peers.length} 个未匹配组也归给{names.get(current)}</button>}
      {!names.size && <p className="org-hint">当前没有可选成员，保留全部未匹配金额。</p>}
    </section>
    {!pendingLine&&<BillSettlement bill={bill} people={names} match={match} group={index}
      scope={scope} statements={statements} setStatements={setStatements} setMatch={setMatch}/>}
  </>;
}

type Page={work?:Work;replacement?:FocusBill;message?:string};
function start(bill:FocusBill):Page {
  return {work:{bill,match:emptyMatch(),statements:[]}};
}

// Decide against the latest committed work, including any edits made during parsing.
function stage(work:Work|undefined,bill:FocusBill):Page {
  if(!work)return start(bill);
  if(work.bill.sha256===bill.sha256)return {work,message:"已选中同一份账单，保留当前归属与流水。"};
  if(work.match.owners.size||work.statements.length)return {work,replacement:bill};
  return start(bill);
}

export function BillReconciliation(props:Context) {
  return <ReconciliationPage key={JSON.stringify([props.scope,props.members.map(m=>m.id).sort()])} {...props}/>;
}

function ReconciliationPage(props:Context) {
  const [open,toggle]=useState(false);
  const [{work,replacement,message},update]=useState<Page>({});
  const field=useRef<HTMLInputElement>(null);
  const pending=useRef<AbortController|null>(null);
  useEffect(()=>()=>pending.current?.abort(),[]);
  function clear() {
    pending.current?.abort();pending.current=null;
    update({});
  }
  function edit(changes:Partial<Pick<Work,"match"|"statements">>) {
    update(page=>page.work && page.work.bill===work?.bill ?
      {...page,work:{...page.work,...changes}} : page);
  }
  async function load(file:File) {
    pending.current?.abort();
    const job=new AbortController();
    pending.current=job;
    update(({work})=>({work,message:"正在本页核对…"}));
    try {
      const result=await readFocus(file,job.signal);
      if (pending.current===job&&!job.signal.aborted) update(({work})=>stage(work,result));
    } catch (e) {
      const error=e instanceof BillError ? e.message : "无法读取这份账单，请核对原件。";
      if (pending.current===job&&!job.signal.aborted) update(({work})=>({work,message:error+(work?" 已保留原账单与核对结果。":"")}));
    } finally {if (pending.current===job) pending.current=null;}
  }
  return <section className="funding-compare focus-bill" aria-label="核对云账单">
    <button type="button" className="org-link" aria-expanded={open}
      onClick={()=>{clear();toggle(!open);}}>核对云账单</button>
    {open && <>
      <p className="org-hint">选择 FOCUS 1.0 费用明细，或本机工具 zhan_cost_receipt.py 导出的 OpenAI 或 Anthropic 成本 CSV。请使用 UTF-8。限 12 MiB、10,000 行，请先移除凭据和私密资料。</p>
      <p className="org-hint">云账单核对 BilledCost，不含牌价或摊销估算。手工归属仅供对账，不能证明实际扣款。</p>
      <p className="org-hint">原件仅在本页处理，不上传。收起、移除、换用另一份账单或重新读取快照会清除本页归属。{validScope(props.scope)&&"需要保留时请先下载核对单。"}</p>
      <input hidden type="file" ref={field} accept=".csv" aria-label="选择云账单文件" onChange={e=>{
        const file=e.currentTarget.files?.[0]; e.currentTarget.value="";
        if (file) void load(file);
      }}/>
      <button type="button" className="btn-touch btn-ghost" onClick={()=>field.current?.click()}>
        {work ? "更换账单" : "选择 FOCUS 账单"}
      </button>
      {work && !replacement && <button type="button" className="org-link" onClick={clear}>移除本次账单</button>}
      {message && <p role="status">{message}</p>}
      {replacement&&work&&<section aria-label="确认更换云账单">
        <p>新账单共 {replacement.count} 行、{replacement.groups.length} 组，摘要 {replacement.sha256.slice(0,12)}。</p>
        <p>更换将清除当前 {work.match.owners.size} 组归属、{work.statements.length} 份流水和 {work.match.allocations.length} 条分配。{validScope(props.scope)&&work.match.owners.size>0&&"需要保留时，请先下载核对单。"}</p>
        <button type="button" className="btn-touch btn-ghost" onClick={()=>
          update(page=>page.replacement===replacement?{work:page.work}:page)}>取消更换</button>
        <button type="button" className="org-link" onClick={()=>
          update(page=>page.replacement===replacement?start(replacement):page)}>确认更换账单</button>
      </section>}
      {work && <Bill key={work.bill.sha256} {...props} {...work}
        setMatch={match=>edit({match})} setStatements={statements=>edit({statements})}/>}
    </>}
  </section>;
}
