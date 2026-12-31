import {useEffect,useRef,useState} from "react";
import {titleOf} from "./conversationClient";
import {isPending} from "./deliveryJournal";
import {modeNames,readJobs,stateKeys,stateNames,type JobPage,type State} from "./roomJobs";
import type {MuseV9Model} from "./shellModel";
import "./styles/room-jobs.css";

type Props={m:MuseV9Model};

function Rounds({m}:Props) {
  const o=m.org;
  const [room,pick]=useState("");
  const [state,filter]=useState<State>();
  const [before,older]=useState<number>();
  const [reload,refresh]=useState(0);
  const [page,show]=useState<JobPage>();
  const [error,warn]=useState("");
  const latest=useRef(o);
  latest.current=o;
  const tree=m.taskMode==="谁等谁";
  const topics=o.rooms.filter(r=>r.goal==null);
  const revision=topics.map(r=>[r.id,r.revision,...r.jobs.map(j=>j.state)].join("/")).join("|");
  useEffect(()=>{
    let live=true;
    const query={room:room||undefined,state,before};
    warn("");
    latest.current.jobs(query).then(raw=>{
      if (live) show(readJobs(raw,query,latest.current.rooms));
    }).catch(()=>{
      if (live) {show(undefined);warn("未能核对本机回复任务，请刷新。");}
    });
    return ()=>{live=false;};
  },[room,state,before,reload,revision]);
  function reset(cursor?:number) {show(undefined);older(cursor);refresh(v=>v+1);}
  function jump(id:string,turn:number) {
    if (o.jump(id,turn)) m.enterAiBook(m.space);
  }
  const total=page && stateKeys.reduce((n,k)=>n+page.counts[k],0);
  return <section className="pj-rounds" aria-label="本机回复任务">
    <div className="pj-options">
      <select aria-label="按话题查看分工" value={room} onChange={e=>{pick(e.target.value);reset();}}>
        <option value="">全部话题</option>
        {topics.map(r=><option key={r.id} value={r.id}>{titleOf(r,o.bots)}{r.archived?"（已归档）":""}</option>)}
      </select>
      <select aria-label="按回复状态筛选" value={state??""} onChange={e=>{filter(e.target.value as State || undefined);reset();}}>
        <option value="">全部状态{page?" "+total:""}</option>
        {stateKeys.map(k=><option key={k} value={k}>{stateNames[k]}{page?" "+page.counts[k]:""}</option>)}
      </select>
      <button type="button" onClick={()=>reset()}>{before?"回最新":"刷新"}</button>
    </div>
    {error ? <p role="alert">{error}</p> : !page ? <p role="status">正在核对本机任务…</p> : <>
      <p>{total ? <>共 {total} 次分工，{page.counts.running} 条回复中，{page.counts.queued} 条排队，{page.counts.answered} 条已回复。
        {!!(page.counts.unknown+page.counts.cancelled) && <>另有 {page.counts.unknown} 条结果待核，{page.counts.cancelled} 条已取消。</>}
        {state && "筛选保留同轮其他成员，方便核对分工。"}
        {tree && "按派发时的先后关系列出，实际转交见原话题的脉络。"}
      </> : "这里记录你发给本机成员的回复任务。只存笔记不会产生任务。"}</p>
      {!!total && !page.rows.length && <p>没有符合条件的轮次。</p>}
      {page.rows.map(row=>{
        const topic=topics.find(t=>t.id===row.room);
        if (!topic) return null;
        return <div className="pj-round" key={row.room+"-"+row.turn}>
          <button type="button" className="pj-title" onClick={()=>jump(row.room,row.turn)}>
            <bdi>{titleOf(topic,o.bots)}{topic.archived && "（已归档）"}</bdi>
            <span>第 {row.turn} 轮 · {modeNames[row.mode]} ›</span>
          </button>
          {row.quoted!==null && <button type="button" onClick={()=>jump(row.room,row.quoted!)}>查看引用 · 第 {row.quoted} 轮</button>}
          <ol>
            {row.members.map(job=>{
              const prior=row.members.filter(j=>job.after.includes(j.job));
              return <li key={job.job}>
                <div><bdi>{job.name}</bdi><span className={job.state===state?"pj-match":undefined}>{stateNames[job.state]}</span></div>
                {tree && <small>{prior.length ? <>{row.mode==="brief"?"汇总":"接续"} <bdi>{prior.map(j=>j.name).join("、")}</bdi> 的回复</> :
                  row.members.length>1?"无需等待其他成员":"独立回答"}</small>}
              </li>;
            })}
          </ol>
          {!tree && <small>{new Date(row.at).toLocaleString("zh-CN",{hour12:false})} 发起</small>}
        </div>;
      })}
      {page.next!==null && <button type="button" onClick={()=>reset(page.next!)}>查看更早的分工</button>}
    </>}
  </section>;
}

export function PersonalJobs({m}:Props) {
  if (!m.personalSpace || !m.org.enabled) return null;
  const pending=m.org.delivery.entries.filter(isPending).length;
  if (!pending && m.taskMode==="清单" && m.surface!=="dispatch" && !m.org.rooms.some(r=>r.latest)) return null;
  return <section className="task-navigator pj" aria-label="个人任务视图">
    <div className="tn-modes">
      {(["清单","队列","谁等谁"] as const).map(name=><button key={name} type="button" aria-pressed={m.taskMode===name}
        onClick={()=>m.setTaskMode(name)}>{name}</button>)}
      <button type="button" onClick={()=>m.org.setPanel("outgoing")}>发件箱{!!pending && " "+pending}</button>
    </div>
    {m.taskMode!=="清单" && <Rounds m={m}/>}
  </section>;
}
