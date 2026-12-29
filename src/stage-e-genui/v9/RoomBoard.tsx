import {useEffect, useRef, useState} from "react";
import {active, available, ConversationError, titleOf, type Room} from "./conversationClient";
import {shortName} from "./BotMark";
import {moment} from "./OrganizationHome";
import type {MuseV9Model} from "./shellModel";
import type {BoardTab} from "./useOrganization";
import "./styles/roomBoard.css";

type Props = {m:MuseV9Model;room:Room};
type Task = {key:string;issueId?:string;text:string;person:string|null;done:boolean;source?:{turn:number;name:string}};
type Event = {n:number;current:boolean;at:number} & (
  | {type:"lead";previous:string;person:string}
  | {type:"memory";text:string}
  | ({type:"todo"|"edit"|"done"} & Task));
type Board = {lead:string;boardVersion:number;revision:number;archived:boolean;tasks:Task[];memory:string;
  history:Event[];before:number|null};
type Page = Pick<Board,"history"|"before"|"boardVersion">;

export function BoardTabs({m,room}:Props) {
  const o=m.org;
  const tabs:Record<BoardTab,string>={members:"成员",todos:"待办"+(room.todoCount ? " "+room.todoCount : ""),
    memory:"约定",handoff:"交接"};
  return <div className="rb-tabs" role="group" aria-label="话题管理">
    {(Object.keys(tabs) as BoardTab[]).map(key=><button type="button" key={key} disabled={o.busy}
      aria-pressed={o.panel===key} onClick={()=>o.setPanel(key)}>{tabs[key]}</button>)}
  </div>;
}

export function RoomBoard({m,room,tab,target}:Props & {tab:Exclude<BoardTab,"members">;target?:{key:string;person:string}}) {
  const o=m.org;
  const [board,render]=useState<Board>();
  const destination=useRef<HTMLLIElement>(null);
  useEffect(()=>{
    if (target && !o.draft.todo) destination.current?.scrollIntoView({block:"nearest"});
  },[target,!!board]);
  const [hint,tell]=useState("");
  const [next,choose]=useState("");
  const [reading,wait]=useState(true);
  const generation=useRef(0);
  const read=async (before?:number) => {
    const ticket=++generation.current;
    wait(true);
    tell("");
    try {
      const writing=tab==="todos" ? o.draft.todo : tab==="memory" ? o.draft.memory : undefined;
      const result=await o.board({room:room.id,before,probe:writing?.token});
      if (ticket!==generation.current) return;
      if (before && board) {
        const page=result as unknown as Page;
        if (page.boardVersion!==board.boardVersion) tell("有新记录，请刷新后再查看。");
        else render({...board,history:board.history.concat(page.history),before:page.before});
      } else if (Array.isArray(result.tasks)) {
        const view=result as unknown as Board;
        render(view);
        const receipt=result.receipt as undefined | {key:string;text:string;person?:string|null;issueId?:string};
        if (receipt && writing) {
          if (tab==="todos" && o.draft.todo) {
            if (o.draft.todo.issueId && receipt.issueId!==o.draft.todo.issueId) {
              tell("同编号待办的工单标识不一致。草稿仍保留，请核对原待办。");
              return;
            }
            const match=receipt.text===writing.text.trim() && receipt.person===o.draft.todo.person;
            o.edit({todo:match ? undefined : {...o.draft.todo,key:receipt.key,token:crypto.randomUUID()}});
            tell(match ? "这项待办已保存，没有重复添加。" : "原待办已经保存。这里保留了之后编辑的内容。");
          } else if (tab==="memory" && receipt.text===writing.text.trim()) {
            o.edit({memory:undefined});tell("这份约定已经保存。");
          }
        }
      }
      else tell("读取失败，请刷新。");
      o.refreshNow();
    } catch (e) { if (ticket===generation.current) tell(reason(e)); }
    finally { if (ticket===generation.current) wait(false); }
  };
  useEffect(()=>{
    void read();
    return ()=>{++generation.current;};
  },[room.id]);
  function reason(error:unknown) {
    return error instanceof ConversationError ? error.message : "未收到结果，请刷新核对。";
  }
  if (!board) return <p className="org-hint" role="status">{reading ? "正在读取…" : hint}
    {!reading && <button type="button" className="org-link" onClick={()=>void read()}>重新读取</button>}</p>;
  const {tasks,memory,history,lead,boardVersion,revision}=board;
  const {todo,memory:writing}=o.draft;
  const people=o.bots.filter(p=>room.people.includes(p.id));
  const name=(id:string|null)=>id ? shortName(people.find(p=>p.id===id)) : "我";
  const changed=room.boardVersion>boardVersion || room.revision!==revision || board.archived!==room.archived;
  const locked=reading || o.busy || !!o.pending;
  const disabled=locked || changed || room.archived;
  const save=async (change:object,notice:string,token=crypto.randomUUID() as string) => {
    if (disabled) return false;
    tell("");
    try {
      const result=await o.board({room:room.id,revision,boardVersion,requestId:token,change});
      if (!Array.isArray(result.tasks)) throw Error();
      render(result as unknown as Board);
      tell(notice);
      return true;
    } catch(e) { tell(reason(e));return false; }
  };
  const begin=(t?:Task)=> {
    if (todo) { tell("先处理正在编辑的待办。");return; }
    o.edit({todo:{key:t?.key,person:t?.person ?? null,text:t?.text ?? "",token:crypto.randomUUID(),version:boardVersion}});
    tell("");
  };
  const remember=(text:string)=>o.edit({memory:{text,version:writing?.version ?? boardVersion,token:crypto.randomUUID()}});
  const toChat=(text:string,person?:string|null)=>{
    const draft=o.draft;
    if (draft.text || draft.quote || draft.titles?.length) {
      tell("对话中还有草稿。请先处理，原文已保留。");return;
    }
    if (person && !people.some(p=>p.id===person && available(p))) {
      tell("这位成员当前不可咨询，请更改人选。");return;
    }
    // A personal reminder is local even in a connected multi-person room.
    // Never inherit the last round's list of recipients or consensus mode.
    o.edit(person ? {text,mode:"ask",to:person,named:undefined} :
      {text,mode:"ask",to:undefined,named:undefined,connection:null});
    o.setPanel(undefined);
    o.latest();
    m.forceBookPage(1);
  };
  const toggle=async (task:Task)=>save({type:"done",key:task.key,done:!task.done},
    task.done ? "已恢复待办。" : "已标为处理完，可在下方恢复。");
  const taskRow=(task:Task)=><li key={task.key} ref={target?.key===task.key ? destination : undefined}
    aria-current={target?.key===task.key || undefined}>
    <p>{task.text}</p>
    <div className="rb-actions">
      <button type="button" disabled={disabled || !!todo} onClick={()=>void toggle(task)}>{task.done ? "恢复待办" : "我已处理"}</button>
      {!task.done && <button type="button" disabled={disabled || !!todo} onClick={()=>begin(task)}>编辑</button>}
      {!task.done && <button type="button" disabled={disabled} onClick={()=>toChat(task.text,task.person)}>
        {task.person ? "起草给"+name(task.person) : "带入草稿"}</button>}
      {task.source && <button type="button" onClick={()=>{if(o.jump(room.id,task.source!.turn)) m.forceBookPage(1);}}>
        {task.source.name} · 第 {task.source.turn} 条原话</button>}
    </div>
  </li>;
  const past=history.flatMap(x=>x.type==="done" && x.current && x.done ? [x] : []);
  const draft=tab==="memory" ? writing : tab==="todos" ? todo : undefined;
  const stale=!!draft && draft.version!==boardVersion;
  const availablePeople=people.filter(available);
  const transfer=[titleOf(room,o.bots),"当前负责人　"+name(lead),"成员　"+room.people.map(name).join("、"),
    "", "约定",memory || "未记录","", "未处理事项（仅为本机备忘，未派发）",
    ...tasks.map(t=>"- "+(t.person ? "拟请"+name(t.person) : "我")+"　"+t.text+(t.source ? "　见第 "+t.source.turn+" 条" : "")),
    ...(tasks.length ? [] : ["无"]), "", "仅含当前约定和待办，不含聊天全文、授权或签收。"].join("\n");
  const download=async ()=>{
    if (changed || locked) return;
    const ticket=++generation.current;
    wait(true);
    try {
      const latest=await o.board({room:room.id});
      if (ticket!==generation.current) return;
      if (latest.boardVersion!==boardVersion || latest.revision!==revision || latest.archived!==room.archived) {
        tell("交接内容已有更新。请刷新并核对后再下载。");
        o.refreshNow();
        return;
      }
      const file=document.createElement("a");
      file.download="绽-话题交接.txt";
      file.href=URL.createObjectURL(new Blob([transfer],{type:"text/plain;charset=utf-8"}));
      file.click();
      setTimeout(()=>URL.revokeObjectURL(file.href),30000);
    } catch (e) { tell(reason(e)); }
    finally { if (ticket===generation.current) wait(false); }
  };
  return <div className="room-board">
    <div className="rb-bar"><span>{room.archived ? "已归档 · 只读" : changed ? "话题有更新，请刷新" :
      tab==="memory" ? "只在这个话题保留，带入草稿后才可发送" :
      tab==="todos" ? "个人备忘，选人不会派发" : "只影响此话题，不改变正式任命"}</span>
      <button type="button" disabled={locked} onClick={()=>void read()}>{reading ? "读取中…" : "刷新"}</button></div>
    {hint && <p role="status" className="org-hint">{hint}</p>}
    {stale && <p role="status" className="org-hint">草稿写于旧版。请先核对下方最新记录。
      <button type="button" className="org-link" disabled={disabled} onClick={()=>{
        const update={version:boardVersion,token:crypto.randomUUID()};
        if (tab==="memory" && writing) o.edit({memory:{...writing,...update}});
        if (tab==="todos" && todo) o.edit({todo:{...todo,version:boardVersion}});
      }}>已核对，保留草稿</button></p>}
    {tab==="todos" && <>
      {target && <button type="button" className="org-link" onClick={()=>o.openTodos(target.person)}>返回对话待办</button>}
      {!room.archived && (todo ? <form onSubmit={async e=>{
        e.preventDefault();
        if (disabled || stale || !todo.text.trim()) return;
        const change=todo.key ? {type:"edit",key:todo.key} : {type:"todo",source:todo.source ?? null,issueId:todo.issueId};
        if (await save({...change,person:todo.person,text:todo.text},"待办已保存。",todo.token)) o.edit({todo:undefined});
      }}>
        <textarea className="org-field" rows={3} maxLength={1200} aria-label="待办内容" autoFocus
          readOnly={locked} placeholder="下一步要做什么？" value={todo.text} onChange={e=>
            o.edit({todo:{...todo,text:e.target.value}})}/>
        <select className="org-field" value={todo.person ?? ""} aria-label="拟请成员" disabled={locked}
          onChange={e=>o.edit({todo:{...todo,person:e.target.value || null}})}>
          <option value="">我来处理</option>
          {people.map(p=><option key={p.id} disabled={!available(p)} value={p.id}>拟请{shortName(p)}</option>)}
        </select>
        <div className="rb-actions">
          <button type="submit" disabled={disabled || stale || !todo.text.trim()}>保存待办</button>
          <button type="button" disabled={locked} onClick={()=>o.edit({todo:undefined})}>放弃编辑</button>
        </div>
      </form> : <button className="org-link" type="button" disabled={disabled} onClick={()=>begin()}>＋ 添加待办</button>)}
      <ul>{tasks.map(taskRow)}</ul>
      {!tasks.length && !todo && <p className="org-hint">没有待办。点一条消息也能记下来。</p>}
      {!!past.length && <><h3>最近处理</h3><ul>{past.map(taskRow)}</ul></>}
      <button className="org-link" type="button" onClick={()=>o.setPanel("handoff")}>查看全部变更</button>
    </>}
    {tab==="memory" && <>
      <textarea aria-label="话题约定" className="org-field" rows={5} maxLength={1200} readOnly={locked || room.archived}
        placeholder="目标、边界和已经商量好的事…" value={writing?.text ?? memory} onChange={e=>remember(e.target.value)}/>
      {stale && <p>当前版本　{memory || "未填写"}</p>}
      <div className="rb-actions">
        {writing && <><button type="button" disabled={disabled || stale || writing.text.trim()===memory}
          onClick={async()=>{if (await save({type:"memory",text:writing.text},"约定已保存，旧版可从交接记录找回。",writing.token))
            o.edit({memory:undefined});}}>保存约定</button>
          <button type="button" disabled={locked} onClick={()=>o.edit({memory:undefined})}>放弃编辑</button></>}
        {!!memory && !writing && <button type="button" disabled={disabled} onClick={()=>toChat(memory)}>带入草稿</button>}
        <button type="button" onClick={()=>o.setPanel("handoff")}>查看变更记录</button>
      </div>
    </>}
    {tab==="handoff" && <>
      {room.kind!=="direct" && <>
        <label>当前负责人　{name(lead)}
          <select className="org-field" value={next} aria-label="新负责人" disabled={disabled}
            onChange={e=>choose(e.target.value)}>
            <option value="">选择新负责人</option>
            {availablePeople.filter(p=>p.id!==lead).map(p=><option key={p.id} value={p.id}>{shortName(p)}</option>)}
          </select>
        </label>
        <p className="org-hint">{room.jobs.some(active) ? "等本轮回复结束后再交接。" :
          room.kind==="swarm" ? "新负责人从下轮开始汇总，前面的发言保留原署名。" : "接手后，默认由这位成员回答。指定的收件人仍保留。"}</p>
        <button type="button" className="org-link" disabled={disabled || !next || lead===next || room.jobs.some(active)}
          onClick={async()=>{if(await save({type:"lead",person:next},"已交接给"+name(next)+"。")) choose("");}}>交接负责人</button>
      </>}
      <div className="rb-actions">
        <button type="button" disabled={changed || locked} onClick={()=>void download()}>下载交接单</button>
        <small>仅成员、约定和未处理项</small>
      </div>
      <h3>变更记录</h3>
      {!history.length && <p className="org-hint">本话题暂时没有变更。</p>}
      <ol>{history.map(x=><li key={x.n}><small>{moment(x.at)}　{eventTitle(x)}</small>
        <p>{x.type==="lead" ? name(x.previous)+" → "+name(x.person) : x.text || "已清空"}</p>
        {x.type==="memory" && !x.current && <button className="org-link" type="button" disabled={disabled || !!writing}
          onClick={()=>{remember(x.text);o.setPanel("memory");}}>取回为草稿</button>}
        {x.type==="done" && x.done && x.current && <button type="button" className="org-link"
          disabled={disabled || !!todo} onClick={()=>void toggle(x)}>恢复待办</button>}
      </li>)}</ol>
    </>}
    {tab==="handoff" && board.before && <button className="org-link" type="button" disabled={locked}
      onClick={()=>void read(board.before!)}>查看更早变更</button>}
  </div>;
}

function eventTitle(change:Event) {
  if (change.type==="done") return change.done ? "处理待办" : "恢复待办";
  return ({lead:"交接负责人",memory:"更新约定",todo:"新增待办",edit:"修改待办"} as const)[change.type];
}
