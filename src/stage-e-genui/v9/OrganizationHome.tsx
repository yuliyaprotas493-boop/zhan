import {usePageTurn} from "./usePageTurn";
import { useState, useRef } from "react";
import { BotMark, Icon, shortName, TeamMark, SwarmMark } from "./BotMark";
import { active, available, titleOf, type Room } from "./conversationClient";
import type { Member } from "./membersClient";
import { ProjectCrews } from "./ProjectCrews";
import type { MuseV9Model } from "./shellModel";
import { searchText } from "./plainText";
import { activeReplies, replyProgress } from "./roomRecipients";
import { deliveryLabel } from "./deliveryJournal";

type Props = {m:MuseV9Model};

export function moment(stamp:number) {
  const date = new Date(stamp);
  return date.toDateString() === new Date().toDateString()
    ? date.toLocaleTimeString("zh-CN",{hour:"2-digit",minute:"2-digit",hour12:false})
    : date.toLocaleDateString("zh-CN",{month:"numeric",day:"numeric"});
}
export function showMember(m:MuseV9Model, id:string, fromBook=false) {
  m.org.setPanel(undefined);
  m.setFromBook(fromBook);
  m.setMemberFocus(id);
  m.setMode("drawer");
}

export function Contact({m, person, room, fresh=false}:Props & {person?:Member; room?:Room; fresh?:boolean}) {
  const {org:o} = m;
  const work = room?.goal ? m.tasks.find(t => t.remoteId === room.goal) : undefined;
  const title = room?.goal ? shortName(person)+" · "+(room.alias || work?.title || "工单讨论")
    : person ? shortName(person)+(room?.alias ? " · "+room.alias : "") : titleOf(room!,o.bots);
  const id = person?.id;
  const muse = id && id === o.bots[0]?.id;
  const working = room?.jobs.some(active);
  const unknown = room?.jobs.some(j => j.state === "unknown");
  const contactable = o.enabled && (!person || available(person));
  const topic = room ?? (id && !fresh ? o.directTopic(id) : undefined);
  const draft = topic && o.books[topic.id]?.draft;
  const unconfirmed = topic && o.unsettled.find(p=>p.room===topic.id);
  const stage=unconfirmed && o.delivery.entries.find(t=>t.post.requestId===unconfirmed.requestId);
  const preview = fresh ? person?.purpose : unconfirmed ? (stage ? deliveryLabel(stage) : "送达待核")+"　" + unconfirmed.text
    : working && room ? replyProgress(room.jobs,o.bots)
    : draft?.text ? "草稿　" + draft.text
    : draft?.page ? "创作文稿　"+draft.page.length+" 字"
    : draft?.titles?.length ? "草稿　"+draft.titles.join("、")
    : room ? (unknown ? "有结果待核　" : room.plan ? "待研讨　" : room.mode === "note" ? "本机笔记　" : room.mode === "lookup" ? "本机记录　"
      : !id && room.by ? room.by.split("（")[0]+"　" : "") + room.preview : person?.purpose;
  const selected = m.split && !o.panel && topic && o.current?.id === topic.id;
  const go = () => {
    if ((!o.enabled || (!contactable && !room)) && id) { showMember(m,id); return; }
    // The last turn may still be running. Keep its unread replies live.
    if (room?.firstUnread && room.firstUnread<room.revision) o.jump(room.id,room.firstUnread);
    else if (room) o.select(room);
    else if (id) o.open(id, fresh);
    o.setPanel(undefined);
    m.enterAiBook(m.space);
  };
  return <div className={"org-contact" + (selected ? " chosen" : "")}>
    {id ? <button className="org-face" type="button" onClick={() => showMember(m,id)} aria-label={title+"的档案"}>
      <BotMark person={person} chief={!!muse}/></button> :
      <button className="org-face" type="button" tabIndex={-1} aria-hidden="true" onClick={go}>
        {room?.kind==="swarm" ? <SwarmMark/> : <TeamMark people={room!.people} bots={o.bots}/>}</button>}
    <button className="org-line" type="button" onClick={go} aria-description={room?.unread ? room.unread+" 条未读回复" : undefined}
      aria-label={room?.branch ? "打开另聊 "+title : (room?.kind === "swarm" ? "查看蜂群 " : room?.kind === "group" ? "进入群聊 " :
      !contactable && !room ? "查看 " : fresh ? "新话题 " : "和") + title + (!room?.kind || room.kind === "direct" ? !fresh && (contactable || !!room) ? "对话" : "" : "")}>
      <span className="org-caption"><strong><bdi>{title}</bdi></strong>
        {room?.branch && <small>另聊</small>}
        {room && <time>{room.archived ? "已归档 " : room.pinned ? "置顶 " : ""}{moment(room.updated)}</time>}
        {!room && muse && <span className="org-caption-hint">{o.usage?.model ? (id && o.usage.routes?.[id]?.model===null ? "模型待启用" : "本机咨询") : o.usage?.available ? "聊天待启用" : "未接模型"}</span>}
        {room?.kind !== "direct" && room && <small>{room.kind==="swarm"?"蜂群":"群聊"} · {room.people.length} 人</small>}
      </span>
      <span className={"org-preview"+(working ? " active" : "")}>
        {!!room?.unread && <strong className="org-pending">{room.unread} 条未读　</strong>}
        {!!room?.todoCount && <span className="org-pending">待办 {room.todoCount}　</span>}{preview}</span>
    </button>
  </div>;
}

export function Rooms({m, rows}:Props & {rows:Room[]}) {
  return <>{rows.map(room => <Contact key={room.id} m={m} room={room}
    person={room.kind === "direct" ? m.org.bots.find(b => b.id === room.people[0]) : undefined} />)}</>;
}

function Answering({m,rows}:Props & {rows:ReturnType<typeof activeReplies<Room>>}) {
  const [filter,pick]=useState<"running"|"queued">();
  const [all,expand]=useState(false);
  const o=m.org;
  const running=rows.filter(row=>row.state==="running").length;
  const activeFilter=rows.some(row=>row.state===filter) ? filter : undefined;
  const shown=activeFilter ? rows.filter(row=>row.state===activeFilter) : rows;
  const toggle=(value:typeof filter)=>{ pick(value===activeFilter ? undefined : value);expand(false); };
  return <section className="org-answering" aria-label="成员回复进度">
    <div className="org-heading">
      <h3>当前回复</h3>
      <button type="button" aria-pressed={activeFilter==="running"} disabled={!running}
        onClick={()=>toggle("running")}>回复中 {running}</button>
      <button type="button" aria-pressed={activeFilter==="queued"} disabled={running===rows.length}
        onClick={()=>toggle("queued")}>排队 {rows.length-running}</button>
    </div>
    {shown.slice(0,all ? undefined : 4).map(({room,actor,state})=>{
      const p=o.bots.find(b=>b.id===actor);
      const place=room.kind==="swarm" ? "蜂群" : room.kind==="group" ? "群聊" :
        room.goal ? "工单" : room.branch ? "另聊" : "单聊";
      const label=room.kind==="direct" ? room.alias || room.topic || titleOf(room,o.bots) : titleOf(room,o.bots);
      return <button className="org-forward" type="button" key={room.id+"/"+actor}
        onClick={()=>{o.select(room);m.enterAiBook(m.space);}}>
        <BotMark person={p} chief={actor===o.bots[0]?.id} size={35}/>
        <span><bdi>{shortName(p)}</bdi>
          <small>{room.kind==="swarm" && <SwarmMark size={14}/>}{place} · <bdi>{label}</bdi></small>
        </span>
        <small className={state==="running" ? "in-progress" : undefined}>{state==="running" ? "正在回复" : "排队中"}</small>
        <Icon name="chevron" size={14}/>
      </button>;
    })}
    {shown.length>4 && <button type="button" className="org-link" aria-expanded={all}
      onClick={()=>expand(!all)}>{all ? "收起" : "再看 "+(shown.length-4)+" 条"}</button>}
  </section>;
}

// Personal-space task view shares the same live room facts as the BOT list.
export function PersonalReplyQueue({m}:Props) {
  if (!m.personalSpace || !m.org.enabled) return null;
  const rows=activeReplies(m.org.rooms);
  if (!rows.length) return null;
  return <Answering m={m} rows={rows}/>;
}

export function OrganizationHome({m}:Props) {
  const o = m.org;
  const [searching, setSearching] = useState(false);
  const {core,setCore}=o;
  const q = searchText(o.query).toLowerCase();
  const matches = (s:string) => searchText(s).toLowerCase().includes(q);
  const live=o.lane!=="BOT" ? [] : activeReplies(o.rooms).filter(({actor,state,room})=>
    !q || matches([o.bots.find(b=>b.id===actor)?.name,room.title,room.alias,
      state==="running" ? "正在回复 回复中" : "排队中 等待",room.kind==="swarm" ? "蜂群" : ""].join(" ")));
  const muse = o.bots[0];
  const recent = o.lane === "最近", crews = o.lane === "蜂群";
  const rooms = o.rooms.filter(r => (q || !r.archived) && (!crews || r.kind === "swarm") &&
    matches([r.alias,r.title,r.preview,r.topic,...r.people.map(id => o.bots.find(b => b.id === id)?.name)].join(" ")))
    .sort((a,b)=>Number(b.pinned)-Number(a.pinned));
  const pinned = rooms.find(r => !r.goal && !r.branch && r.kind === "direct" && r.people[0] === muse?.id);
  const others = rooms.filter(r => r !== pinned);
  const contacts = o.bots.filter(p => matches(p.name+" "+p.purpose));
  const botRows = contacts.filter(p => o.directory?.bots.includes(p));
  const positions = o.directory?.seats.filter(s => matches(s.name+" "+s.purpose+" "+s.founderName+" "+(s.incumbent ?? ""))) ?? [];
  const suggest = (q ? contacts : botRows).filter(p => p.id !== muse?.id && !others.some(r => !r.goal && !r.branch && r.kind === "direct" && r.people[0] === p.id));
  const tab = (next:typeof o.lane) => {
    if(next===o.lane)return;
    positionsByLane.current[o.lane]=m.scrollRef.current?.scrollTop ?? 0;
    o.setLane(next);
    setCore(false);
    o.setQuery("");
    setSearching(false);
    requestAnimationFrame(()=>m.scrollRef.current?.scrollTo(0,positionsByLane.current[next]));

  };
  const positionsByLane=useRef({最近:0,BOT:0,蜂群:0});
  const lanes=["最近","BOT","蜂群"] as const;
  const turn=usePageTurn(step=>{
    const next=lanes[lanes.indexOf(o.lane)+step];
    if(next && !searching && !q)tab(next);
  });
  const member = (person:Member) => <Contact key={person.id} m={m} person={person}
    room={o.rooms.find(r => !r.archived && !r.goal && !r.branch && r.kind === "direct" && r.people[0] === person.id)}/>;
  return <section className="org-home" aria-label="我的组织" {...turn}>
    <div className="org-lanes">
      {(["最近","BOT","蜂群"] as const).map(key =>
        <button key={key} type="button" aria-pressed={o.lane === key} onClick={() => tab(key)}>{key}</button>)}
      <i />
      <button type="button" aria-label="找人或话题" aria-expanded={searching}
        onClick={() => { if (searching) o.setQuery(""); setSearching(!searching); }}><Icon name="search"/></button>
      {o.enabled && <button type="button" aria-label="发起对话" onClick={() => o.setPanel("new")}><Icon name="write"/></button>}
    </div>
    {(searching || o.query) && <div className="org-find"><input autoFocus type="search" placeholder={crews ? "查找蜂群或工程" : "姓名、专长或话题"}
      value={o.query} aria-label="查找组织与对话" onChange={e => o.setQuery(e.currentTarget.value)}/>
      <button type="button" onClick={() => {o.setQuery(""); setSearching(false);}}>取消</button></div>}
    {o.recovery!=="ready" ? <p className="org-hint" role="status">{o.recovery==="reading" ?
      "正在恢复草稿和待核对的消息…" : <>暂时不能恢复对话草稿，原稿已保留。
      <button type="button" className="org-link" onClick={o.retryRecovery}>重试恢复草稿</button></>}</p>
      : o.directory === undefined ? <p className="org-hint" role="status">正在读取成员…</p>
      : !o.directory ? <button type="button" className="org-link" onClick={o.refreshNow}>重新读取成员名册</button> : <>
      {recent && <>
        {muse && (pinned || (q && contacts.includes(muse))) && <Contact m={m} person={muse} room={pinned}/>}
        {o.draftWarning && <p role="alert" className="org-hint">{o.draftWarning}
          {o.encrypted && <button type="button" className="org-link" onClick={o.checkDraft}>知道了</button>}</p>}
        {!q && o.enabled && o.hasDraft && <button type="button" className="org-forward"
          onClick={() => m.enterAiBook(m.space,o.resumeDraft())}>
          <span>{o.resumeItem?.pending ? "核对未确认的消息" : o.resumeItem ? "继续编辑草稿" : "继续筹备"}</span>
          {o.resumeItem && <small className="org-resume"><bdi>{o.resumeItem.label}</bdi></small>}<Icon name="chevron" size={15}/></button>}
        {(m.pendingCount > 0 || o.attention?.partial) && !q && <button type="button" className="org-forward" onClick={() => {
          m.setSpace("decisions"); m.setMode("idle");
        }}><span>{m.pendingCount ? "待你决定 · "+m.pendingCount+(o.attention?.partial ? "（部分未核对）" : "") : "待你决定 · 有记录未能核对"}</span><Icon name="chevron" size={15}/></button>}
        {others.length > 0 && <Rooms m={m} rows={others}/>}
        {q && suggest.length > 0 && <><div className="org-heading"><h3>{q ? "匹配的成员" : "BOT 成员"}</h3>
          <button type="button" onClick={() => {setCore(false);tab("BOT");}}>全部 {o.directory.bots.length} 位<Icon name="chevron" size={14}/></button></div>
          {suggest.slice(0,q ? undefined : 6).map(member)}</>}
        {q && !rooms.length && !contacts.length && <p className="org-hint">没有找到匹配的人或话题。</p>}
        {!q && !rooms.length && !o.hasDraft && o.enabled && <button type="button" className="org-forward org-start"
          onClick={()=>o.setPanel("new")}>发起对话<Icon name="chevron" size={15}/></button>}
      </>}
      {o.lane === "BOT" && <>
        {!!live.length && <Answering m={m} rows={live}/>}
        <div className="org-heading"><h3>{q ? "搜索结果" : core ? "常驻职能 · "+positions.length+" 席" : "BOT · "+botRows.length+(botRows.length && botRows.every(p => p.status==="candidate") ? " 位候选" : "")}</h3>
          <button type="button" onClick={() => showMember(m,"")}>常设职责与任期<Icon name="chevron" size={14}/></button></div>
        {!q && !core && o.enabled && m.personalSpace && <p className="org-roster-state">本机预置成员 · {o.usage===undefined ? "正在核对模型" :
          o.usage?.dual ? "按成员选择本机模型" : o.usage?.model ? "共用本机模型" : o.usage?.alternate ? "可单次交办，聊天待启用" : o.usage?.available ? "模型已连接，聊天待启用" : "尚未连接模型"}，未连接外部成员</p>}
        {!q && !core && o.enabled && !!o.directory.groups?.length &&
          <button type="button" className="org-forward" onClick={()=>o.setPanel("departments")}>
            <span>职能群</span><small>按专长找一组人</small><Icon name="chevron" size={14}/></button>}
        {!q && <button type="button" className="org-forward" onClick={()=>setCore(!core)}>
          <span>{core ? "查看专业 BOT" : "查看常驻职能"}</span><small>{core ? botRows.length+" 位" : positions.length+" 席"}</small><Icon name="chevron" size={14}/></button>}
        {(q || !core) && botRows.map(member)}
        {(q || core) && positions.map(seat => {
          const actor = o.bots.find(p=>p.id === (seat.holder || seat.founder));
          const canTalk = o.enabled && actor && available(actor) && (!seat.incumbent || seat.holder);
          return <div className="org-contact" key={seat.id}>
            <button type="button" className="org-face" aria-label={seat.name+"的档案"} onClick={()=>showMember(m,actor?.id || seat.founder)}>
              <BotMark person={actor}/></button>
            <button type="button" className="org-line" aria-label={canTalk ? "咨询"+actor.name : "查看"+seat.name}
              onClick={()=>{
                if (!canTalk) return showMember(m,seat.founder);
                o.open(actor.id); m.enterAiBook(m.space);
              }}>
              <span className="org-caption"><strong>{seat.name}</strong>
                <small>{seat.incumbent ? "现任 · "+seat.incumbent : seat.reserved ? "已暂停" : "待任命"}</small></span>
              <span className="org-preview">{!seat.incumbent && actor?.name !== seat.name ? "创始成员 "+actor?.name+" · " : ""}{seat.purpose}</span>
            </button>
          </div>;
        })}
        {!live.length && !contacts.length && !positions.length && <button type="button" className="org-link" onClick={() => showMember(m,"")}>在完整成员名册中查找</button>}
      </>}
      {crews && <>
        {o.enabled && <button type="button" className="org-forward org-start" onClick={() => o.setPanel("swarm")}>
          <SwarmMark size={24}/><span>发起蜂群研讨</span><Icon name="chevron" size={15}/></button>}
        {!!rooms.length && <><div className="org-heading"><h3>研讨蜂群</h3></div><Rooms m={m} rows={rooms}/></>}

        <ProjectCrews m={m} query={o.query}/>
      </>}
    </>}
    {o.error && m.mode === "idle" && !m.split && <p className="org-hint" role="status">{o.error}</p>}
  </section>;
}
