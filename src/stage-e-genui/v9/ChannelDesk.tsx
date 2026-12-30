import { useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import type { MembersClient } from "./membersClient";
import { ChannelLines } from "./ChannelLines.tsx";
import {
  channelSnapshot, choiceNames, counts, groups, kindNames, stateNames, summary, taskTree, taskRelations,
  type Branch, type Choice, type Issue, type Row, type Snapshot,
} from "./channelDesk";
import "./styles/taskNavigator.css";
import "./styles/channel-desk.css";
import {SnapshotFiles, type SnapshotControls} from "./SnapshotFiles";

type Choose = (item:Issue, choice:Choice, note:string)=>Promise<void>;
const when = (stamp:number) => new Date(stamp).toLocaleString("zh-CN",{hour12:false});
const hints:Record<Choice,string> = {
  approve:"同意这次申请的全部内容。", reject:"拒绝这次申请的全部内容。",
  delegate:"留给负责人判断，尚未通知对方。", answer:"保存你的答复，尚未发给提问人。",
  resume:"希望从这项任务继续。", reassign:"建议改由同一频道的其他成员接手。",
  cancel:"建议停止这项任务和它下面的所有分支。", read:"从本机未读列表移到记录里。",
  compress:"同意压缩这段对话，尚未实际压缩。", skip:"暂时保留现有对话。",
};

function Fold({title,amount,initial=false,children}:{title:string;amount:number;initial?:boolean;children:ReactNode}) {
  const [open,setOpen] = useState(initial);
  return <details open={open} onToggle={e=>setOpen(e.currentTarget.open)}>
    <summary>{title}<span>{amount}</span></summary>
    {open && children}
  </details>;
}

function Lines({rows,tree,inspect}:{rows:Row[];tree?:Branch[];inspect:(row:Row)=>void}) {
  const [limit,setLimit] = useState(12);
  const [active,setActive] = useState("");
  const last = useRef({id:"",at:0});
  return <div className="cd-lines">
    {rows.slice(0,limit).map((row,i)=>{
      const depth = tree?.[i].depth || 0, focused = active===row.id;
      return <article key={row.id} className="tn-entry" data-child={depth>0 || undefined}
        style={{marginInlineStart:Math.min(depth,7)*12}}>
        <button type="button" className="tn-line" aria-expanded={focused}
          aria-label={(depth ? "子任务　" : "")+row.title} onClick={e=>{
            const double = last.current.id===row.id && performance.now()-last.current.at<350;
            last.current = {id:row.id,at:performance.now()};
            if (e.detail===2 || (double && e.detail!==0)) inspect(row);
            else setActive(focused ? "" : row.id);
          }}>
          <bdi>{row.title}</bdi>
        </button>
        {focused && <div className="tn-focus"><div>
          <p>{summary(row,tree?.[i].missing)}</p>
          <button type="button" aria-haspopup="dialog" onClick={()=>inspect(row)}>查看详情</button>
        </div></div>}
      </article>;
    })}
    {rows.length>limit && <button type="button" onClick={()=>setLimit(limit+24)}>再看 {Math.min(24,rows.length-limit)} 条</button>}
  </div>;
}

function Decision({item,choose,busy}:{item:Issue;choose:Choose;busy:boolean}) {
  const [choice,pick] = useState<Choice|"">("");
  const [note,edit] = useState("");
  return <form data-protect-draft={note.trim() ? "" : undefined} onSubmit={e=>{
    e.preventDefault();
    if (choice && !busy) void choose(item,choice,note);
  }}>
    {item.parts.length>0 && <ul>{item.parts.map((part,i)=><li key={i}>{part}</li>)}</ul>}
    {item.incomplete && <p>有内容未完整显示，请先回原平台核对。</p>}
    <p>原平台不会收到指令，任务状态不变。这里只保存本机决定。</p>
    <label>我的选择
      <select value={choice} disabled={busy} required onChange={e=>{pick(e.target.value as Choice);edit("");}}>
        <option value="">请选择处理方式</option>
        {item.actions.map(key=><option key={key} value={key}>{choiceNames[key]}</option>)}
      </select>
    </label>
    {choice && <>
      <p>{hints[choice]}</p>
      {choice==="reassign" ? <label>接手人
        <select required disabled={busy} value={note} onChange={e=>edit(e.target.value)}>
          <option value="">请选择</option>
          {item.targets.map(name=><option key={name}>{name}</option>)}
        </select></label> : choice!=="read" && <label>{choice==="answer"?"我的答复":"说明（选填）"}
        <textarea value={note} disabled={busy} rows={3} maxLength={500} autoComplete="off" spellCheck={false}
          onChange={e=>edit(e.target.value)} required={choice==="answer"}/>
      </label>}
      <button type="submit" disabled={busy || (["answer","reassign"].includes(choice) && !note.trim())}>
        {busy?"正在保存…":"保存到本机"}
      </button>
    </>}
  </form>;
}

function Detail({row,view,close,inspect,choose,busy,error}:{row:Row;view:Snapshot;close:()=>void;
    inspect:(row:Row)=>void;choose:Choose;busy:boolean;error:string}) {
  const dialog = useRef<HTMLDialogElement>(null);
  const gesture = useRef<{x:number;y:number;top:number}|undefined>(undefined);
  useEffect(()=>{
    const node = dialog.current!;
    node.showModal();
    return ()=>node.close();
  },[]);
  const label = "choice" in row ? "本机记录" : "kind" in row ? kindNames[row.kind] :
    "sender" in row ? "消息队列" : "频道任务";
  const task = "task" in row && view.tasks?.find(t=>t.id===row.task);
  const parent = "parent" in row && row.parent && view.tasks &&
    !taskTree(view.tasks).some(branch=>branch.row.id===row.id && branch.missing) &&
    view.tasks.find(t=>t.id===row.parent);
  const pending = view.attention.filter(t=>t.task===row.id);
  const related = task || view.tasks?.find(t=>t===row);
  const relations = related && taskRelations(view.tasks!,related.id);
  const dismiss = ()=>{if (!busy) close();};
  return <dialog className="cd-detail" aria-label={label+"详情"} ref={dialog}
    onCancel={e=>{e.preventDefault();dismiss();}}
    onDoubleClick={e=>{
      if (!e.currentTarget.querySelector("[data-protect-draft]") && !(e.target as Element).closest("button,form")) dismiss();
    }}
    onTouchStart={e=>{
      e.stopPropagation();
      const point = e.touches[0];
      gesture.current=(e.target as Element).closest("button,form") ? undefined :
        {x:point.clientX,y:point.clientY,top:e.currentTarget.scrollTop};
    }} onTouchEnd={e=>{
      e.stopPropagation();
      const start=gesture.current;
      gesture.current=undefined;
      if (!start || e.currentTarget.querySelector("[data-protect-draft]")) return;
      const dx=e.changedTouches[0].clientX-start.x, dy=e.changedTouches[0].clientY-start.y;
      if ((dx>70 && dx>Math.abs(dy)) || (!start.top && dy>80 && dy>Math.abs(dx))) dismiss();
    }}>
    <div>
      <p>{label}</p>
      <h3><bdi>{row.title}</bdi></h3>
      {row.at!==null && <p>{when(row.at)}</p>}
      {"state" in row && <>
        <p>记录状态　{stateNames[row.state]}</p>
        {row.channel && <p>频道　{row.channel}</p>}
        {"sender" in row ? <>
          <p>从{row.sender||"未署名的成员"}发给{row.owner||"未注明的收件人"}</p>
          {row.attempts!=null && <p>已尝试 {row.attempts} 次{row.maxAttempts ? "，上限 "+row.maxAttempts+" 次":""}</p>}
          {row.nextAttemptAt!=null && <p>原定下次尝试　{when(row.nextAttemptAt)}</p>}
          {row.deliveredAt!=null && <p>原记录送达于 {when(row.deliveredAt)}</p>}
          <p>这里只查看旧版投递记录。重投、暂停或确认送达请回原平台办理。</p>
        </> :
          <p>负责人　{row.owner || "姓名待核对"}</p>}
        {row.parent && <p>上级任务　{parent ? parent.title : "关系待核对"}</p>}
      </>}
      {task && task.title!==row.title && <p>关联任务　{task.title}</p>}
      {"actions" in row && row.task && !task && <p>关联任务未包含在当前记录中，请回原平台核对。</p>}
      {relations && <details>
        <summary>查看关联任务与分支</summary>
        <p>以下是旧记录中的任务关系，实际影响请回原平台核对。</p>
        {relations.ancestors.map(b=><p key={b.row.id}>上级　<bdi>{b.row.title}</bdi> · {stateNames[b.row.state]}{b.missing && " · 上级关系待核对"}</p>)}
        <p>当前任务　<bdi>{relations.selected.row.title}</bdi> · {stateNames[relations.selected.row.state]}
          {relations.selected.missing && " · 上级关系待核对"}</p>
        {relations.children.length ? <><p>下级共 {relations.children.length} 项{relations.children.length>30 && "，这里只列前 30 项"}。</p>
          {relations.children.slice(0,30).map(b=><p key={b.row.id}>下级　<bdi>{b.row.title}</bdi> · {stateNames[b.row.state]}</p>)}</> : <p>记录中没有下级任务。</p>}
      </details>}
      {"detail" in row && row.detail && <p>{row.detail}</p>}
      {"choice" in row && <>
        <p>我的选择　{choiceNames[row.choice]}</p>
        {row.note && <p className="cd-note">{row.choice==="reassign"?"接手人　":""}{row.note}</p>}
        <p>仅保存在本机，未回写原平台。</p>
      </>}
      {"actions" in row && <Decision item={row} choose={choose} busy={busy}/>}
      {pending.map(item=><button type="button" key={item.id} onClick={()=>inspect(item)}>
        {kindNames[item.kind]}　{item.title}</button>)}
      {error && <p role="alert">{error}</p>}
      <button type="button" disabled={busy} onClick={dismiss}>收起详情</button>
    </div>
  </dialog>;
}

function Sections({view,mode,inspect}:{view:Snapshot;mode:string;inspect:(row:Row)=>void}) {
  const tasks=view.tasks, messages=view.queue, queueFirst=mode==="队列";
  const tree=useMemo(()=>taskTree(mode==="待我定"?[]:tasks||[]),[tasks,mode]);
  const pending=view.attention.filter(i=>i.kind!=="reply");
  const replies=view.attention.filter(i=>i.kind==="reply");
  const branches = !!tasks?.length && <Fold title="频道任务树" amount={tasks.length} initial={mode==="谁等谁"}>
    <p>{counts(tasks,true)}</p>
    {tree.some(branch=>branch.missing) && <p>有上级关系待核对，相关任务已单列。</p>}
    <Lines rows={tree.map(branch=>branch.row)} tree={tree} inspect={inspect}/>
  </Fold>;
  const queues = (rows:typeof tasks,title:string)=>!!rows?.length &&
    <Fold title={title} amount={rows.length} initial={queueFirst}>
      <p>{counts(rows,true)}</p>
      {groups(rows).map(g=><Fold key={g.state} title={g.title} amount={g.rows.length}>
        <Lines rows={g.rows} inspect={inspect}/>
      </Fold>)}
    </Fold>;
  return <>
    {mode!=="待我定" && <>
      {!queueFirst && branches}
      {queues(tasks,"任务队列")}
      {queues(messages,"消息队列")}
      {queueFirst && branches}
      {tasks===null && !view.notices.length && <p>未接入频道任务。</p>}
      {tasks?.length===0 && <p>频道记录中还没有任务。</p>}
      {queueFirst && !messages?.length && <p>{messages ? "消息队列为空。" : "未接入消息队列。"}</p>}
    </>}
    {!!pending.length && <Fold title="待我定" amount={pending.length}>
      <p>本机决定不会发给原平台。</p>
      <Lines rows={pending} inspect={inspect}/>
    </Fold>}
    {!!view.lines?.length && <ChannelLines groups={view.lines} approvalsOnly={mode==="待我定"}/>}
    {!!replies.length && <Fold title="频道回复" amount={replies.length}>
      <Lines rows={replies} inspect={inspect}/>
    </Fold>}
    {!!view.history.length && <Fold title="本机处置记录" amount={view.historyCount??view.history.length}>
      <p>仅保存在本机，未回写原平台。{(view.historyCount??0)>view.history.length?"这里只列最近两百条。":""}</p>
      <Lines rows={view.history} inspect={inspect}/>
    </Fold>}
    {mode==="待我定" && !pending.length && !view.notices.length && <p>本机暂无待定的频道事项。</p>}
  </>;
}

export function ChannelDesk({client,mode,picker,changed}:{client:MembersClient;mode:string;picker?:SnapshotControls;changed?:()=>void}) {
  const [view,show] = useState<Snapshot>();
  const [detail,inspect] = useState<Row>();
  const [error,warn] = useState("");
  const [notice,tell] = useState("");
  const [busy,wait] = useState(false);
  const seq = useRef(0);
  async function refresh(change?:{id:string;choice:Choice;note:string}) {
    const turn=++seq.current;
    wait(true);warn("");tell("");
    try {
      const result=await channelSnapshot(client,change);
      if (turn!==seq.current) return;
      show(result);
      inspect(undefined);
      if (change) {
        tell("已在本机记录，未发送给原平台。");
        changed?.();
      }
    } catch (reason) {
      if (turn!==seq.current) return;
      const message=reason instanceof Error ? reason.message : "无法确认结果，请刷新核对。";
      if (!change || message.includes("已停止提供")) {show(undefined);inspect(undefined);}
      warn(message);
    } finally {if (seq.current===turn) wait(false);}
  }
  useEffect(()=>{
    show(undefined);inspect(undefined);
    void refresh();
    return ()=>{seq.current++;};
  },[client]);
  const choose:Choose = async (item,choice,note)=>{
    if (!busy) await refresh({id:item.id,choice,note});
  };
  if (view && !view.connected && !view.notices.length && mode==="待我定") return null;
  return <section className="task-navigator channel-desk" aria-label="频道记录">
    {view?.connected && <p className="cd-caption">旧版记录　仅供本机核对</p>}
    {view?.notices.map(message=><p key={message} role="alert">{message}</p>)}
    {view && !view.connected && !view.notices.length && (picker ?
      <SnapshotFiles read={picker.read} changed={()=>{picker.changed();void refresh();}}/> :
      <p>频道任务尚未连接。</p>)}
    {view?.connected && <Sections key={mode} view={view} mode={mode} inspect={inspect}/>}
    {view && detail && <Detail key={detail.id} view={view} row={detail} inspect={inspect}
      close={()=>inspect(undefined)} choose={choose} busy={busy} error={error}/>}
    {!detail && error && <p role="alert">{error}</p>}
    {notice && <p role="status">{notice}</p>}
    {(view?.connected || view?.notices.length || error || busy) && <button type="button" className="cd-refresh"
      disabled={busy} onClick={()=>void refresh()}>{busy?"正在核对…":"刷新频道记录"}</button>}
  </section>;
}
