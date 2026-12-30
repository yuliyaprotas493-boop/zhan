import {useEffect,useRef,useState} from "react";
import {TopicTodo} from "./ExternalIntake";
import {IntakeError} from "./externalIntake";
import type {MuseV9Model} from "./shellModel";
import {crewTodo,crewView,localCalculation,routes,quoted,type Citation,type Reply,type Choice,type CrewView,type Item,type ReadCrew} from "./crew_pair.ts";
import "./styles/crew-pair.css";

const labels={group:"OpenCode 和 Codex 依次回答",opencode:"只问 OpenCode",codex:"只问 Codex"};
const states={running:"已登记，等待本机答复。",uncertain:"结果还不清楚，保留预留次数。",answered:"已收到回复，已对照消息原件。"};

type Follow={source:Item;answer:Reply;other:boolean};
type Draft=Follow & {question:string;quote:string;task:string};
type NextTurn={citation:Citation;text:string;choice:Exclude<Choice,"group">};
function startDraft({source,answer,other}:Follow):Draft {
  const question=Array.from(source.text).slice(0,36).join("");
  const quote=Array.from(answer.text.trim().split(/\s/u)[0]).slice(0,24).join("");
  const math=source.checks?.[0]?.match(/^按提问复算，(.+)。$/)?.[1]?.replace(/\s/g,"");
  const review=math?`本机复算${math}。请核对并纠正。`:"";
  const task=review && Array.from(quoted({question,quote})+review).length<=80?
    review:other?"请独立核对并指出错误。":"请补充依据。";
  return {source,answer,other,question,quote,task};
}
function Followup({from,busy,edit,send,cancel}:{
  from:Draft;busy:boolean;edit:(from:Draft)=>void;send:(next:NextTurn)=>void;cancel:()=>void;
}){
  const {source,answer,other,question,quote,task}=from;
  const client=answer.client;
  const choice=(client==="OpenCode")!==other ? "opencode" : "codex";
  const citation={requestId:source.requestId,client,replyDigest:answer.replyDigest,question,quote};
  const prefix=quoted(citation);
  const text=prefix+task;
  const count=Array.from(text).length;
  const invalid=!question||!quote||!source.text.includes(question)||!answer.text.includes(quote);
  const tooLong=count>80||new TextEncoder().encode(text).length>256;
  const ref=useRef<HTMLElement>(null);
  useEffect(()=>{ref.current?.scrollIntoView({block:"center",behavior:"instant"});},[]);
  return <section aria-label="引用原答" className="crew-follow" ref={ref}>
    <strong>{other?"请另一位核对":"继续追问"} · {routes[choice][0]}</strong>
    <p>摘自 {client} 的问答。可删短成原文中连续的一段，只传下方预览，不带其他聊天记录。</p>
    <label>原问题摘录<input className="org-field" value={question} disabled={busy}
      maxLength={80} onChange={e=>edit({...from,question:e.target.value})}/></label>
    <label>回复摘录<input className="org-field" value={quote} disabled={busy}
      maxLength={80} onChange={e=>edit({...from,quote:e.target.value})}/></label>
    <label>这次要做什么<textarea className="org-field" value={task} disabled={busy} rows={2}
      data-protect-draft="" maxLength={80} onChange={e=>edit({...from,task:e.target.value})}/></label>
    <p>将发送给 {routes[choice][0]}，共 {count} / 80 字</p>
    <p className="cd-note"><bdi>{text}</bdi></p>
    {invalid ? <p role="alert">请使用原问题和答复中的原文。</p> : tooLong ?
      <p role="alert">请缩短摘录或要求，整句最多 80 字。</p> : /\s/u.test(text)?
      <p role="alert">请选择不含空格的摘录和要求。</p> : null}
    <div className="rc-actions">
      <button className="org-link" type="button" disabled={busy||invalid||tooLong||!task||/\s/u.test(text)}
        onClick={()=>send({citation,text,choice})}>授权 1 次本机回复</button>
      <button type="button" className="org-link" disabled={busy} onClick={cancel}>取消引用</button>
    </div>
  </section>;
}

type LinkProps={read:ReadCrew;owner?:MuseV9Model};
function ToTopic({item,answer,read,owner}:{item:Item;answer:Reply}&LinkProps) {
  const [open,toggle]=useState(false);
  if(!owner?.personalSpace || !owner.org.enabled)return null;
  async function verify() {
    const result=await read();
    const source=result.status===200 && crewView(result.body).items.find(i=>i.requestId===item.requestId);
    if(!source || source.state!=="answered" || source.journalDigest!==item.journalDigest ||
       source.at!==item.at || source.text!==item.text ||
       JSON.stringify(source.checks)!==JSON.stringify(item.checks) ||
       !source.answers?.some(a=>a.client===answer.client && a.replyDigest===answer.replyDigest &&
         a.resultDigest===answer.resultDigest && a.text===answer.text))
      throw new IntakeError("未能核对这条原答，请回到群答记录重新查看。");
  }
  return <details className="external-intake" onToggle={e=>toggle(e.currentTarget.open)}
    onDoubleClick={e=>e.stopPropagation()}>
    <summary>把这条回复记为待办</summary>
    {open&&<>
      <p>将带入问题、原答和摘要编号。有本机复算时一并带入，保存前可以编辑。</p>
      <TopicTodo m={owner} row={crewTodo(item,answer)} verify={verify}/>
    </>}
  </details>;
}

function Answer({item,close,follow,prior,read,owner}:{item:Item;close:()=>void;follow?:(from:Follow)=>void;prior?:()=>void}&LinkProps) {
  const ref=useRef<HTMLDialogElement>(null);
  const touch=useRef<{x:number;y:number;top:number}>(null);
  useEffect(()=>{
    const dialog=ref.current!;
    dialog.showModal();
    return ()=>dialog.close();
  },[]);
  return <dialog ref={ref} className="cd-detail crew-answer" aria-label="本机群答详情"
    onCancel={e=>{e.preventDefault();close();}} onDoubleClick={close}
    onTouchStart={e=>{
      e.stopPropagation();
      const point=e.touches[0];
      touch.current={x:point.clientX,y:point.clientY,top:e.currentTarget.scrollTop};
    }} onTouchEnd={e=>{
      e.stopPropagation();
      const start=touch.current;touch.current=null;
      if (!start) return;
      const dx=e.changedTouches[0].clientX-start.x,dy=e.changedTouches[0].clientY-start.y;
      if ((dx>70 && dx>Math.abs(dy)) || (!start.top && dy>80 && dy>Math.abs(dx))) close();
    }}>
    <div>
      <p>{new Date(item.at).toLocaleString("zh-CN",{hour12:false})}</p>
      {item.citation && <p>已核对 {item.citation.client} 的原问和回复摘录，交给 {routes[item.choice][0]} 继续处理。</p>}
      {prior && <button type="button" className="org-link" onClick={prior}>查看被引用的问答</button>}
      <h3><bdi>{item.text}</bdi></h3>
      {!!item.checks?.length && <section aria-label="本机复算"><strong>本机复算</strong>
        {item.checks.map((note,i)=><p key={i}>{note}</p>)}
      </section>}
      {item.answers?.map(({client,model,text,version,usage,elapsedMs},i)=>
        <section key={client} aria-label={client+" 的答复"}>
          <strong>{client}</strong>
          <p className="cd-note"><bdi>{text}</bdi></p>
          <p>客户端 {version}，本机模型 {model}</p>
          <p>输入 {usage.prompt}，输出 {usage.completion}，合计 {usage.total} 个词元。问答耗时 {(elapsedMs/1000).toFixed(1)} 秒。</p>
          {follow && <div className="rc-actions">
            <button type="button" className="org-link" onClick={()=>follow({source:item,answer:item.answers![i],other:false})}>继续问 {client}</button>
            <button type="button" className="org-link" onClick={()=>follow({source:item,answer:item.answers![i],other:true})}>请 {client==="OpenCode"?"Codex":"OpenCode"} 核对</button>
          </div>}
          <ToTopic item={item} answer={item.answers![i]} owner={owner} read={read}/>
        </section>)}
      {item.state==="answered" ? <>
        <p>已核对提问、消息日志、结果原件和模型回执。内容仍需本人判断。</p>
        {item.choice==="group" && <p>两个客户端使用同系列的不同模型，分别回答同一问题，未互审。</p>}
      </> : <p>{states[item.state]}已预留 {item.maxCalls} 次，不会自动重发。</p>}
      <p>双击、右滑或下滑收起</p>
    </div>
  </dialog>;
}

function Session({read,active,owner}:LinkProps&{active:boolean}) {
  const [data,show]=useState<CrewView>();
  const [choice,pick]=useState<Choice>("group");
  const [text,edit]=useState("");
  const [focus,choose]=useState("");
  const [follow,setFollow]=useState<Draft>();
  const [sum,report]=useState("");
  const [detail,open]=useState("");
  const sent=useRef<{requestId:string;text?:string;choice?:Choice;citation?:Citation}>(undefined);
  const [busy,wait]=useState(false);
  const [error,warn]=useState("");
  const revision=useRef(0);
  const last=useRef({id:"",at:0});
  const running=data?.items.find(i=>i.state==="running");
  const selected=data?.items.find(i=>i.requestId===detail);
  const calls=routes[choice].length;
  async function calculate() {
    if (!data||!text||busy)return;
    const seq=++revision.current;
    wait(true);report("");warn("");
    try {
      const response=await read({op:"calculate",text,revision:data.revision});
      if (seq!==revision.current)return;
      if (response.status!==200)throw Error();
      const answer=localCalculation(response.body,data.revision);
      report(answer ?? "需要明确的总额、一项数量和单价。含优惠、多种价格或单位不一致时无法判断。");
    } catch {
      if(seq===revision.current)warn("本机未能核对，请检查问题或刷新记录。没有发给任何客户端。");
    } finally {if(seq===revision.current)wait(false);}
  }
  function calculator() {
    return <>
      <button className="org-link" type="button" disabled={busy||!text.trim()} onClick={()=>void calculate()}>
        只在本机算，不用模型</button>
      {sum&&<p className="cd-note" role="status">{sum} 未消耗群答次数。</p>}
    </>;
  }
  async function submit(body?:{op:"start"|"stop";requestId:string;revision:string;text?:string;choice?:Choice;maxCalls?:number;citation?:Citation}) {
    const seq=++revision.current;
    if (body?.op==="start")sent.current=body;
    wait(true);warn("");
    try {
      const result=await read(body);
      if (seq!==revision.current) return;
      if (result.status!==200) {
        show(undefined);
        warn(result.status===409 && result.body?.error ? result.body.error : "暂时读不到本机记录，请先核对，不要重发。");
        return;
      }
      const next=crewView(result.body);
      show(next);
      const prior=sent.current;
      if (prior && next.items.some(i=>i.requestId===prior.requestId && i.text===prior.text && i.choice===prior.choice)) {
        if(prior.citation)setFollow(undefined);
        else {edit("");report("");}
        choose(prior.requestId);
      }
      sent.current=undefined;
    } catch {
      if (seq===revision.current) {show(undefined);warn("本机记录暂时无法核对，请先重读。");}
    } finally {if (seq===revision.current) wait(false);}
  }
  useEffect(()=>{
    if (active)void submit();
    else {choose("");open("");}
    return ()=>{revision.current++;};
  },[read,active]);
  useEffect(()=>{
    if (!active || !running || busy) return;
    const timer=window.setTimeout(()=>void submit(),4000);
    return ()=>window.clearTimeout(timer);
  },[active,running,busy]);
  return <>
    {follow&&<span hidden data-protect-draft=""/>}
    {error && <p role="alert">{error}</p>}
    {follow&&(!data||running||data.remaining===0)&&<button type="button" className="org-link" disabled={busy}
      onClick={()=>setFollow(undefined)}>放弃引用草稿</button>}
    {!data && busy && <p role="status">正在核对本机记录…</p>}
    {data && <>
      {data.enabled ? <>
        <p>本机群答累计上限 {data.limit} 次，已用 {data.used} 次，预留 {data.reserved} 次，还可用 {data.remaining} 次。</p>
        {running ? <div className="rc-actions">
          <button className="org-link" type="button" disabled={busy} onClick={()=>void submit({
            op:"stop",requestId:running.requestId,revision:data.revision
          })}>停止本次群答</button>
          <p>中断后仍会保留结果未明的次数。</p>
        </div> : data.remaining>0 ? follow ? <Followup from={follow} busy={busy} edit={setFollow}
          cancel={()=>setFollow(undefined)} send={turn=>void submit({...turn,op:"start",maxCalls:1,
            requestId:crypto.randomUUID(),revision:data.revision})}/> : <>
          <select className="org-field" aria-label="选择本机客户端" value={choice}
            disabled={busy} onChange={e=>pick(e.target.value as Choice)}>
            {Object.entries(labels).map(([k,v])=><option key={k} value={k}>{v}</option>)}
          </select>
          <textarea className="org-field" aria-label="本机群答问题" placeholder="用一句中文提问，不含空格，最多 80 字"
            rows={3} maxLength={80} value={text} disabled={busy} data-protect-draft={text?"":undefined}
            onChange={e=>{edit(e.target.value);report("");warn("");}}/>
          {/预算|余额|剩|超支/.test(text)&&calculator()}
          <p>只发送上面这句话。{choice==="group"?"两套 Qwen 模型分别作答。":"使用本机 Qwen 模型。"}不连接外网，不执行工具。</p>
          {calls>data.remaining ? <p>剩余次数不足，请只选一个客户端。</p> :
            <button className="org-link" type="button" disabled={busy || !text.trim()} onClick={()=>void submit({
              op:"start",requestId:crypto.randomUUID(),revision:data.revision,text,choice,maxCalls:calls
            })}>授权 {calls} 次本机回复</button>}
        </> : <p>本机群答已达上限，不再发送。</p>}
      </> : <p>本机群答未启用。启动时需指定两套模型、官方客户端、推理程序和累计上限。</p>}
      {(!data.enabled||data.remaining===0)&&!running&&<details>
        <summary>不用模型也能核算预算</summary>
        <p>写一笔采购的总额、数量与单价，按算式核对余额。只在本机处理，不登记为群答记录。</p>
        <textarea className="org-field" aria-label="本机核算问题" placeholder="预算120元，买4本，每本25元，余额多少元？"
          rows={3} maxLength={80} value={text} disabled={busy} data-protect-draft={text?"":undefined}
          onChange={e=>{edit(e.target.value);report("");warn("");}}/>
        {calculator()}
      </details>}
      {!!data.items.length && <p>最近的提问，最多显示 12 条</p>}
      {data.items.map(row=><article key={row.requestId} className="tn-entry">
        <button type="button" className="tn-line" aria-expanded={focus===row.requestId} onClick={e=>{
          const double=last.current.id===row.requestId && performance.now()-last.current.at<350;
          last.current={id:row.requestId,at:performance.now()};
          if (e.detail===2 || (double && e.detail!==0)) open(row.requestId);
          else choose(focus===row.requestId?"":row.requestId);
        }}><bdi>{row.text}</bdi></button>
        {focus===row.requestId && <div className="tn-focus"><div>
          <p role="status">{row.checks?.length ? "已收到回复，详情含本机复算。" : states[row.state]}</p>
          <button type="button" aria-haspopup="dialog" onClick={()=>open(row.requestId)}>查看详情</button>
        </div></div>}
      </article>)}
      {selected && <Answer key={selected.requestId} item={selected} owner={owner} read={read} close={()=>open("")}
        prior={selected.citation && data.items.some(i=>i.requestId===selected.citation?.requestId)?
          ()=>open(selected.citation!.requestId):undefined}
        follow={data.remaining>0&&!busy&&!running&&!follow ? from=>{open("");warn("");setFollow(startDraft(from));} : undefined}/>}
    </>}
    <button className="org-link" type="button" disabled={busy} onClick={()=>void submit()}>重新核对群答记录</button>
  </>;
}

export function CrewPair({read,owner}:LinkProps) {
  const [active,toggle]=useState(false);
  return <details className="cd-connections crew-pair" onToggle={e=>toggle(e.currentTarget.open)}>
    <summary>本机顺序群答</summary>
    <Session read={read} owner={owner} active={active}/>
  </details>;
}
