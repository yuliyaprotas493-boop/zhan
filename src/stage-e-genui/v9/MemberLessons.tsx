import {useEffect,useRef,useState} from "react";
import {labels,parseCandidates,parseLesson,parseMethods,methodReference,reference,type Candidate,type LessonReference,type Observation} from "./memberLessons";
import "./styles/member-lessons.css";

type Props={room:string;request:(body:unknown)=>Promise<unknown>;select:(ref:LessonReference)=>void};
type Detail=ReturnType<typeof parseLesson>;
type Change={kind:"rejected"|"stopped"|"reported"} |
  {kind:"confirmed";source:Pick<Observation,"topic"|"revision"|"head">;method:string};
const time=(at:number)=>new Date(at).toLocaleString("zh-CN",{hour12:false});
const mark=(row:Candidate)=>row.rating==="useful" ? "有帮助" : "待核实";

function Result({item}:{item:Observation}) {
  return <><small>{time(item.at)} · 原想法第 {item.revision} 条</small>
    <strong>{item.title}</strong><span>选择「{item.option}」后，{item.text}</span></>;
}

export function MemberLessons({room,request,select}:Props) {
  const [open,expand]=useState(false);
  const [page,list]=useState<ReturnType<typeof parseCandidates>>();
  const [detail,show]=useState<Detail>();
  const [source,pick]=useState<Observation>();
  const [method,write]=useState("");
  const [busy,wait]=useState(false);
  const [error,warn]=useState("");
  const generation=useRef(0);
  const item=detail?.item;
  const eligible=item && !item.blocked && ["pending","stale","stopped"].includes(item.state);
  function clear() {pick(undefined);write("");show(undefined);}
  function close() {++generation.current; expand(false);clear();list(undefined);wait(false);warn("");}
  useEffect(()=>{
    const hide=()=>{if (document.hidden) close();};
    document.addEventListener("visibilitychange",hide);
    return ()=>{++generation.current; document.removeEventListener("visibilitychange",hide);};
  },[room]);
  async function load(row?:Candidate,options?:{before?:number;options?:true;change?:Change;use?:true}) {
    if (busy) return;
    const check=++generation.current;
    wait(true);warn("");
    try {
      const {before,change,use}=options ?? {};
      if (!row) {
        const pageData=parseCandidates(await request({room,...(before && {before})}),room);
        if (check!==generation.current) return;
        clear();list(pageData);
      } else {
        const data=await request({room,turn:row.turn,actor:row.actor,...(before && {before}),
          ...(options?.options && {options:true}),...(change && {requestId:crypto.randomUUID(),version:item?.seal,change})});
        if (check!==generation.current) return;
        const current=parseLesson(data,room,row);
        if (use && item) {select(reference(item,current.item));return;}
        if (change || !options?.options || current.item.seal!==item?.seal) clear();
        pick(undefined);show(current);
      }
    } catch {
      clear();list(undefined);
      warn("暂时无法核对。请刷新查看最新标记、实际结果和权限。");
    } finally {if (check===generation.current) wait(false);}
  }
  return <section className="member-lessons" aria-label="本话题的成员经验">
    <button type="button" className="org-link" aria-expanded={open} onClick={()=>{
      if (open) close(); else {expand(true);void load();}
    }}>本话题的成员经验</button>
    {open && <>
      <p className="org-hint">来自你标记过的回复。仅本人核实，未经独立审核，不会自动影响成员。</p>
      {busy && <p role="status">正在核对…</p>}
      {error && <p role="alert">{error}</p>}
      {!item && <>
        {!page?.rows.length && page && <p>在成员回复上标记「有帮助」或「待核实」后，可在这里查看。</p>}
        {page?.rows.map(row=><button type="button" className="ml-row" key={row.turn+row.actor} disabled={busy}
          onClick={()=>void load(row)}>
          <span>{row.name} · 第 {row.number} 轮 · {mark(row)}</span>
          <small>{time(row.at)}　{labels[row.state]}</small>
        </button>)}
        {page?.next && <button type="button" className="org-link" disabled={busy}
          onClick={()=>void load(undefined,{before:page.next!})}>更早的标记</button>}
      </>}
      {item && <>
        <h4>{item.name} · 第 {item.number} 轮 · {mark(item)} · {labels[item.state]}</h4>
        <details><summary>查看原问题和回复</summary><p>我　{item.question}</p><p>{item.name}　{item.answer}</p></details>
        {item.blocked && <p>{item.blocked}，暂不能使用。</p>}
        {item.observation && <div className="ml-result"><Result item={item.observation}/></div>}
        {item.method && <><p>我核实的做法　{item.method}</p>
          {item.usage && <p>这版做法已用于 {item.usage.used} 次回复，其中其他话题 {item.usage.other} 次。</p>}
          <p className="org-hint">只给这位成员本次参考。回复可能提及做法。可在发送前取消。</p>
          <button type="button" className="org-link" disabled={busy}
            onClick={()=>void load(item,{use:true})}>仅本次使用</button>
          <button type="button" className="org-link" disabled={busy}
            onClick={()=>void load(item,{change:{kind:"stopped"}})}>撤回做法</button>
        </>}
        {eligible && <>
          {!detail.options && <button type="button" disabled={busy} className="org-link"
            onClick={()=>void load(item,{options:true})}>关联实际结果</button>}
          {detail.options && <>
            <p className="org-hint">只选你用过这条建议后记录的结果。时间相近不代表有关。没有对应结果时，请先到原想法记录观察。</p>
            {!detail.options.length && <p>这里没有可关联的“符合预期”记录。</p>}
            {detail.options.map(o=><button type="button" className="ml-row" key={o.topic} aria-pressed={source===o}
              disabled={busy} onClick={()=>pick(o)}><Result item={o}/></button>)}
            {detail.next && <button type="button" className="org-link" disabled={busy}
              onClick={()=>void load(item,{options:true,before:detail.next!})}>更早的结果</button>}
            {source && <form onSubmit={e=>{
              e.preventDefault();
              const {topic,revision,head}=source;
              void load(item,{change:{kind:"confirmed",source:{topic,revision,head},method:method.trim()}});
            }}>
              <label>按实际结果写下做法
                <input type="text" className="org-field" maxLength={160} value={method} disabled={busy}
                  autoComplete="off" placeholder="哪些情况下，怎样做有用？" onChange={e=>write(e.target.value)}/>
              </label>
              <button type="submit" disabled={busy || !method.trim() || method.trim()===item.answer.trim()}
                className="org-link">我已核实并保存</button>
            </form>}
          </>}
        </>}
        {["pending","stale","stopped"].includes(item.state) && <button type="button" className="org-link"
          disabled={busy} onClick={()=>void load(item,{change:{kind:"rejected"}})}>否决候选</button>}
        {item.state!=="reported" && <button type="button" className="org-link" disabled={busy}
          onClick={()=>void load(item,{change:{kind:"reported"}})}>报错并停用</button>}
      </>}
      <button type="button" className="org-link" disabled={busy} onClick={()=>void load()}>
        {item ? "返回候选" : "刷新候选"}
      </button>
    </>}
  </section>;
}

export function OtherMethods({room,actor,member,request,select,active}:Props & {
    actor:string;member:string;active:boolean}) {
  const [open,expand]=useState(false);
  const [page,show]=useState<ReturnType<typeof parseMethods>>();
  const [before,older]=useState<number>();
  const [busy,wait]=useState(false);
  const [error,warn]=useState("");
  const seq=useRef(0);
  function close(){
    seq.current++;expand(false);wait(false);warn("");show(undefined);older(undefined);
  }
  useEffect(()=>{
    if (!active) close();
    const hide=()=>{if(document.hidden)close();};
    document.addEventListener("visibilitychange",hide);
    return ()=>{seq.current++;document.removeEventListener("visibilitychange",hide);};
  },[active,actor,room]);
  async function load(cursor?:number,item?:ReturnType<typeof parseMethods>["methods"][number]){
    if (!active || busy || document.hidden) return;
    const ticket=++seq.current;
    wait(true);warn("");expand(true);
    try {
      const page=parseMethods(await request({op:"methods",room,actor,before:cursor}),room,actor,cursor);
      if (ticket!==seq.current || document.hidden) return;
      if (item) select(methodReference(item,page));
      show(page);older(cursor);
    } catch {
      if (ticket===seq.current) {show(undefined);warn("做法或依据有变化，请重新核对。");}
    } finally {if(ticket===seq.current)wait(false);}
  }
  return <section className="member-lessons" aria-label="其他话题的做法">
    <button type="button" className="org-link" aria-expanded={open}
      onClick={()=>open?close():void load()}>其他话题中核实过的做法</button>
    {open && <>
      <p className="org-hint">仅在本次单聊里给 <bdi>{member}</bdi> 参考。只带入你选的做法，原对话和结果留在原处。</p>
      {busy && <p role="status">正在核对依据…</p>}
      {error && <p role="alert">{error}</p>}
      {page && !page.methods.length && <p>{before || page.next?"这批标记里没有可用做法。":
        "暂无可用做法。先在原话题标记有帮助的回复，再关联实际结果并核实。"}</p>}
      {page?.methods.map(row=><div key={row.turn} className="ml-result">
        <small>{time(row.at)} · 原话题第 {row.number} 轮</small>
        <p>{row.method}</p>
        <button className="org-link" type="button" disabled={busy} onClick={()=>void load(before,row)}>带入本次单聊</button>
      </div>)}
      {page?.next && <button className="org-link" type="button" disabled={busy}
        onClick={()=>void load(page.next!)}>查更早的做法</button>}
      <button type="button" className="org-link" disabled={busy} onClick={()=>void load()}>{before?"回到最新":"重新核对"}</button>
    </>}
  </section>;
}
