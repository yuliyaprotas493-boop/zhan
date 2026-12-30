import { useEffect, useRef, useState } from "react";
import { MethodReview } from "./MethodReview";
import { OrderLanes } from "./OrcaLanes";
import type { MuseV9Model } from "./shellModel";
import { assignments, suggestKind, summary, validated, type GoalPage, type LocalOrder, type PrivateMethod, type Kind } from "./localGoals";
import { ConversationError } from "./conversationClient";
import "./styles/local-goals.css";

function describe(e:unknown){
  return e instanceof Error&&/[一-龥]/.test(e.message)?e.message:"暂时查不到办理结果，请回到任务核对进度。";
}
type Composer={m:MuseV9Model;ready:boolean;setBusy:(busy:boolean)=>void;lock:{current:boolean};composing:{current:boolean}};
export function Commission({m,ready,setBusy,lock,composing}:Composer){
  const reader=useRef(m.org.goals);
  reader.current=m.org.goals;
  const active=useRef(false);
  const [page,setPage]=useState<GoalPage>();
  const [chosen,choose]=useState<Kind>();
  const [error,fail]=useState("");
  const [unknown,handoff]=useState<string>();
  const [retry,again]=useState(0);
  const [saved,setSaved]=useState<PrivateMethod>();
  const [skip,setSkip]=useState(false);
  const [unavailable,setUnavailable]=useState<string>();
  const kind=m.orderTarget?.kind??chosen??m.orderMethod?.kind??suggestKind(m.quickText);
  const source=!skip&&!m.orderMethod?page?.preferences?.[kind]:undefined;
  const guide=m.orderMethod??(source&&saved?.source===source&&saved.kind===kind?saved:undefined);
  const pending=!!source&&!guide;
  useEffect(()=>{
    if(!source)return;
    let stale=false;
    setUnavailable(undefined);
    const timer=window.setTimeout(()=>{
      void reader.current({op:"read",requestId:source}).then(v=>validated(v,source)).then(v=>{
        const g=v.item?.method;
        if(!g||g.proposalUnverified||!g.preferred||g.withdrawn||g.kind!==kind)throw Error();
        if(!stale)setSaved(g);
      }).catch(()=>{if(!stale)setUnavailable(source)});
    },240);
    return ()=>{stale=true;window.clearTimeout(timer)};
  },[source,kind,retry]);
  useEffect(()=>{
    active.current=true;
    let stale=false;
    reader.current().then(v=>validated(v)).then(v=>{if(!stale){setPage(v);fail("")}})
      .catch(e=>{if(!stale)fail(describe(e))});
    return ()=>{active.current=false;stale=true};
  },[retry]);
  const go=()=>{
    m.setTaskMode("清单");m.setSpace("tasks");m.setMode("idle");
    m.scrollRef.current?.scrollTo({top:0});
  };
  async function resetDefault(){
    const seal=page?.resetSeals?.[kind];
    if(!source||!seal||lock.current)return;
    lock.current=true;setBusy(true);
    try{
      const result=await validated(await reader.current({op:"resetDefault",requestId:source,kind,seal}));
      if(result.preferences?.[kind]||result.revision!==page?.revision)throw Error();
      if(active.current){
        setPage(result);setSaved(undefined);setUnavailable(undefined);
        m.showToast("已取消这类任务的常用写法。既有任务与原稿保留。")
      }
    }catch{
      if(active.current)fail("无法核实变更，请重新核对常用写法。")
    }finally{lock.current=false;if(active.current)setBusy(false)}
  }
  async function submit(){
    if(!ready||pending||lock.current||composing.current||!page?.enabled||unknown)return;
    lock.current=true;
    setBusy(true);
    fail("");
    const requestId=crypto.randomUUID(), text=m.quickText;
    try{
      let receipt:GoalPage;
      try{
        receipt=await validated(await reader.current({op:"start",requestId,text,kind,revision:page.revision,maxCalls:4,
          ...(m.orderTarget?{assignedTo:m.orderTarget.member}:{}),
          ...(guide&&guide.kind===kind?{method:{source:guide.source,seal:guide.seal,via:m.orderMethod?"manual":"default"}}:{})}),requestId);
      }catch(e){
        if(e instanceof ConversationError && e.conflict){
          // A refusal plus an unchanged admission revision rules out a
          // committed start. Preserve the draft and allow explicit editing.
          try{
            const latest=await validated(await reader.current());
            if(latest.revision===page.revision&&!latest.rows.some(r=>r.id===requestId)){
              if(active.current){setPage(latest);fail(describe(e));m.setOrderMethod(undefined)}
              return;
            }
          }catch{/* No affirmative answer, so look up this request below. */}
        }
        // Never turn a lost POST response into a new run. Look up exactly that intent.
        try{receipt=await validated(await reader.current({op:"read",requestId}),requestId)}
        catch{
          if(active.current){
            fail(describe(e));
            handoff(requestId);
          }
          return;
        }
      }
      if(!active.current)return;
      if(receipt.item?.text!==text||receipt.item.kind!==kind||
          (m.orderTarget&&receipt.item.team?.author.id!==m.orderTarget.member)){
        fail("返回的办理记录与本次委托不一致。");handoff(requestId);return
      }
      m.setQuickText("");
      m.setSubmittedOrder(requestId);
      go();
    }finally{lock.current=false;if(active.current)setBusy(false)}
  }
  if(unknown)return <div className="lg-issue"><span role="alert">{error} 暂不重发。</span>
    <button type="button" className="org-link" onClick={go}>查看已登记的任务</button></div>;
  if(error)return <div className="lg-issue"><span role="alert">{error}</span>
    <button className="org-link" type="button" onClick={()=>again(retry+1)}>重新核对</button></div>;
  if(!page?.enabled)return null;
  if(page.rows.some(r=>r.state==="running"))return <p className="lg-issue">还有一份文字正在办理。
    <button type="button" className="org-link" onClick={go}>查看进度</button></p>;
  return <div className="lg-assign">
    {m.orderTarget&&<div className="lg-line"><span>已点名 · {m.orderTarget.name}</span>
      <button type="button" className="org-link" disabled={lock.current} onClick={()=>m.setOrderTarget(undefined)}>取消点名</button></div>}
    {pending&&<div className="lg-return" role="status">{unavailable===source?"这条常用写法暂时无法核实。":"正在核实常用写法…"}
      <button className="org-link" type="button" disabled={lock.current} onClick={()=>setSkip(true)}>本次不用</button>
      {unavailable===source&&page.resetSeals?.[kind]&&<button className="org-link" type="button" disabled={lock.current} onClick={()=>void resetDefault()}>取消常用</button>}
    </div>}
    {guide&&<div className="lg-return">{m.orderMethod?"本次参考":"按你的常用写法"} · {guide.text}
      <button type="button" className="org-link" disabled={lock.current} onClick={()=>{
        setSkip(true);m.setOrderMethod(undefined)
      }}>{m.orderMethod?"移除这次参考":"本次不用"}</button>
      {source&&page.resetSeals?.[kind]&&<button className="org-link" type="button" disabled={lock.current} onClick={()=>void resetDefault()}>取消常用</button>}
    </div>}
    <div className="lg-line">
      <select aria-label="办理内容" disabled={!ready||!!m.orderTarget} value={kind} onChange={e=>{choose(e.target.value as Kind);m.setOrderMethod(undefined)}}>
        {Object.entries(assignments).map(([key,value])=><option key={key} value={key}>{value.label}</option>)}
      </select>
      <button type="button" className="btn-primary lg-submit" aria-describedby="lg-scope" disabled={!ready||pending}
        onClick={()=>void submit()}>交给成员办理</button>
    </div>
    <small id="lg-scope">{m.orderTarget?.name??assignments[kind].author}起草，门下独审，最多返工一次。此按钮单独授权本机推理最多 4 次，只交付文字，不用外部账号。</small>
  </div>;
}

function download(item:LocalOrder){
  if(!item.proof?.text)return;
  const link=document.createElement("a");
  link.download=assignments[item.kind].label+"-第"+(item.proof.step.repairs+1)+"稿.txt";
  link.href=URL.createObjectURL(new Blob([item.proof.text],{type:"text/plain;charset=utf-8"}));
  link.click();
  window.setTimeout(()=>URL.revokeObjectURL(link.href),30000);
}
function clock(n:number){
  return new Date(n).toLocaleString("zh-CN",{year:"numeric",month:"numeric",day:"numeric",hour:"2-digit",minute:"2-digit",hour12:false});
}

function CandidateExport({m,item,busy,register}:{m:MuseV9Model;item:LocalOrder;busy:boolean;register:()=>void}){
  const [notice,inform]=useState("");
  const registration=item.method?.proposalId;
  const [working,wait]=useState(false);
  const active=useRef(false);
  useEffect(()=>{active.current=true;return ()=>{active.current=false}},[]);
  async function prepare(){
    if(busy||working||!item.method?.seal)return;
    wait(true);inform("");
    try{
      const raw=await m.org.goals({op:"candidate",requestId:item.id,seal:item.method.seal});
      const view=await validated(raw,item.id);
      const pack=(raw as {candidate?:{schema:string;source:string;formal:boolean;sha256:string;bytes:string}}).candidate;
      if(!pack||pack.schema!=="zhan-method-handoff/v1"||pack.formal!==false||pack.source!==item.proof?.snapshot||
         pack.bytes.length>16384||view.item?.method?.seal!==item.method.seal)throw Error();
      const bytes=Uint8Array.from(atob(pack.bytes),c=>c.charCodeAt(0));
      const hash=Array.from(new Uint8Array(await crypto.subtle.digest("SHA-256",bytes)),v=>v.toString(16).padStart(2,"0")).join("");
      if(hash!==pack.sha256||!active.current)throw Error();
      const link=document.createElement("a");
      link.href=URL.createObjectURL(new Blob([bytes],{type:"application/zip"}));
      link.download="写法候选-"+pack.source.slice(0,12)+".zip";link.click();
      window.setTimeout(()=>URL.revokeObjectURL(link.href),30000);
      inform("已准备候选与来源摘要。未送审，也未改变组织记忆。")
    }catch{if(active.current)inform("无法核实写法或来源。请刷新记录，确认尚未撤回。")}
    finally{if(active.current)wait(false)}
  }
  return <details className="lg-proof">
    <summary>准备给独审的经验候选</summary>
    <p>只含结构写法、适用条件和来源摘要，不含原话和原稿。不会自动发送。撤回后请勿继续分发旧副本。</p>
    {registration?<p role="status">{item.method?.learning?"本机候选编号":"本机已登记，待独审"} · {registration}</p>:item.method?.proposalUnverified?
      <p>登记状态待核对，未计为通过。</p>:item.method?.proposalSeal&&
      <button type="button" className="org-link" disabled={working||busy} onClick={()=>void register()}>在本机登记待独审</button>}
    <button type="button" className="org-link" disabled={working||busy} onClick={()=>void prepare()}>下载候选材料 ZIP</button>
    {notice&&<p role="status">{notice}</p>}
  </details>
}

function PriorMethod({m,item}:{m:MuseV9Model;item:LocalOrder}){
  const [source,setSource]=useState<LocalOrder>();
  const [open,expand]=useState(false);
  const [error,fail]=useState(false);
  const reader=useRef(m.org.goals);
  reader.current=m.org.goals;
  useEffect(()=>{
    let left=false;
    const origin=item.origin;
    if(!open||!origin)return;
    let turn=0;
    const refresh=()=>{
      if(document.hidden)return;
      const request=++turn;
      setSource(undefined);fail(false);
      reader.current({op:"read",requestId:origin}).then(raw=>validated(raw,origin)).then(data=>{
        const row=data.item;
        if(row?.state!=="accepted"||!row.method||row.method.kind!==item.kind||
          !row.proof?.ownerVerified||row.method.author!==item.team?.author.id)throw Error();
        if(!left&&turn===request)setSource(row);
      }).catch(()=>{if(!left&&turn===request)fail(true)});
    };
    refresh();
    window.addEventListener("focus",refresh);
    document.addEventListener("visibilitychange",refresh);
    return ()=>{
      left=true;
      window.removeEventListener("focus",refresh);
      document.removeEventListener("visibilitychange",refresh);
    }
  },[open,item.origin,item.kind,item.team?.author.id]);
  if(!item.origin)return null;
  const guide=source?.method;
  return <details className="lg-proof" onToggle={e=>expand(e.currentTarget.open)}>
    <summary>这次沿用的写法与来源</summary>
    {open&&(error?<p role="alert">无法核对来源，不能证明原写法仍可用。收起后可重新核对。</p>:
      source&&guide?<><p>{guide.text}</p>
        <p>来源为 {clock(source.accepted!)} 签收的{assignments[source.kind].label}，由 {source.team?.author.name} 起草。{guide.withdrawn?"已撤回，不再提供给新任务。":"尚未升格为组织经验。"}</p>
        {item.formatMatched!==undefined&&<p>按提取写法时的同一规则，{item.formatMatched?"这版原稿可识别出同一种格式。":"这版原稿未识别出相同格式，请人工核对。"}内容是否有效仍由你判断。</p>}
        {source.meter&&item.meter&&item.proof?.text&&<p>来源任务用量 {source.meter.prompt+source.meter.completion} 个词元，本次 {item.meter.prompt+item.meter.completion} 个。两次要求不同，不能据此判断节省了多少。</p>}
        <p>来源原件 SHA-256　{source.proof?.step.outputDigest}</p>
        <button type="button" className="org-link" onClick={()=>download(source)}>下载来源原稿 TXT</button>
      </>:<p role="status">正在核对来源签收记录…</p>)}
  </details>
}

type Change="accept"|"acceptReview"|"stop"|"check"|"withdraw"|"prefer"|"clear"|"propose"|"learn";
function OrderBody({item,busy,decide,m,actor}:{item:LocalOrder;busy:boolean;decide:(op:Change)=>void;m:MuseV9Model;actor?:string}){
  const {meter,proof,state}=item;
  const step=proof?.step, a=assignments[item.kind];
  const uncertain=!proof&&(state==="interrupted"||state==="stopped");
  const returned=step?.returns??[];
  const guide=item.method, team=item.team;
  const who=actor&&team?(actor===team.author.id?"author":"review"):null;
  const own=who?meter?.roles?.[who]:undefined;
  function reuse(method:PrivateMethod){
    if(m.quickText||m.hidePreview){m.showToast("请先处理当前草稿或取消隐藏预览。");return}
    m.setOrderMethod(method);
    m.setMode("input");
  }
  return <div className="lg-body">
    <p className="lg-route">{team?.author.name||a.author}起草　→　{team?.review.name.split("（")[0]||"门下"}独审　→　本人签收</p>
    {who&&<p className="lg-muted">{who==="author"?"负责起草与返工":"负责独立审查"}{own&&!uncertain?" · 本人用量 "+own.calls+" 次，输入 "+own.prompt+"、输出 "+own.completion+" 个词元":""}</p>}
    {item.origin&&<><p className="lg-muted">本次按你选择的个人写法办理，未带入上次原文。</p>
      <PriorMethod key={item.id+item.state} m={m} item={item}/></>}
    <p className="lg-muted">原话 · {clock(item.at)}</p>
    <p className="lg-original">{item.text}</p>
    <p role="status" className="lg-status">{summary(item)}{meter&&(uncertain
      ? (meter.calls?" · 已登记 "+meter.calls+" 次":"")+" · 完整用量待核"
      : (state==="running"?" · 已登记 ":" · 已用 ")+meter.calls+" / 4 次本机推理")}</p>
    {state==="running"&&<p className="lg-muted">同一任务最多返工一次。可以离开本页，办理期间请保持本机服务运行。</p>}
    {state==="stopped"&&<p>本次授权已停止。已经开始的推理仍计入用量。</p>}
    {state==="interrupted"&&<p>{item.meter?.timeout?"本机推理超时。请在本机负载降低后重新交办。":"没有取得可核实的完整结果。"}原话已保留，系统不会自动重发。</p>}
    {state==="checking"&&<p>还不能确定签收是否写入。可核对原账，核对不会再次签收。</p>}
    {state==="blocked"&&<p>未取得同时符合交付条件和授权范围的版本，系统已停止，不会追加推理。</p>}
    {returned.map((v,i)=><div className="lg-return" key={v.revision}>
      <strong>门下{v.decision==="reject"?"驳回":"要求修改"} · 第 {i+1} 稿</strong>
      {v.reason&&<p>{v.reason}</p>}
    </div>)}
    {proof?.text&&step&&<>
      <h4>第 {step.repairs+1} 稿{step.repairs?" · 已返工 "+step.repairs+" 次":""} · 门下复核通过</h4>
      <p className="lg-text" data-local-output="">{proof.text}</p>
      {proof.expired&&state==="ready"&&<p>已过签收期限，可保留原件。</p>}
      {state==="accepted"&&proof.ownerVerified&&<p className="lg-status">本人签收记录已核实 · {clock(item.accepted!)}</p>}
    </>}
    <details className="lg-proof">
      <summary>核对模型、用量与记录</summary>
      <p>{a.author}　{item.models.author}<br/>门下　{item.models.review}</p>
      <p>同系列的两个本机模型分工，非人工或跨模型家族审核。用量与聊天分开计算。</p>
      {uncertain&&<p>办理记录不完整，仅列出已登记的用量。缺少记录时无法判断实际消耗。</p>}
      {meter&&(!uncertain||meter.measured>0)&&<p>已记录生成 {meter.completed} 次 · 输入 {meter.prompt}，输出 {meter.completion} 个词元
        {meter.measured<meter.calls&&" · 另有 "+(meter.calls-meter.measured)+" 次用量待核"}</p>}
      {meter?.roles&&(["author","review"] as const).map(role=>{const count=meter.roles![role];if(uncertain&&!count.measured)return null;return <p key={role}>{role==="author"?"起草与返工":"独立审查"} {count.calls} 次 · 输入 {count.prompt}，输出 {count.completion} 个词元</p>})}
      {step?.review&&<p>原账修订号 {step.revision}<br/>原件 SHA-256<br/>{step.outputDigest}<br/>门下复核摘要<br/>{step.review.evidenceDigest}</p>}
      {returned.map(r=><p key={r.revision}>修订号 {r.revision} 退回的原件摘要<br/>{r.outputDigest}<br/>审查摘要<br/>{r.evidenceDigest}</p>)}
      {proof&&<p>交付记录摘要<br/>{proof.snapshot}</p>}
    </details>
    {m.members&&proof?.text&&<OrderLanes key={item.id+item.state+proof.snapshot} item={item} read={m.members.orcaLanes} busy={busy}/>}
    <div className="lg-actions">
      {state==="running"&&item.seal&&<button type="button" disabled={busy} className="org-link" onClick={()=>decide("stop")}>停止办理</button>}
      {proof?.text&&<button type="button" className="org-link" onClick={()=>download(item)}>下载原稿 TXT</button>}
      {state==="ready"&&item.seal&&proof?.text&&!proof.expired&&<button disabled={busy} type="button" className="org-link lg-primary" onClick={()=>decide("accept")}>签收这版成果</button>}
      {state==="checking"&&item.seal&&<button disabled={busy} type="button" className="org-link" onClick={()=>decide("check")}>核对签收结果</button>}
    </div>
    {item.learnOffer&&<div className="lg-method">
      <p>也可以在签收时一并交审这条写法</p>
      <p>{item.learnOffer.text}</p>
      <p className="lg-muted">用本机 {item.learnOffer.model} 核对原稿和写法，最多 1 次。与起草模型同系列，独立性有限。
        通过后把格式记入本机专业记忆。尚未选择常用写法时会设为同类任务的常用写法，已有选择不变。仅签收不会触发这次独审。</p>
      <button type="button" className="org-link" disabled={busy} onClick={()=>decide("acceptReview")}>
        签收并交{item.learnOffer.role==="menxia"?"门下":"刑部"}独审写法</button>
    </div>}
    {guide&&<div className="lg-method">
      <h4>{guide.withdrawn?"已撤回的个人写法":guide.proposalUnverified?"依据待核对的写法":"这次可以沿用的写法"}</h4>
      <p>{guide.text}</p>
      <MethodReview guide={guide} busy={busy} learn={()=>decide("learn")}/>
      {!!guide.selected&&<p>按本机登记，你已选用 {guide.selected} 次，其中 {guide.accepted} 件已签收。</p>}
      {guide.preferred&&!guide.proposalUnverified&&<p className="lg-muted">已设为{a.label}的常用写法。下次会先显示给你看，可以临时不用。仍需你交办才能开始。</p>}
      {!guide.withdrawn&&!guide.proposalUnverified&&<CandidateExport key={guide.seal} register={()=>decide("propose")} m={m} item={item} busy={busy}/>}
      {!guide.withdrawn&&<div className="lg-actions">
        {guide.proposalUnverified&&<p role="alert">经验依据无法核实。仍可查看签收原件、取消常用或撤回写法。</p>}
        {!guide.proposalUnverified&&m.org.usage?.alternate&&<button className="org-link" type="button" disabled={busy} onClick={()=>reuse(guide)}>用这个写法再办一件</button>}
        {(!guide.proposalUnverified||guide.preferred)&&<button className="org-link" disabled={busy} type="button" onClick={()=>decide(guide.preferred?"clear":"prefer")}>
          {guide.preferred?"取消常用":"设为同类任务的常用写法"}</button>}
        <button className="org-link" disabled={busy} type="button" onClick={()=>decide("withdraw")}>撤回这条写法</button>
      </div>}
    </div>}
  </div>;
}

export function MemberOrders({m,actor}:{m:MuseV9Model;actor:string}){
  const [visible,toggle]=useState(false);
  return <details className="lg-member" onToggle={e=>toggle(e.currentTarget.open)}>
    <summary>办理与独审记录</summary>
    {visible&&<LocalOrders m={m} actor={actor}/>}
  </details>;
}

export function LocalOrders({m,actor}:{m:MuseV9Model;actor?:string}){
  const read=m.org.goals;
  const api=useRef(read);
  api.current=read;
  const epoch=useRef(0);
  const [page,setPage]=useState<GoalPage>();
  const [item,setItem]=useState<LocalOrder>();
  const [past,older]=useState(false);
  const [error,fail]=useState("");
  const [busy,setBusy]=useState(false);
  const flight=useRef(false);
  const [missing,markMissing]=useState<string>();
  const [notice,setNotice]=useState("");
  async function removePreference(kind:Kind,source:string,retireSeal?:string){
    const seal=retireSeal??page?.resetSeals?.[kind];
    if(actor||busy||flight.current||!seal||!page)return;
    flight.current=true;
    const ticket=++epoch.current;
    setBusy(true);fail("");setNotice("");
    try{
      const request=retireSeal?{op:"retire",requestId:source,seal}:{op:"resetDefault",requestId:source,kind,seal};
      const next=await validated(await api.current(request));
      if(ticket!==epoch.current)return;
      if(next.revision!==page.revision||(retireSeal?next.retired!==source:next.preferences?.[kind]))throw Error();
      setPage(next);older(false);setItem(undefined);markMissing(undefined);
      setNotice(retireSeal?"已撤回这条写法。办理和签收记录保留备查。":"已取消"+assignments[kind].label+"的常用写法。");
    }catch{
      if(ticket===epoch.current)fail("无法确认变更，请刷新进度核对。没有自动重试。");
    }finally{
      flight.current=false;
      if(ticket===epoch.current)setBusy(false);
    }
  }
  async function load(mode:"latest"|"older"|"read"|Change,key?:string,quiet=false){
    if(flight.current)return;
    const ticket=++epoch.current;
    const write=mode==="acceptReview"||mode==="learn"||mode==="propose"||mode==="accept"||mode==="check"||mode==="stop"||mode==="withdraw"||mode==="prefer"||mode==="clear";
    if(write)flight.current=true;
    if(!quiet)setBusy(true);
    fail("");markMissing(undefined);setNotice("");
    try{
      if(mode==="latest"||mode==="older"){
        const cursor=mode==="older"?{requestId:key}:{};
        const v=await validated(await api.current(actor?{op:"member",member:actor,...cursor}:mode==="older"?{op:"older",...cursor}:undefined));
        if(v.assignment&&v.assignment.member!==actor)throw Error();
        if(actor&&!v.rows.every(r=>r.team&&(actor===r.team.author.id||actor===r.team.review.id)))throw Error();
        if(ticket!==epoch.current)return;
        setPage(v);older(mode==="older");setItem(undefined);
        key=v.rows[0]?.id;
        if(!key)return;
        mode="read";
      }
      if(!key)return;
      const seal=mode==="learn"?item?.method?.learnSeal:mode==="propose"?item?.method?.proposalSeal:mode==="withdraw"?item?.method?.withdrawSeal:
        mode==="prefer"||mode==="clear"?item?.method?.choiceSeal:item?.seal;
      const together=mode==="acceptReview";
      if(together&&(!item?.learnOffer||!seal||item.id!==key))throw Error();
      const v=await validated(await api.current({op:together?"accept":mode,requestId:key,...(write?{seal}:{}),
        ...(mode==="learn"?{maxCalls:1}:{}),
        ...(together?{after:{op:"learn",seal:item!.learnOffer!.seal,maxCalls:1}}:{})}),key);
      if(ticket!==epoch.current)return;
      if(together){
        if(v.item?.state!=="accepted"||!v.item.proof?.ownerVerified||
           v.item.proof.snapshot!==item?.proof?.snapshot)throw Error();
        const review=v.item.method?.learning;
        if(!review)setNotice("已签收。尚未核实写法独审进度，请刷新查看本单，不会自动重发。");
        else if(review.role!==item?.learnOffer?.role||review.model!==item?.learnOffer?.model||
          v.item.method?.text!==item?.learnOffer?.text)throw Error();
      }
      if(mode==="learn"&&(!v.item?.method?.learning||v.item.proof?.snapshot!==item?.proof?.snapshot))throw Error();
      if(mode==="propose"&&(!v.item?.method?.proposalId||v.item.method.proposalSeal!==seal||
        v.item.method.seal!==item?.method?.seal||v.item.proof?.snapshot!==item?.proof?.snapshot))throw Error();
      if(actor&&v.item&&!(v.item.team?.author.id===actor||v.item.team?.review.id===actor))throw Error();
      if(actor&&(mode==="withdraw"||item?.method?.learning?.state==="running"&&v.item?.method?.learning?.state!=="running")){
        const profile=await validated(await api.current({op:"member",member:actor}));
        if(ticket!==epoch.current)return;
        setPage(prev=>prev&&{...prev,memory:profile.memory,memoryUnavailable:profile.memoryUnavailable});
      }
      if(mode!=="read"||!past)setPage(prev=>prev?{...prev,
        preferences:v.preferences,resetSeals:v.resetSeals,rows:prev.rows.map(r=>r.id===key?v.rows.find(n=>n.id===key)??r:r)}:v);
      setItem(v.item);
    }catch(e){
      if(ticket===epoch.current){
        setItem(undefined);
        if(mode==="read")markMissing(key);
        fail(describe(e)+(write?" 请刷新核对已登记的结果，系统不会重复提交。":""));
      }
    }finally{
      if(write)flight.current=false;
      if(ticket===epoch.current)setBusy(false);
    }
  }
  useEffect(()=>{void load("latest");return ()=>{epoch.current++}},[]);
  useEffect(()=>{
    if(!item||(item.state!=="running"&&item.method?.learning?.state!=="running")||busy||error)return;
    const timer=window.setTimeout(()=>void load("read",item.id,true),2000);
    return ()=>clearTimeout(timer);
  },[item,busy,error]);
  useEffect(()=>{
    if(!item?.method || item.method.withdrawn || busy || error)return;
    const refresh=()=>{if(!document.hidden)void load("read",item.id,true)};
    window.addEventListener("focus",refresh);
    document.addEventListener("visibilitychange",refresh);
    return ()=>{
      window.removeEventListener("focus",refresh);
      document.removeEventListener("visibilitychange",refresh);
    };
  },[item,busy,error]);
  const target=page?.assignment;
  function appoint(){
    if(!target||busy)return;
    if(m.quickText||m.hidePreview){m.showToast("请先处理当前草稿或取消隐藏预览。");return}
    m.setOrderTarget(target);
    m.setMode("input");
  }
  if(!actor&&!error&&page&&!page.rows.length&&m.space==="deliverables")return <section className="local-orders" aria-label="成员办理">
    <h3>成员办理记录</h3>
    <p>还没有本机任务。交办后，可以在这里看原稿、独审意见、工作记录和签收结果。</p>
    <button className="org-link" type="button" onClick={m.openOrder}>交办一件事</button>
  </section>;
  if(!page?.rows.length&&!error&&!target)return actor?<p className="lg-muted">{busy?"正在核对…":"这位成员还没有本机文字任务。"}</p>:null;
  return <section className="local-orders" aria-label="成员办理">
    <div className="lg-line">
      <h3>成员办理</h3>
      <button className="org-link" type="button" disabled={busy} onClick={()=>void load("latest")}>刷新进度</button>
    </div>
    {error&&<p role="alert">{error}</p>}
    {notice&&<p role="status">{notice}</p>}
    {!actor&&page?.resetSeals&&Object.keys(page.resetSeals).length>0&&<details className="lg-proof">
      <summary>管理常用写法</summary>
      <p className="lg-muted">即使已断开模型或原件暂时打不开，也可以取消下次自动选用。</p>
      {(Object.keys(page.resetSeals) as Kind[]).map(kind=><div key={kind} className="lg-line">
        <span>{assignments[kind].label}</span>
        <button type="button" className="org-link" disabled={busy} onClick={()=>void removePreference(kind,page.preferences![kind]!)}>
          取消{assignments[kind].label}的常用写法</button>
      </div>)}
    </details>}
    {actor&&page?.memoryUnavailable&&<p role="alert">有专业记忆待核对，未计入可用记录。</p>}
    {actor&&page?.memory&&<div>
      <p className="lg-muted">本机专业记忆 {page.memory.entries.length} 条 · 活跃 {page.memory.lines}/200 行 · {page.memory.records} 份独审记录</p>
      {page.memory.entries.map((entry,i)=><button key={entry.source} type="button" className="org-link"
        disabled={busy} onClick={()=>void load("read",entry.source)}>
        查看{page.memory!.entries.length>1?"第 "+(i+1)+" 条":""}写法和依据{entry.references>1?" · 已合并同类 "+entry.references+" 份":""}</button>)}
      {item&&!page.rows.some(r=>r.id===item.id)&&
        <OrderBody m={m} actor={actor} item={item} busy={busy} decide={op=>void load(op,item.id)}/>}
    </div>}
    {target&&!error&&<button className="org-link lg-start" disabled={busy} type="button" onClick={appoint}>
      请{target.name}办理 · {assignments[target.kind].label}</button>}
    {target&&!page?.rows.length&&<p className="lg-muted">还没有办理记录。写下要求后，由这位成员起草、门下复核。</p>}
    {page?.rows.map(r=>{
      const open=item?.id===r.id;
      return <div className="lg-entry" key={r.id}>
        <button type="button" className="lg-row" disabled={busy} aria-expanded={open} onClick={()=>{
          if(open){epoch.current++;setItem(undefined)}else void load("read",r.id);
        }}><span>{assignments[r.kind].label}{open?"":" · "+r.text}</span><small>{summary(open?item!:r)}</small></button>
        {!actor&&r.retireSeal&&(missing===r.id||open&&!item?.method)&&<div className="lg-proof">
          <p className="lg-muted">无法从原件核对写法。可以停止以后选用，保留原记录。</p>
          <button type="button" className="org-link" disabled={busy} onClick={()=>void removePreference(r.kind,r.id,r.retireSeal)}>
            撤回这份任务的写法</button>
        </div>}
        {open&&<OrderBody m={m} actor={actor} item={item!} busy={busy} decide={op=>void load(op,item!.id)}/>}
      </div>;
    })}
    <div className="lg-actions">
      {past&&<button type="button" className="org-link" disabled={busy} onClick={()=>void load("latest")}>回到最新</button>}
      {page?.more&&<button type="button" className="org-link" disabled={busy} onClick={()=>void load("older",page.rows.at(-1)?.id)}>更早的任务</button>}
    </div>
  </section>;
}
