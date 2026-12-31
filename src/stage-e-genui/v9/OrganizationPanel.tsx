import { useEffect, useRef, useState } from "react";
import { BotMark, Icon, shortName, SwarmMark, TeamMark } from "./BotMark";
import { active as working, asTopic, available, labels, newTopic, titleOf, type Room } from "./conversationClient";
import { Contact, Rooms, showMember } from "./OrganizationHome";
import { searchText } from "./plainText";
import { safeCopyText } from "./storage";
import type { MuseV9Model } from "./shellModel";
import type { Department, Member } from "./membersClient";
import { hasWriting, onlyDocument, pendingSwarm } from "./useOrganization";
import { RoomContext } from "./RoomContext.tsx";
import { isPending, deliveryLabel, deliveryNote, paused } from "./deliveryJournal";
import { deliveries, filterMessages, queueView, replies, replyLanes, type DeliveryRow, type MailFilter, type ReplyFilter } from "./deliveryQueue";
import "./styles/delivery-queue.css";
import { RoomBoard, BoardTabs } from "./RoomBoard";
import { suggested, teamOrder } from "./roomRecipients";
import { RoomTodos } from "./RoomTodos";

type Props = {m:MuseV9Model};
const headings = {new:"新对话", group:"发起群聊", departments:"职能群", swarm:"发起蜂群研讨", history:"对话历史",
  outgoing:"发件箱",water:"上下文水位",
  usage:"本机模型与用量", members:"对话成员",regroup:"调整成员，另开群聊",
  todos:"本话题待办",memory:"话题约定",handoff:"交接与记录",overview:"对话待办"};

export function UsageView({m}: Props) {
  const u = m.org.usage;
  const [amount, setAmount] = useState("");
  const [workers, changeWorkers] = useState<number>();
  const [extra, allowSecond] = useState<string>();
  const [done,saved] = useState("");
  const offered = u ? Math.max(0,u.ceiling-u.used-u.reserved) : 0;
  const turns = Number(amount || Math.min(10,offered));
  const valid = Number.isInteger(turns) && turns > 0 && turns <= offered;
  const change = async () => {
    if (!u || m.org.busy || (!u.model && !valid)) return;
    const ok = await m.org.connect({...u,dual:!!u.alternate && extra===u.revision,threads:u.model ? u.threads : workers ?? u.threads},
      u.model ? 0 : u.used+u.reserved+turns);
    if (ok) allowSecond(undefined);
    if (ok) saved(u.model ? "已停用。新消息不会调用模型。" : "已连接。只有你点发送才会开始回复。");
  };
  return !u ? <p className="org-hint">正在核对当前空间的权限和用量…</p> :
    <section className="org-usage">
      <h3>{u.model || (u.available ? u.available + " · 未启用" : "当前没有连接模型")}</h3>
      <p>{u.model ? (u.dual ? "本机同时授权了 "+u.alternate+"。在 BOT 档案中选择模型，所有人依次回复，共用上限。" : "在这台电脑上运行。多人依次使用同一个模型。") +
        "回复供讨论，不会执行工程或签署验收。"
        : u.available ? (m.personalSpace ? "模型已在本机核验。" : "仅此工程的对话。用量独立核算，不会带入个人私聊。") +
          "设定本次可用的回复次数，只有发送时才会使用。默认共用一个本机模型。"
        : m.personalSpace ? "可以查职责、看工作记录和存笔记。要让 BOT 回答，请先在运行绽的电脑上按安装包里的「准备本机模型」说明安装。安装后重新打开绽，在这里启用。"
          : "工程对话和个人空间各自保密。在工程中可记笔记、查看任务。回到个人空间使用已连接的本机模型。"}</p>
      {u.available && !u.model && (offered ? <>
        {u.alternate && <label className="org-extra-engine">
          <input type="checkbox" aria-label="同时启用第二个本机模型" checked={extra===u.revision}
            onChange={e=>allowSecond(e.target.checked ? u.revision : undefined)}/>
          同时启用 {u.alternate}，共用次数上限。仅分配给在档案中选用它的成员。
        </label>}
        <label>此次可用次数
          <input className="org-field" type="number" min="1" max={offered} step="1"
            value={amount} placeholder={String(Math.min(10,offered))} onChange={e => setAmount(e.target.value)}/>
        </label>
        <p>{valid ? "已占用 "+(u.used+u.reserved)+" 次，启用后累计上限 "+(u.used+u.reserved+turns)+" 次。" : "请填入 1 至 "+offered+" 的整数。"}</p>
        <details><summary>处理器 · {workers ?? u.threads} 线程</summary>
          <select className="org-field" aria-label="本机推理线程" value={workers ?? u.threads}
            onChange={e=>changeWorkers(Number(e.target.value))}>
            {[1,2,4].map(n => <option key={n} value={n}>{n} 线程</option>)}
          </select>
          <p>仅影响本机对话。多位成员仍依次回复。</p>
        </details>
      </> : <p>已达到启动时设定的累计上限。重新启动时可调整。</p>)}
      {u.available && (u.model || offered > 0) && <button type="button" className="btn-primary"
        onClick={() => void change()} disabled={m.org.busy || (!u.model && !valid)}>
        {m.org.busy ? "正在核对…" : u.model ? u.reserved || u.running ? "停止当前回复并停用" : "停用本机模型" : "启用本机模型"}</button>}
      {(m.org.error || done) && <p role="status">{m.org.error || done}</p>}
      {!u.available && m.personalSpace && <a className="org-link" download="绽-准备本机模型.txt" href={"data:text/plain;charset=utf-8," + encodeURIComponent(
        "在解压出的 zhan-project 目录下操作，需要 Linux x86_64。应用不会自行联网。\n已有引擎目录时，直接指定原目录后回到「本机模型与用量」启用：\npython3 -IB start.py start --chat-engine /绝对路径/已核验引擎 --browser\n\n" +
        "如需准备模型，可选择把固定版本的引擎和 Qwen3-4B 放在默认个人空间旁边。先正常启动过一次绽，再停止它。以下命令会联网下载约 2.5 GB，请自行决定是否执行。\n" +
        'python3 -IB engine-setup/prepare.py --download --output "${XDG_DATA_HOME:-$HOME/.local/share}/zhan/chat-engine"\npython3 -IB start.py start --browser\n\n' +
        "已有两套不同的已核验引擎时，可在个人空间启动命令中加 --chat-alternate /另一引擎目录，再在本机模型与用量中选择是否同时启用。\n已有安装归档与权重时，用 --archive 引擎归档 --model 权重文件 替换 --download。选用全新的引擎目录，勿覆盖现有数据。设定上限前不会自动推理。"
      )}>下载准备说明</a>}
      {u.model && <p>本机推理使用 {u.threads} 线程</p>}
      <dl>{([["还可回复",u.remaining+" 次"],["累计上限",u.limit+" 次"],["已回件",u.answered+" 次"],
        ["正在运行",u.running+" 次"],["等待回复",u.reserved+" 次"],["结果待核",u.unknown+" 次"],
        ["已核实输入",u.prompt+" 个词元"],["已核实输出",u.completion+" 个词元"]] as const).map(([label,n]) =>
          <div key={label}><dt>{label}</dt><dd>{n}</dd></div>)}</dl>
      <p>每位成员每次回复占用一次。中途停止后，未开始的部分释放，结果不明的部分继续占用。重启不会清零。</p>
    </section>;
}

function Assemble({m,swarm,openUsage}: Props & {swarm:boolean;openUsage:()=>void}) {
  const o = m.org;
  const [empty, reset] = useState(() => ({id:crypto.randomUUID(),title:"",
    source:o.current && o.panel==="regroup" ? asTopic(o.current) : undefined,
    choice:o.current ? teamOrder(o.saved ?? o.current).slice(0,o.panel === "regroup" ? 6 : 1) : []}));
  const plan = o.invitation ?? empty;
  const headline = swarm ? o.assembly.title ?? "" : plan.title;
  const title = (value:string) => swarm ? o.assemble(a => ({...a,title:value})) : o.invite({...plan,title:value});
  const goal = o.assembly.goal ?? "";
  const choice = swarm ? o.assembly.choice ?? null : plan.choice;
  const choose = (ids:string[]|null) => {
    if (o.busy) return;
    if (swarm) o.assemble(a=>({...a,choice:ids ?? undefined}));
    else o.invite({...plan,choice:ids ?? []});
  };
  const [query, search] = useState("");
  const people = o.bots.filter(available);
  const selected = choice ?? suggested(people,goal);
  const members = selected.map(id => people.find(p => p.id === id)).filter(Boolean) as Member[];
  const missing = selected.filter(id=>!members.some(p=>p.id===id));
  const held = o.unsettled.find(pendingSwarm);
  const ready = !o.busy && !(swarm && held) && selected.length >= 2 && selected.length === members.length
    && (!swarm || !!goal.trim());
  const unconnected = swarm && o.usage?.model ? members.filter(p=>o.usage?.routes?.[p.id]?.model===null) : [];
  const active = ready && !unconnected.length && (!swarm || (o.usage?.model && o.usage.remaining >= selected.length));
  const begin = async (planOnly?:true) => {
    if (planOnly ? !ready || !swarm : !active) return;
    const name = headline.trim() || (swarm ? Array.from(goal.trim()).slice(0,30).join("").replace(/\s+/g," ").trim()
      : members.map(shortName).join("、").slice(0,48));
    const item = swarm ? newTopic(selected,"swarm",name) : {...newTopic(selected,"group",name),id:plan.id};
    if (!(swarm ? await o.submit(item,planOnly ? "note" : "brief",goal,undefined,undefined,planOnly) : await o.reserveRoom(item))) return;
    if (swarm) o.assemble(old => old === o.assembly ? {} : old);
    else o.invite();
    o.select(item);
    o.setPanel(undefined);
    if (swarm && m.space === "global") { o.setLane("蜂群"); o.setQuery(""); }
    m.enterAiBook(m.space);
  };
  return <>
    <div className="org-panel-scroll">
      {swarm && <textarea className="org-field" autoFocus placeholder="想让大家一起解决什么？" aria-label="蜂群目标"
        maxLength={1200} rows={3} value={goal} readOnly={o.busy} onChange={e => {
          const value = e.target.value;
          o.assemble(a => ({...a,goal:value}));
        }}/>}
      <input className="org-field" type="text" maxLength={56} placeholder={swarm ? "蜂群名称（可选）" : "群聊名称（可选）"}
        aria-label={swarm ? "蜂群名称" : "群聊名称"} value={headline} readOnly={o.busy} onChange={e => title(e.currentTarget.value)}/>
      <div className="org-heading"><h3>{choice ? "已选" : "按目标推荐"} · {selected.length} / 6</h3>
        {swarm && choice && <button type="button" onClick={() => choose(null)}>重新推荐</button>}</div>
      <div className="org-picks">{members.map(p =>
        <button key={p.id} type="button" aria-label={"由"+shortName(p)+"负责"} aria-pressed={p.id===selected[0]}
          onClick={() => choose([p.id,...selected.filter(id => id !== p.id)])}>
          <BotMark person={p} chief={p === o.bots[0]} size={24}/>{shortName(p)}{p.id===selected[0] && <small>负责</small>}</button>)}
        {missing.map(id=><button key={id} type="button" disabled={o.busy}
          onClick={()=>choose(selected.filter(mid=>mid!==id))}>{shortName(o.bots.find(p=>p.id===id))}暂不可用 · 移除</button>)}
      </div>
      {swarm && !choice && o.saved && o.saved.kind!=="direct" && !o.saved.archived &&
        <button className="org-link" type="button" disabled={o.busy || !!held}
          onClick={()=>choose(teamOrder(o.saved!))}>沿用「{titleOf(o.saved,o.bots)}」的成员和负责人</button>}
      {swarm && choice && <p className="org-hint">新研讨只用上面的目标，不带入其他话题的记录。</p>}
      <details className="v9-fold"><summary>成员与分工</summary><p className="org-hint">{swarm ? "按成员各自的本机模型设置分工，负责人最后汇总。点姓名更换负责人。研讨不产生任命或独审签字。"
        : "进入后保留群名和成员。旧消息不会带入，建群不调用模型。"}</p></details>
      <input className="org-field" type="search" placeholder="按姓名或专长找人" aria-label="筛选参与者"
        value={query} onChange={e => search(e.target.value)}/>
      {people.filter(p => searchText(p.name+p.purpose).includes(searchText(query))).map(p => {
        const included = selected.includes(p.id);
        return <button className="org-choice" type="button" key={p.id} aria-pressed={included}
          disabled={!included && selected.length >= 6} onClick={() => choose(included ?
            selected.filter(id => id !== p.id) : [...selected,p.id])}>
          <BotMark person={p} chief={p === o.bots[0]} size={37}/>
          <span><strong>{p.name}</strong><small>{p.purpose}</small></span>
          <i>{included && <Icon name="check" size={14}/>}</i>
        </button>;
      })}
    </div>
    <footer className="org-panel-action">
      {swarm && held && !o.busy && <button className="org-link" type="button" onClick={() => void o.reconcile(held)}>核对原研讨</button>}
      {!swarm && o.invitation && !o.busy && <button className="org-link" type="button" onClick={()=>{
        o.invite();reset({...empty,id:crypto.randomUUID()});search("");
      }}>清空筹备</button>}
      {swarm && !held && !o.busy && (goal || headline || choice) && <button className="org-link" type="button"
        onClick={() => o.assemble({})}>清空</button>}
      {o.error && <p role="alert" className="org-hint">{o.error}</p>}
      {!!unconnected.length && <small role="status">{unconnected.map(p=>shortName(p)).join("、")}指定的模型未启用。可先存目标，或调整成员工作偏好。</small>}
      {swarm && (o.usage?.model ? <small>本轮 {selected.length} 次 · 剩余 {o.usage.remaining} 次</small>
        : <button className="org-link" type="button" onClick={openUsage}>如何连接本机模型</button>)}
      {swarm && <button className="org-link" type="button" disabled={!ready} onClick={()=>void begin(true)}>保存计划</button>}
      <button type="button" className="btn-primary" disabled={!active} onClick={() => void begin()}>
        {o.busy ? "正在登记…" : swarm ? "开始研讨" : "进入群聊"}</button>
    </footer>
  </>;
}

function TopicChoices({m,room}:Props & {room:Room}) {
  const o=m.org;
  const [name,edit]=useState<string>();
  const [hint,tell]=useState("");
  const [base,snapshot]=useState(room);
  const busy=o.busy || !!o.pending;
  const running=room.jobs.some(working);
  const update=async (change:Parameters<typeof labels>[1],text:string) => {
    tell("");
    if (await o.reserveRoom(labels(name===undefined ? room : base,change))) {
      edit(undefined); tell(text);
    }
  };
  return <section aria-label="话题设置">
    {name===undefined ? <div className="room-extras">
      <button type="button" disabled={busy} onClick={()=>{snapshot(room);edit(room.alias);tell("");}}>修改话题名</button>
      {!room.archived && <button type="button" disabled={busy} onClick={()=>
        void update({pinned:!room.pinned},room.pinned ? "已取消置顶。" : "已在最近置顶。")}>
        {room.pinned ? "取消置顶" : "置顶话题"}</button>}
      <button type="button" disabled={busy || running} onClick={()=>
        void update({archived:!room.archived,pinned:false},room.archived ? "已恢复。" : "已移到历史中的归档。所有消息都保留。")}>
        {room.archived ? "恢复话题" : "归档话题"}</button>
    </div> : <form onSubmit={e=>{e.preventDefault(); if (!busy && name.trim() !== room.alias)
      void update({alias:name.trim()},"名称已更新。");}}>
      <label className="org-hint">话题名只供自己识别，清空可恢复原名
        <input className="org-field" autoFocus maxLength={56} value={name} aria-label="话题名" disabled={busy}
          placeholder={room.title || "给这段对话取个名字"} onChange={e=>edit(e.target.value)}/>
      </label>
      <div className="room-extras">
        <button type="submit" disabled={busy || name.trim()===room.alias}>保存名称</button>
        <button type="button" disabled={busy} onClick={()=>edit(undefined)}>取消</button>
      </div>
    </form>}
    {(hint || o.error) && <p role="status" className="org-hint">{o.error || hint}</p>}
  </section>;
}

export function DeliveryLog({m,initial=false}:Props & {initial?:boolean}) {
  const o=m.org;
  const [expanded,expand]=useState(initial || o.panel==="outgoing");
  const [tab,select]=useState<"mail"|"replies">();
  const [mail,filter]=useState<MailFilter>("all");
  const [reply,only]=useState<ReplyFilter>("all");
  const [member,pick]=useState("");
  const [limit,more]=useState(10);
  const copies=o.delivery.returns.filter(r=>r.kept).slice().reverse();
  const [deleting,ask]=useState("");
  const [note,tell]=useState("");
  const waiting=o.delivery.entries.filter(isPending).length;
  const queue=queueView(expanded ? o.delivery.entries : [],expanded ? o.rooms : []);
  const {counts,work}=queue;
  const ready=!!(o.delivery.lastScan || counts.all || copies.length);
  const source=tab ?? (counts.all || copies.length || !work.all ? "mail" : "replies");
  const rows=filterMessages(queue.messages,mail);
  const {lanes,total}=replyLanes(queue.jobs,reply,member,limit);
  const left=(source==="mail"?rows.length:total)-limit;
  const uncertain=queue.messages.filter(r=>r.ticket.phase==="failed").length;
  const time=(at:number)=>new Date(at).toLocaleTimeString("zh-CN",{hour12:false});
  const name=(id:string)=>o.bots.find(b=>b.id===id)?.name || "成员 "+(queue.actors.indexOf(id)+1);
  function letters(value:MailFilter) {
    select("mail");filter(value);more(10);
  }
  function tasks(value:ReplyFilter,actor=member) {
    select("replies");only(value);pick(actor);more(10);
  }
  function jump(room:Room) {
    if (o.jump(room.id,room.revision)) m.enterAiBook(m.space);
  }
  function visit(row:DeliveryRow) {
    const {ticket:t,room,latest}=row;
    if (isPending(t)) o.selectPending(t.post);
    else if (latest) {jump(latest);return;}
    else if (room) {o.select(room);o.setPanel(undefined);}
    else {o.refreshNow();m.showToast("暂未找到原话题，正在核对。");return;}
    m.enterAiBook(m.space);
  }
  if (!m.personalSpace || !o.enabled) return null;
  return <details open={expanded} className="room-context org-delivery" onToggle={e=>{if(e.target===e.currentTarget) expand(e.currentTarget.open);}}>
    <summary>发件箱{waiting ? " · "+waiting+" 条待处理" : ""}{copies.length ? " · 取回 "+copies.length+" 条" : ""}</summary>
    {expanded && <>
    <div className="dq-switch" role="group" aria-label="消息与回复进度">
      <button type="button" aria-pressed={source==="mail"} onClick={()=>letters("all")}>浏览器消息</button>
      {(["sending","delivered"] as const).map(k=><button key={k} type="button" aria-pressed={source==="mail" && mail===k}
        onClick={()=>letters(source==="mail" && mail===k?"all":k)}>{deliveries[k]} {ready ? counts[k]+" 条" : "待核"}</button>)}
      <button type="button" aria-pressed={source==="replies"} onClick={()=>tasks("all","")}>本机回复</button>
      {(["running","queued"] as const).map(k=><button key={k} type="button"
        aria-pressed={source==="replies" && reply===k && !member}
        onClick={()=>tasks(source==="replies" && reply===k && !member ? "all" : k,"")}>{replies[k]} {queue[k]} 人</button>)}
    </div>
    {o.delivery.problem && <p role="status">{o.delivery.problem}</p>}
    {source==="mail" ? <section aria-label="浏览器投递记录">
    <details className="v9-fold"><summary>投递记录与巡检</summary><p className="org-hint">本次浏览器会话每个话题保留最近一笔。已送达表示本机已登记，回复和已读另计。</p>
    <p className="org-hint">{o.delivery.lastScan ? "最近本地巡检 "+time(o.delivery.lastScan) : "本地巡检尚未完成"}
      {ready && <> · {uncertain} 条送达待核对</>}{!!o.delivery.lastReceiptCheck && <> · 最近查回执 {time(o.delivery.lastReceiptCheck)}</>}</p></details>
    {ready && <div className="dq-options">
      <select aria-label="筛选消息投递" value={mail} onChange={e=>letters(e.target.value as MailFilter)}>
        {(Object.keys(deliveries) as MailFilter[]).map(k=><option key={k} value={k}>{deliveries[k]} {counts[k]}</option>)}
      </select>
      <span>等待 {counts.queued} · 暂停 {counts.paused} · 异常 {counts.error}</span>
    </div>}
    {ready && !rows.length && !o.delivery.problem && <p className="org-hint">
      {mail==="all" ? "暂时没有投递记录。" : "没有符合筛选条件的消息。"}</p>}
    {rows.slice(0,limit).map(row=>{
      const {ticket:t,order,latest}=row;
      return <div key={t.post.requestId} className="rc-record">
      <button type="button" className="org-forward" onClick={()=>visit(row)}>
        <span><bdi>{o.itemLabel(t.post)}</bdi></span>
        <small>{deliveryLabel(t)}{order && (order===1 ? " · 第 1 条（队首）" : " · 第 "+order+" 条")} · {new Date(t.changed).toLocaleTimeString("zh-CN",{hour:"2-digit",minute:"2-digit"})}</small>
        <Icon name="chevron"/>
      </button>
      {latest && !!latest.jobs?.length && <button className="dq-link" type="button" onClick={()=>jump(latest)}>
        查看第 {latest.revision} 轮的 {latest.jobs.length} 项回复任务</button>}
      {!latest && t.phase==="delivered" && <p>这张回执没有对应的最新一轮，请到原话题核对。</p>}
      {isPending(t) && <>
        {t.post.mode==="roundtrip"&&<p>{shortName(o.bots.find(p=>p.id===t.post.to))}接手，再回传给{shortName(o.bots.find(p=>p.id===t.post.quote?.actor))}，共需 2 次。</p>}
        <p>{deliveryNote(t)}{t.phase==="queued" && t.attempt>0 && " 已检查连接 "+t.attempt+" 次。"}</p>
        {o.delivery.notices[t.stamp] && <p role="status">{o.delivery.notices[t.stamp]}</p>}
        <div className="rc-actions">
          {t.phase==="queued" && <button type="button" disabled={o.busy || !!o.delivery.checking}
            onClick={()=>void o.delivery.adjust(t,paused(t)?"resume":"pause",m.showToast)}>{paused(t)?"恢复投递":"暂停投递"}</button>}
          {order!==undefined && order>1 && <button type="button" disabled={o.busy || !!o.delivery.checking}
            onClick={()=>void o.delivery.adjust(t,"first",m.showToast)}>移到队首</button>}
          {t.phase==="failed" && <button type="button" disabled={o.busy || !!counts.sending || !!o.delivery.checking}
            onClick={()=>void o.delivery.inspect(t)}>{o.delivery.checking===t.stamp ? "查询中…" : "只查回执"}</button>}
          {t.phase==="dead" && <button type="button" disabled={o.busy || !!o.delivery.checking} onClick={()=>void o.delivery.retry(t)}>重新排队</button>}
          <button type="button" onClick={()=>visit(row)}>查看原消息</button>
        </div>
      </>}
    </div>;})}
    {!!copies.length && <><strong>已取回的原文</strong>
      <p className="org-hint">这些副本不会再次投递。复制只带正文，收件人、引用及本次资料需重新核对。</p>
      {copies.map(r=>{
        const post=r.kept!,to=Array.isArray(post.to)?post.to:post.to?[post.to]:[];
        const name=(actor:string)=>o.bots.find(b=>b.id===actor)?.name || "原成员";
        return <details key={r.requestId} className="rc-record returned-copy">
          <summary>{o.itemLabel(post)} · {new Date(r.at).toLocaleTimeString("zh-CN",{hour12:false})}</summary>
          <p>{to.length?"原点名 "+to.map(name).join("、"):post.mode==="note"?"仅本机记录":"原话题"}
            {post.quote && " · 原有引用"}{post.document && " · "+post.document.document}{post.lesson && " · 已选做法"}</p>
          {post.mode==="roundtrip"&&<p>这份原稿还指定回传给{shortName(o.bots.find(p=>p.id===post.quote?.actor))}。原授权为 2 次，不会自动重发。</p>}
          <p style={{whiteSpace:"pre-wrap",userSelect:"text"}}><bdi>{post.text}</bdi></p>
          <div className="rc-actions">
            <button type="button" onClick={async()=>tell(await safeCopyText(post.text)?"已复制原文。":"请直接选中原文复制。")}>复制原文</button>
            {deleting===r.requestId ? <>
              <button type="button" onClick={()=>{ask("");tell("");void o.delivery.remove(r);}}>确认移除副本</button>
              <button type="button" onClick={()=>ask("")}>保留</button>
            </> : <button type="button" onClick={()=>ask(r.requestId)}>移除副本</button>}
          </div>
        </details>;
      })}
      {note && <p role="status">{note}</p>}</>}
    {!!(counts.queued || counts.paused) && <p className="org-hint">刷新会尝试投递已到时间的排队消息。</p>}
    <div className="rc-actions"><button type="button" disabled={!!o.delivery.checking} onClick={o.delivery.check}>刷新投递记录</button></div>
    </section> : <section aria-label="本机成员回复">
      <p>每个话题只列本机服务已受理的最新一轮。上方人数按状态分别去重，下方按回复任务计数。</p>
      {queue.incomplete && <p role="status">部分回复无法核对，只列已核对的分工。</p>}
      <div className="dq-options">
        <select aria-label="筛选成员回复" value={reply} onChange={e=>tasks(e.target.value as ReplyFilter)}>
          {(Object.keys(replies) as ReplyFilter[]).map(k=><option key={k} value={k}>{replies[k]} {work[k]}</option>)}
        </select>
        <select aria-label="选择回复成员" value={member} onChange={e=>tasks(reply,e.target.value)}>
          <option value="">全部成员</option>
          {member && !queue.actors.includes(member) && <option disabled value={member}>原成员暂无记录</option>}
          {queue.actors.map(id=><option key={id} value={id}>{name(id)}</option>)}
        </select>
      </div>
      {!total && <p>{!work.all && !queue.incomplete ? "最近一轮没有成员回复任务。" : "没有符合筛选条件的回复任务。"}</p>}
      {lanes.map(([id,jobs])=><div key={id} className="dq-lane">
        <h3><bdi>{name(id)}</bdi></h3>
        {jobs.map(({room,state,confirmed})=><button key={room.id} className="org-forward" type="button" onClick={()=>jump(room)}>
          <span><bdi>{titleOf(room,o.bots)}</bdi>{room.archived && "（已归档）"}
            <small>第 {room.revision} 轮 · {time(room.updated)}{confirmed && " · 浏览器回执一致"}</small></span>
          <b>{replies[state]}</b><Icon name="chevron"/>
        </button>)}
      </div>)}
      <button type="button" onClick={o.refreshNow}>刷新本机回复</button>
    </section>}
    {left>0 && <button className="dq-more" type="button" onClick={()=>more(n=>n+10)}>再看 {Math.min(10,left)} 条（剩余 {left} 条）</button>}
    </>}
  </details>;
}

function History({m}:Props) {
  const o = m.org;
  const [q,search] = useState("");
  const [archived,choose]=useState(false);
  const [filter,only]=useState<"all"|"read"|"todo">("all");
  const matches = (s:string) => searchText(s).toLowerCase().includes(searchText(q).toLowerCase());
  const included=o.rooms.filter(r => r.archived===archived);
  const rows = included.filter(r => (filter==="all" || (filter==="todo" ? r.todoCount : r.unread)) && matches(titleOf(r,o.bots)+r.title+r.topic+r.preview+
    r.people.map(mid=>o.bots.find(b=>b.id===mid)?.name).join(" ")));
  const drafts = Object.values(o.books).filter(b => filter==="all" && !archived && !o.rooms.some(r => r.id === b.topic.id)
    && !o.unsettled.some(post=>post.room===b.topic.id)
    && hasWriting(b.draft) && matches(titleOf(b.topic,o.bots)+(b.draft.origin ? "另聊" : "")));
  return <><input className="org-field" type="search" placeholder="搜索姓名、话题或最近一句" aria-label="查找历史"
    value={q} onChange={e => search(e.target.value)}/>
    {m.personalSpace && !q && !archived && <><DeliveryLog m={m}/><RoomContext m={m} initial={o.panel==="water"}/></>}
    {(archived || o.rooms.some(r=>r.archived)) && <div className="org-heading">
      <h3>{archived ? "已归档" : "最近话题"}</h3>
      <button type="button" onClick={()=>{choose(!archived);only("all");}}>{archived ? "回到最近" : "查看归档"}</button>
    </div>}
    {(filter!=="all" || included.some(r=>r.unread || r.todoCount)) && <div className="room-extras">
      <button type="button" aria-pressed={filter==="all"} onClick={()=>only("all")}>全部话题</button>
      {(filter==="read" || included.some(r=>r.unread)) && <button type="button" aria-pressed={filter==="read"}
        onClick={()=>only("read")}>有未读</button>}
      {(filter==="todo" || included.some(r=>r.todoCount)) && <button type="button" aria-pressed={filter==="todo"}
        onClick={()=>only("todo")}>有待办</button>}
    </div>}
    {drafts.map(b => <button type="button" className="org-forward" key={b.topic.id} onClick={() => {
      o.select(b.topic); o.setPanel(undefined); m.enterAiBook(m.space,onlyDocument(b.draft) ? 0 : 1);
    }}>{b.draft.origin ? "另聊草稿" : onlyDocument(b.draft) ? "创作文稿" : "草稿"}　{titleOf(b.topic,o.bots)}<Icon name="chevron"/></button>)}
    {filter==="todo" ? rows.map(r=><button type="button" className="org-forward" key={r.id} onClick={()=>{
      o.select(r);o.setPanel("todos");m.enterAiBook(m.space);
    }}><span>{titleOf(r,o.bots)}</span><small>{r.todoCount} 项待办</small><Icon name="chevron"/></button>) :
      <Rooms m={m} rows={rows}/>}
    {o.unsettled.map(post => <button type="button" className="org-forward" key={post.requestId}
      onClick={() => {o.selectPending(post); m.enterAiBook(m.space);}}>
      <span>核对未确认的消息</span><small className="org-resume"><bdi>{o.itemLabel(post)}</bdi></small></button>)}
    {!rows.length && !drafts.length && !o.unsettled.length && <p className="org-hint">{q ? "没有匹配的话题。" : archived ? "还没有归档。" : "有了第一条消息，话题就会留在这里。"}</p>}
  </>;
}

function Departments({m}:Props) {
  const o=m.org;
  const [query,search]=useState("");
  const [notice,tell]=useState("");
  const groups=o.directory?.groups;
  const enter=async(team:Department)=>{
    tell("");
    const room=await o.reserveRoom(team);
    if (!room) {tell("未能核对成员。可刷新名册后重新打开，不会重复建群。");return;}
    if (room.firstUnread && room.firstUnread<room.revision) o.jump(room.id,room.firstUnread);
    else o.select(room);
    o.setPanel(undefined);
    m.enterAiBook(m.space);
  };
  const rows=groups?.map(team=>{
    const members=team.people.map(id=>o.bots.find(p=>p.id===id));
    const room=o.rooms.find(r=>r.groupKey===team.groupKey);
    const names=members.map(shortName).join("、");
    return {team,room,names,ready:members.every(p=>!!p && available(p))};
  }).filter(({team,names,room})=>searchText([team.title,team.purpose,names,room?.alias].join(" "))
    .includes(searchText(query)));
  return <>
    <input type="search" aria-label="查找职能群" placeholder="按专长、群名或成员找" autoComplete="off"
      className="org-field" value={query} onChange={e=>search(e.target.value)}/>
    <p className="org-hint">点一组人继续聊。第一次打开才建群，不带入私聊，不调用模型。</p>
    {notice && <p className="org-hint" role="alert">{notice}</p>}
    {rows?.map(({team,room,names,ready})=><div key={team.groupKey} className="org-contact">
      <span className="org-face"><TeamMark people={team.people} bots={o.bots}/></span>
      <button type="button" className="org-line" aria-label={"打开"+team.title}
        onClick={()=>void enter(team)} disabled={o.busy || (!room && !ready)}>
        <span className="org-caption"><strong>{team.title}</strong>
          <small>{room?.archived ? "已归档" : room?.unread ? room.unread+" 条未读" :
            !room && !ready ? "成员不可用" : team.people.length+" 人"}</small></span>
        <span className="org-preview">{room?.alias ? "已命名为「"+room.alias+"」" : team.purpose}</span>
        <span className="org-preview department-members">{names}</span>
      </button>
    </div>)}
    {!rows?.length && <p className="org-hint">{groups ? "没有匹配的群。" : "暂时无法读取职能群。"}</p>}
  </>;
}

export function OrganizationPanel({m}:Props) {
  const dialog = useRef<HTMLDialogElement>(null);
  const o = m.org;
  const target=o.todoTarget;
  const [swarmHelp,help]=useState(false);
  const inHelp=swarmHelp&&o.panel==="swarm";
  const panel = inHelp?"usage":o.panel!;
  const boardTab = panel==="todos" || panel==="memory" || panel==="handoff" ? panel : undefined;
  const dismiss = () => {
    if(o.busy)return;
    if(inHelp){help(false);return}
    o.setPanel(undefined)
  };
  useEffect(() => {
    const node = dialog.current!;
    node.showModal();
    return () => node.close();
  },[]);
  return <dialog ref={dialog} className="org-dialog" aria-label={headings[panel]}
    onCancel={e => {e.preventDefault(); dismiss();}} onKeyDown={e => {
      if (e.key === "Escape") e.stopPropagation();
    }} onClick={e => {if (e.target === e.currentTarget) dismiss();}}>
    <div className="org-panel">
      <div className="org-panel-title"><h2>{panel==="swarm" && <SwarmMark size={25}/>}{headings[panel]}</h2></div>
      {(boardTab || panel==="members") && o.saved && <BoardTabs m={m} room={o.saved}/>}
      {panel === "group" || panel === "regroup" || panel === "swarm" ? <Assemble key={panel} m={m} swarm={panel === "swarm"} openUsage={()=>help(true)}/> :
        <div key={panel} className="org-panel-scroll">
          {panel==="overview" && <RoomTodos m={m}/>}
          {panel === "departments" && <Departments m={m}/>}
          {panel === "new" && <>
            <button type="button" className="org-forward" onClick={() => o.setPanel("group")}><Icon name="group"/><span>发起群聊</span><Icon name="chevron"/></button>
            {!!o.directory?.groups?.length && <button type="button" className="org-forward" onClick={()=>o.setPanel("departments")}>
              <Icon name="group"/><span>职能群</span><small>按专长找人</small><Icon name="chevron"/></button>}
            <button type="button" className="org-forward" onClick={() => o.setPanel("swarm")}><SwarmMark size={22}/><span>发起蜂群研讨</span><Icon name="chevron"/></button>
            <div className="org-heading"><h3>和一个人开新话题</h3></div>
            {o.bots.map(p => <Contact key={p.id} person={p} m={m} fresh/>)}
          </>}
          {(panel==="history" || panel==="outgoing" || panel==="water") && <History m={m} key={panel}/>}
          {panel === "usage" && <UsageView m={m}/>}
          {boardTab && o.saved && <RoomBoard m={m} key={o.saved.id} room={o.saved} tab={boardTab}
            target={boardTab==="todos" && target?.room===o.saved.id ? target : undefined}/>}
          {panel === "members" && <>
          {o.saved && <TopicChoices key={o.saved.id} m={m} room={o.saved}/>}
          {o.current?.people.map(id => <button type="button" className="org-forward" key={id}
              onClick={() => showMember(m,id,true)}>
              <BotMark person={o.bots.find(p => p.id === id)} chief={id === o.bots[0]?.id} size={34}/>
              <span>{o.bots.find(p => p.id === id)?.name}</span>
              {o.current!.people.length > 1 && id===(o.saved?.lead ?? o.current!.people[0]) ? <small>负责人</small>
                : o.bots.find(p => p.id === id)?.status === "candidate" && <small>候选</small>}<Icon name="chevron"/></button>)}
            <button type="button" className="org-link" onClick={() => o.setPanel("regroup")}>
              {(o.current?.people.length ?? 0) > 1 ? "调整成员，另开群聊" : "邀请其他成员建群"}，不带入原消息</button>
            {o.saved && !o.saved.archived && o.saved.kind!=="direct" &&
              !o.assembly.goal && !o.assembly.title && !o.assembly.choice && !o.unsettled.some(pendingSwarm) &&
              <button type="button" className="org-forward" disabled={o.busy} onClick={()=>{
                o.assemble({choice:teamOrder(o.saved!)});
                o.setPanel("swarm");
              }}><SwarmMark size={21}/><span>用这组人发起研讨</span><Icon name="chevron"/></button>}
          </>}
        </div>}
      <button type="button" className="org-close" disabled={o.busy} onClick={dismiss}>返回</button>
    </div>
  </dialog>;
}
