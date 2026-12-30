import { useEffect, useLayoutEffect, useRef, useState } from "react";
import { BotMark, Icon, shortName, SwarmMark } from "./BotMark";
import { active, available, labels, titleOf, type Quote, type ReplyMode } from "./conversationClient";
import { moment, showMember } from "./OrganizationHome";
import { stateLabel, takeToDesk, type BookProps } from "./RoomPages";
import { safeCopyText } from "./storage";
import { useMessageSearch } from "./useMessageSearch";
import { WorkReference } from "./WorkDiscussion";
import { deliveryNote, paused } from "./deliveryJournal";
import { HandOffTo, HandoffOrder } from "./RoomHandoffs.tsx";
import {MarkButtons, MarkBadge} from "./RoomMarks";
import {useVisibleReplies} from "./useVisibleReplies";
import {DraftGuide} from "./DraftGuide";
import {groupAdvisers, mentionPrefix, replyProgress, teamOrder} from "./roomRecipients";

function tools(text:string, m:BookProps["m"]) {
  const o = m.org;
  const page=[o.draft.page,text].filter(Boolean).join("\n\n");
  if (page.length > 30000) {o.setError("当前文稿已满，请先下载留存。");return;}
  o.edit({page});
  m.forceBookPage(0);
}

function firstReply(container:HTMLElement) {
  return container.querySelector("[data-unread]")?.closest<HTMLElement>(".room-reply");
}

function reveal(stream:HTMLElement, item:HTMLElement) {
  stream.scrollTop += item.getBoundingClientRect().top - stream.getBoundingClientRect().top - 10;
}

function WaitTime({started}:{started?:number}) {
  const [now,tick]=useState(Date.now);
  useEffect(()=>{
    const timer=window.setInterval(()=>tick(Date.now()),5000);
    return ()=>window.clearInterval(timer);
  },[]);
  const seconds=started ? Math.floor((now-started)/1000) : 0;
  if (seconds<10) return null;
  return <small> · 已等{seconds<60 ? seconds+"秒" : Math.floor(seconds/60)+"分"+seconds%60+"秒"}</small>;
}

export function Conversation({m, close}:BookProps) {
  const o = m.org, room = o.current;
  const field = useRef<HTMLTextAreaElement>(null);
  const stream = useRef<HTMLDivElement>(null);
  const atEnd = useRef(true);
  const [action, select] = useState<Quote>();
  const [find, search] = useState<string>();
  const expanded=!!o.draft.expanded;
  const expand=(open:boolean)=>o.edit({expanded:open || undefined});
  useVisibleReplies(m,stream,expanded || find!==undefined);
  const [more, show] = useState(false);
  const [notice, tell] = useState("");
  const results = useMessageSearch(m,find ?? "",room?.id);
  const draft = o.draft, text = draft.text || "";
  const [literal,setLiteral]=useState<string>();
  const prefix=mentionPrefix(room,text);
  const mention=literal===prefix?.raw ? undefined : prefix;
  const last = o.turns.at(-1);
  const running = !!o.saved?.jobs.some(active);
  const status = last?.replies.map(r => r.state).join();
  const hasTarget = !!o.pin && o.turns.some(t => t.turn === o.pin?.turn);
  useLayoutEffect(() => {
    const node = stream.current;
    if (!node || find || expanded) return;
    const destination = node.querySelector<HTMLElement>(".room-turn.located");
    if (hasTarget && destination) {
      atEnd.current = false;
      reveal(node,o.saved?.firstUnread===o.pin?.turn ? firstReply(destination) ?? destination : destination);
    } else if (atEnd.current) {
      // Keep the live tail for a new discussion. If several replies came
      // in together, don't strand the beginning of the first one above it.
      const unread=firstReply(node);
      if (unread) reveal(node,unread);
      else node.scrollTop = node.scrollHeight;
    }
  }, [last?.id,status,find,hasTarget,o.pin?.turn,expanded]);
  if (!room) return <div className="room-paper">
    <p className="org-hint" role="status">{o.error || "正在读取对话…"}</p>
    <div className="room-actions"><button type="button" onClick={close}>返回</button>
      <button type="button" onClick={o.refreshNow}>重新读取</button></div></div>;
  const lead = o.saved?.lead ?? room.people[0];
  const person = o.bots.find(p => p.id === lead);
  const direct = room.kind === "direct", swarm = room.kind === "swarm";
  // A follow-up borrows one recipient only while this quotation is attached.
  // Dropping it restores the group's earlier mode and budget.
  const follow=draft.follow && draft.quote && !direct ? draft.quote.actor : undefined;
  const to = follow || draft.to;
  const mode = follow ? "ask" : draft.mode || (swarm ? "brief" : "ask");
  const title = titleOf(room,o.bots);
  const name = direct ? shortName(person)+(o.saved?.branch || draft.origin ? " · 另聊" : "")+(o.saved?.alias ? " · "+o.saved.alias : "") : title;
  const titles = draft.titles || [];
  const question = [titles.map(title => "「"+title+"」").join(" "),text].filter(Boolean).join("\n");
  const length = Array.from(question).length;
  const longDraft = length>=64 || text.split("\n",4).length>=4;
  const work = room.people.length;
  const archived = o.saved?.archived;
  // The receipt is matched against both the text and its sources. A follow-up
  // must not lose its single recipient while the original send is unresolved.
  const awaitingReceipt = o.busy || !!o.pending;
  const busy = awaitingReceipt || running || !!archived;
  const named = draft.named ?? [];
  const advisers=mode==="brief" && room.kind==="group" ? groupAdvisers(room.people,lead,o.bots,question) : undefined;
  const cost = mode==="roundtrip" ? 2 : mode === "ask" ? 1 : mode === "named" ? named.length : advisers ? advisers.length+1 : work;
  const connected = !!o.usage?.model;
  const changed = connected && !!(text || titles.length || draft.quote) && draft.connection !== o.usage?.revision;
  const reassigned = !!draft.lead && draft.lead!==lead && (mode==="each" || mode==="relay" ||
    mode==="brief" || (mode==="ask" && !to));
  const asking = connected && !changed && !reassigned;
  const route=mode==="roundtrip"&&to&&draft.quote&&draft.quote.actor!==to&&
    room.people.includes(to)&&room.people.includes(draft.quote.actor)?[to,draft.quote.actor]:null;
  const recipients = route ? route : mode==="ask" ? [to ?? lead] : mode==="named" ? named : advisers ? advisers.concat(lead) : room.people;
  const missing = asking ? recipients.filter(id=>o.usage?.routes?.[id]?.model===null) : [];
  const custom = asking && recipients.length===1 ? o.usage?.routes?.[recipients[0]] : undefined;
  const insufficient = asking && (o.usage!.remaining < cost || missing.length>0);
  const incomplete = asking && ((mode === "named" || !!advisers) && cost < 2 || mode==="roundtrip"&&!route);
  const transferred=!!(o.material && "source" in o.material && o.material.source);
  const canSend = !!text.trim() && !busy && !mention && length <= 1200;
  const send = async (via:ReplyMode, input=question) => {
    if (busy || (via !== "lookup" && !canSend) || (via !== "lookup" && via !== "note" && (!asking || insufficient || incomplete))) return;
    show(false);
    tell("");
    select(undefined);
    atEnd.current = true;
    if (await o.submit(room,via,input,via==="named" ? named : via==="brief" ? advisers : to,via === "lookup" ? undefined : draft.quote)) {
      setLiteral(undefined);
      field.current?.focus({preventScroll:true});
    }
  };
  const quote = (turn:string, actor:string, name:string, text:string) => {
    select(action?.turn === turn && action.actor === actor ? undefined : {turn,actor,name,text});
  };
  const recipient = action?.actor==="me" ? person : o.bots.find(b=>b.id===action?.actor);
  const options = (turn:string, actor:string, number:number) => action?.turn === turn && action.actor === actor &&
    <div className="room-message-tools" role="group" aria-label="消息操作">
      {!direct && actor!=="me" && recipient && available(recipient) && room.people.includes(actor) &&
        <button type="button" disabled={busy || !!draft.quote} onClick={()=>{
          o.edit({quote:action,follow:true});select(undefined);field.current?.focus();
        }}>追问{shortName(recipient)}</button>}
      {!direct && actor!=="me" && m.personalSpace && <HandOffTo m={m} source={action}
        disabled={busy || !!draft.quote || !!o.material} done={()=>{select(undefined);field.current?.focus();}}/>}
      {transferred && <span role="status">先移除本次做法，才能引用原话。</span>}
      <button type="button" disabled={busy || !!draft.quote || transferred} onClick={() => {
        o.edit({quote:action,follow:undefined});select(undefined);field.current?.focus();
      }}>引用</button>
      <button type="button" onClick={() => {void safeCopyText(action.text).then(ok=>tell(ok ? "已复制" : "请选中文字复制"));select(undefined);}}>复制</button>
      <button type="button" onClick={() => {tools(action.text,m);select(undefined);}}>放进创作</button>
      {o.saved && !archived && <button type="button" disabled={o.busy} onClick={()=>{
        if (draft.todo) {
          tell("还有一项待办草稿，点话题名可继续编辑。");
        } else {
          o.edit({todo:{text:action.text,person:actor==="me" ? null : actor,source:{turn,actor},
            token:crypto.randomUUID(),version:o.saved!.boardVersion}});
          o.setPanel("todos");
        }
        select(undefined);
      }}>记为待办</button>}
      <MarkButtons m={m} turn={turn} actor={actor} close={()=>select(previous=>previous===action ? undefined : previous)}/>
      {!o.saved?.goal && <button type="button" disabled={o.busy} onClick={()=>{
        if (o.assembly.goal || o.assembly.title || o.assembly.choice) {
          tell("已有一份蜂群筹备，先在「发起蜂群」中处理。");return;
        }
        o.assemble({goal:action.text,choice:direct ? undefined : teamOrder(o.saved ?? room)});
        select(undefined);
        o.setPanel("swarm");
      }}>用这句组队</button>}
      {recipient && available(recipient) && !o.saved?.goal && <button type="button" disabled={o.busy}
        onClick={()=>{
          const topic=o.open(recipient.id,true);
          o.put(topic,{text:action.text,origin:{room:room.id,turn:number,actor},
            connection:connected ? o.usage!.revision : null});
          select(undefined);
        }}>与{shortName(recipient)}另聊这句</button>}
      <button type="button" onClick={() => {
        o.setTool({room:room.id,name:"templates",initial:action.text});
        select(undefined);
        m.forceBookPage(0);
      }}>存为模板</button>
      {!m.hidePreview && <button type="button" onClick={() => takeToDesk(m,action.text)}>带到工作台</button>}
    </div>;
  const matches = find?.trim();
  const turns = matches ? [] : o.turns;
  const jobs = o.saved?.jobs ?? [];
  return <>
    <div className="room-bar">
      <button type="button" aria-label="历史" onClick={() => o.setPanel("history")}><Icon name="history"/></button>
      <button type="button" className="room-title" onClick={() => o.setPanel("members")}>
        <strong>{swarm ? <SwarmMark size={20}/> : direct ? <BotMark person={person} chief={!!person && person===o.bots[0]} size={21}/> :
          <Icon name="group" size={19}/>}<bdi>{name}</bdi></strong>
        <small>{m.personalSpace ? "个人空间" : "当前工程"} · {direct ? connected ? "本机咨询" : "未连接模型" :
          (swarm ? "蜂群研讨" : "群聊")+" · "+work+" 人"+(connected ? " · 共用模型" : "")}</small>
      </button>
      <button type="button" aria-label="新对话" onClick={() => o.setPanel("new")}><Icon name="plus" size={23}/></button>
    </div>
    {o.saved?.goal && <WorkReference m={m}/>}
    {find !== undefined && <div className="org-find"><input type="search" placeholder="搜索本话题的全部记录" maxLength={96} aria-label="查找消息"
      autoFocus value={find} onChange={e => search(e.target.value)}/><button type="button" onClick={() => search(undefined)}>完成</button></div>}
    {!matches && o.pin && <div className="room-location"><span>第 {o.pin.turn} 条 · 查看历史</span>
      {last && last.turn < room.revision && <button type="button" onClick={() => o.jump(room.id,last.turn+1)}>看后续</button>}
      <button type="button" onClick={() => {atEnd.current = true; o.latest();}}>回到最新</button></div>}
    <div ref={stream} className="room-stream" hidden={expanded} role="log" aria-label="消息记录" onScroll={e => {
      const n = e.currentTarget;
      atEnd.current = n.scrollHeight-n.clientHeight-n.scrollTop < 75;
    }}>
      {turns[0]?.turn > 1 && <button type="button" className="org-link" onClick={() => void o.older()}>更早的消息</button>}
      {!matches && room.revision && !o.turns.length ? <p className="org-hint">正在读取消息…</p> : null}
      {matches && <div role="group" aria-label="本话题的匹配消息" className="message-results">
        {results.hits.map(hit => <button type="button" key={hit.turn} onClick={() => {
          if (o.jump(hit.room,hit.turn)) search(undefined);
        }}><small>{moment(hit.at)}　{hit.author} · 第 {hit.turn} 条</small><span>{hit.excerpt}</span></button>)}
        {results.loading ? <p className="org-hint">正在查找…</p> : results.error ?
          <button type="button" onClick={results.retry}>{results.error}，重试</button>
          : results.more ? <button type="button" onClick={results.more}>更早的结果</button>
          : !results.hits.length && <p className="org-hint">没有匹配的消息。</p>}
      </div>}
      {!room.revision && !find && <div className="room-hello">
        <div className="room-faces">{room.people.map(id => {
          const bot=o.bots.find(p=>p.id===id);
          return <button key={id} type="button" aria-label={"查看"+shortName(bot)+"资料"} onClick={()=>showMember(m,id,true)}>
            <BotMark person={bot} size={direct ? 68 : 42} chief={id===o.bots[0]?.id}/></button>;
        })}</div>
        <h2>{title}</h2>
        <p>{direct ? person?.purpose : "由"+shortName(person)+"负责。可以点名，也可以让大家分别回答。"}</p>
        {direct && person?.status === "candidate" && <p>候选成员 · 提供建议，尚未任职</p>}
        {o.saved?.goal && <p>只在本单讨论。工单原话可自行引用，文件和个人私聊不会自动带入。</p>}
        {connected ? <p>{direct ? "说说你想做的事，先一起想清楚。" : "成员会参考本话题的近期对话。本机笔记不会自动带入。"}</p>
          : <button type="button" className="org-link" onClick={() => o.setPanel("usage")}>连接本机模型，开始对话<Icon name="chevron" size={15}/></button>}
        <div className="room-starters">
          <button type="button" disabled={busy || !!draft.origin} onClick={() => void send("lookup",direct ? "成员职责" : "本次分工")}>{direct ? "查成员职责" : "查本次分工"}</button>
          <button type="button" onClick={() => o.setPanel("group")}>发起群聊</button>
          <button type="button" onClick={() => o.setPanel("swarm")}>发起蜂群</button>
        </div>
      </div>}
      {turns.map((t,i) => <div key={t.id} className={"room-turn"+(o.pin?.turn === t.turn ? " located" : "")}>
        {(i===0 || t.at-turns[i-1].at>300000) && <time>{moment(t.at)}</time>}
        {t.origin && <button type="button" className="org-link" onClick={()=>o.jump(t.origin!.room,t.origin!.turn)}>从这条消息另聊 · 查看出处</button>}
        <div className="room-me">
          {t.quote && <blockquote>{t.quote.name}　{t.quote.text}</blockquote>}
          <button type="button" className="room-balloon" onClick={() => quote(t.id,"me","我",t.text)}
            onContextMenu={e => {e.preventDefault();quote(t.id,"me","我",t.text);}}>{t.text}</button>
          {t.transfer ? <button type="button" className="org-link" onClick={()=>{
            o.setTool({room:room.id,name:"transfers",initial:t.id}); m.forceBookPage(0);
          }}>核对同区文件</button> :
            t.mode === "note" && <small>{swarm && t.turn===1 ? "研讨计划 · 尚未启动" : "已存本机 · 未发给成员"}</small>}
          <MarkBadge entry={t.marks?.me}/>
        </div>
        {options(t.id,"me",t.turn)}
        {t.record && <div className="room-record"><small>本机记录</small><p>{t.record}</p></div>}
        {t.replies.map(r => {
          const b = o.bots.find(p => p.id === r.actor);
          return <div key={r.job} className="room-reply">
            <button type="button" className="room-speaker" aria-label={"查看"+shortName(b)+"资料"}
              onClick={()=>showMember(m,r.actor,true)}>
              <BotMark person={b} chief={b === o.bots[0]} size={32}/>
            </button>
            <div><span className="room-author">{r.name.split("（")[0]}
              {t.mode==="roundtrip" ? r.actor===t.quote?.actor ? " · 接回续答":" · 接手答复" : t.mode === "brief" && r.actor === t.replies.at(-1)?.actor ? " · 汇总" : " · 建议"}
              {r.at && <time>{moment(r.at)}</time>}</span>
              {r.text ? <button type="button" className="room-answer" data-unread={r.unread ? r.job : undefined}
                onClick={() => quote(t.id,r.actor,r.name,r.text!)}
                onContextMenu={e => {e.preventDefault();quote(t.id,r.actor,r.name,r.text!);}}>{r.text}</button> :
                <span className={"room-state "+r.state}>{stateLabel(r)}{r.state === "unknown" && "，占用保留，未自动重试"}</span>}
              {r.sameAs && <p className="org-hint">与{r.sameAs}的回复相同。</p>}
              {r.overLength && <p className="org-hint">{r.overLength}</p>}
              {r.conflicts?.map(message=><p className="org-hint" key={message}>
                <strong>与原话核对　</strong>{message}</p>)}
              {r.calculation && <p className="org-hint">按提问复算　{r.calculation}。未判定回复是否一致。</p>}
              {r.totals && <details open={r.totals.attention} className="room-total">
                <summary>{r.totals.scope==="balance" ? "余额核对" : r.totals.scope==="final" ? "最终方案复算" : "本机复算"} · {r.totals.note}</summary>
                <span>{r.totals.calculation}</span>
                {r.totals.proposal && <span className="room-proposal">可选调整　{r.totals.proposal}</span>}
                <small>{r.totals.scope==="balance" ? "依据你的原话，用预算减去数量与单价的乘积。保留成员原答。" : r.totals.scope==="final" ? "只计最终方案中明确列出的金额，未叠加前面的提议。" : "按明确列出的元数相加，仅供核对。"}</small>
              </details>}
              <MarkBadge entry={t.marks?.[r.actor]}/>
              {options(t.id,r.actor,t.turn)}
            </div>
          </div>;
        })}
      </div>)}
    </div>
    <div className={"room-foot"+(expanded ? " draft-open" : "")}>
      {!more && !running && !find && <DraftGuide m={m} mention={mention} literal={()=>setLiteral(mention?.raw)}
        focus={()=>field.current?.focus({preventScroll:true})}/>}
      {o.saved?.plan && !archived && !running && <div className="room-wait">
        计划已保存，尚未发起研讨。
        {connected ? <button type="button" disabled={busy || !!text || !!draft.quote} onClick={()=>{
          o.edit({text:o.saved!.plan!,mode:"brief",to:undefined});field.current?.focus();
        }}>原目标填入草稿</button> : <button type="button" onClick={()=>o.setPanel("usage")}>连接本机模型</button>}
      </div>}
      {draft.origin && <div className="room-wait">只带入选中的这句话，可改写后再发。
        <button type="button" onClick={()=>o.jump(draft.origin!.room,draft.origin!.turn)}>回到出处</button>
        <button type="button" disabled={awaitingReceipt} onClick={()=>o.edit({origin:undefined})}>去掉关联</button></div>}
      {archived && <div className="room-wait" role="status">已归档，恢复后可继续。
        <button type="button" disabled={o.busy} onClick={()=>void o.reserveRoom(labels(o.saved!,{archived:false}))}>恢复话题</button></div>}
      {o.saved?.firstUnread && !find && !o.pin && !expanded &&
        <div className="room-wait"><button type="button" onClick={()=>{
          const root=stream.current;
          const target=root && firstReply(root);
          if (root && target && o.turns[0]?.turn<=o.saved!.firstUnread!) reveal(root,target);
          else o.jump(room.id,o.saved!.firstUnread!);
        }}>
          查看 {o.saved.unread} 条未读回复</button></div>}
      {running && <div className="room-wait" role="status"><span>{replyProgress(jobs,o.bots)}
        <WaitTime started={last?.id===o.saved?.latest ? last?.at : undefined}/>，可离开对话。</span>
        <button type="button" aria-label="停止回复" onClick={() => void o.stop(o.saved!)}>停止</button></div>}
      {o.draftWarning && <div className="room-wait" role="alert">{o.draftWarning}
        {o.encrypted && <button type="button" onClick={o.checkDraft}>知道了</button>}</div>}
      {!o.busy && (o.error || notice || o.pending) && <div role="status" className="room-wait">
        {o.ticket ? deliveryNote(o.ticket) : o.error || notice || "原消息送达情况待核对。"}
        {o.ticket?.phase==="queued" && <button type="button" onClick={()=>void o.delivery.adjust(o.ticket!,paused(o.ticket!)?"resume":"pause",m.showToast)}>
          {paused(o.ticket)?"恢复投递":"暂停投递"}</button>}
        {o.ticket?.phase==="dead" && <button type="button" onClick={()=>void o.delivery.retry(o.ticket!)}>重新排队</button>}
        {o.pending ? <button type="button" onClick={() => void o.reconcile()}>
          {o.ticket?.phase==="queued" || o.ticket?.phase==="dead" ? "取回草稿" : "核对原消息"}</button> :
          <button type="button" aria-label="关闭提醒" onClick={() => {o.setError("");tell("");}}>×</button>}</div>}
      {o.material && <button type="button" className="room-reference" disabled={awaitingReceipt}
        aria-label={"document" in o.material?"移除本次席位资料":"移除本次成员经验"} onClick={()=>o.attach(undefined)}>
        仅本次提问 · {shortName(o.bots.find(b=>b.id===o.material.actor))}　{"document" in o.material ? o.material.document+" 第 "+o.material.revision+" 版" : o.material.source ? "从其他话题选的做法" : "本人核对的做法"}　×
      </button>}
      {titles.map((title,i) => <button type="button" className="room-reference" key={title} disabled={awaitingReceipt}
        onClick={() => o.edit({titles:titles.filter((_,j) => i !== j)})} aria-label="移除引用">{title}　×</button>)}
      {draft.quote && <button type="button" className="room-reference" disabled={awaitingReceipt} aria-label="取消引用" onClick={() => o.edit({quote:undefined})}>
        {draft.quote.name}　{draft.quote.text}　×</button>}
      {more && <div className="room-extras">
        <button type="button" onClick={() => {show(false);search("");}}>查消息</button>
        <button type="button" onClick={() => {show(false);o.setTool({room:room.id,name:"files"});m.forceBookPage(0);}}>本机文件</button>
        {m.personalSpace && <button type="button" onClick={() => {show(false);o.setTool({room:room.id,name:"transfers"});m.forceBookPage(0);}}>同区文件</button>}
        <button type="button" onClick={() => {show(false);o.setTool({room:room.id,name:"image"});m.forceBookPage(0);}}>截图涂黑</button>
        <button type="button" onClick={() => {show(false);o.setTool({room:room.id,name:"compare"});m.forceBookPage(0);}}>材料对照</button>
        <button type="button" onClick={() => {show(false);o.setTool({room:room.id,name:"templates"});m.forceBookPage(0);}}>任务模板</button>
        <button type="button" onClick={() => o.setPanel("group")}>拉群</button>
        <button type="button" onClick={() => o.setPanel("swarm")}>发起蜂群</button>
        <button type="button" disabled={!canSend} onClick={() => void send("note")}>存笔记</button>
        <button type="button" onClick={() => o.setPanel("usage")}>模型与用量</button>
      </div>}
      {mode==="named" && <div className="room-names" role="group" aria-label="选择回答成员">
        {room.people.map(id=><button type="button" key={id} disabled={busy} aria-pressed={named.includes(id)}
          onClick={()=>o.edit({named:named.includes(id) ? named.filter(n=>n!==id) : [...named,id]})}>
          {named.includes(id) && <Icon name="check" size={14}/>}{shortName(o.bots.find(p=>p.id===id))}
        </button>)}
      </div>}
      {m.personalSpace && asking && (mode==="brief" || mode==="relay") && <HandoffOrder m={m} mode={mode} advisers={advisers}/>}
      {route&&asking&&<p className="org-hint">发送后由{shortName(o.bots.find(p=>p.id===route[0]))}接手，再自动回给{shortName(o.bots.find(p=>p.id===route[1]))}续答。共 2 次，任一步中断即停止。</p>}
      <div className="room-routing">
        {!direct ? <select aria-label="谁来回答" disabled={busy} value={mode === "ask" ? to ?? lead : mode}
          onChange={e => {
            const v = e.target.value;
            o.edit(room.people.includes(v) ? {mode:"ask",to:v,follow:undefined} :
              {mode:v as ReplyMode,to:undefined,follow:undefined,...(v==="named" && !draft.named ? {named:room.people.slice(0,2)} : {})});
          }}>
          {swarm ? <option value="brief">分工后汇总</option> : <>{m.personalSpace && o.saved && <option value="brief">按专长分派，负责人汇总</option>}<option value="each">分别回答</option><option value="relay">轮流回答</option></>}
          {mode==="roundtrip" && <option value="roundtrip">转交并自动回传</option>}
          {room.people.length>=2 && <option value="named">点名多人</option>}
          {room.people.map(id => <option key={id} value={id}>{lead===id ? "负责人 " : "@"}{shortName(o.bots.find(p=>p.id===id))}</option>)}
        </select> : null}
        {connected && reassigned ? <button type="button" className="org-link" disabled={busy}
          onClick={()=>o.edit({lead})}>负责人已变 · 沿用新分工</button> : changed ? <button type="button" className="org-link" disabled={busy}
          onClick={() => o.edit({connection:o.usage!.revision})}>仍存笔记 · 改为提问</button> :
        <button type="button" onClick={() => o.setPanel("usage")}>{connected ?
          (running ? "" : "需 "+cost+" 次 · ")+"余 "+o.usage!.remaining+" 次" : "仅本机记录"}</button>}
        {!m.hidePreview && <button type="button" disabled={awaitingReceipt || !text.trim() || !!draft.quote || !!titles.length}
          onClick={() => {
            if (!m.quickText || m.quickText === text) o.edit({text:""});
            takeToDesk(m,text);
          }}>带到工作台</button>}
      </div>
      {(expanded || (longDraft && !more && find===undefined)) && <div className="room-wait">
        <span>{length} / 1200 字{expanded ? " · 回车换行" : ""}</span>
        <button type="button" aria-expanded={expanded} onClick={()=>{
          expand(!expanded);field.current?.focus({preventScroll:true});
        }}>{expanded ? "收起编辑" : "展开编辑"}</button>
      </div>}
      <div className="room-entry">
        {!m.split && !expanded && <button type="button" className="room-back" onClick={close} aria-label="返回上一页"><Icon name="back"/></button>}
        <div>
          {!expanded && <button type="button" className="room-more" onClick={() => show(!more)} aria-expanded={more} aria-label="对话工具"><Icon name="plus"/></button>}
          <textarea aria-label="对话草稿" ref={field} placeholder={connected ? direct ? "和"+name+"说…" : "说说你的想法…" : "写本机笔记…"}
            rows={Math.min(4,text.split("\n").length)} value={text} readOnly={o.busy || archived}
            onChange={e => {
              tell("");
              const value=e.currentTarget.value;
              const next=mentionPrefix(room,value);
              if (literal!==next?.raw) setLiteral(undefined);
              if (next) {show(false);search(undefined);}
              o.edit({text:value});
            }}
            onKeyDown={e => {
              if (e.nativeEvent.isComposing || e.keyCode === 229) return;
              if (expanded) {
                if (e.key==="Escape") {e.preventDefault();expand(false);}
                return;
              }
              if (e.key === "Enter" && !e.shiftKey) {
                e.preventDefault(); void send(asking ? mode : "note");
              }
            }}/>
          <button className="room-send" type="button" disabled={!canSend || insufficient || incomplete} aria-label={asking ? "发送" : "存为本机笔记"}
            onClick={() => void send(asking ? mode : "note")}>{asking ? <Icon name="send" size={18}/> : "存"}</button>
        </div>
      </div>
      {length > 1200 && <p role="alert" className="org-hint">一次最多 1200 字，请分段发送。</p>}
      {!busy && !!missing.length && <p role="status" className="org-hint">
        {missing.map(id=>o.bots.find(b=>b.id===id)?.name || "成员").join("、")}指定的模型未启用。请调整成员工作偏好或在「本机模型与用量」中启用。</p>}
      {!busy && !!o.usage?.remaining && custom?.model && <p className="org-hint">{custom.backupUsed ? "主用未启用，将用备用模型 " : "将用 "}{custom.model}</p>}
      {!busy && !missing.length && insufficient && !!text.trim() && !mention && <p role="status" className="org-hint">
        {o.usage!.remaining ? "次数不够，请减少回答人数或在「＋」中存笔记。" :
          "本次授权的次数已用完。可在「＋」中存笔记，或查看模型与用量。"}</p>}
      {incomplete && <p role="status" className="org-hint">{mode==="roundtrip" ? "请重新选择转交的原话和接手人。" : advisers ? "负责人或其他成员暂不可用，请先交接或单独点名。" : "请选择至少两位，或从「谁来回答」中单独点名。"}</p>}
    </div>
  </>;
}
