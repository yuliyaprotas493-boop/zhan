import { useLayoutEffect, useRef, useState } from "react";
import { BotMark, Icon, shortName } from "./BotMark";
import { active, titleOf, type Reply, type Room, type Turn } from "./conversationClient";
import { formatTranscript, states } from "./roomTranscript";
import { moment, showMember } from "./OrganizationHome";
import { safeCopyText } from "./storage";
import { MaterialCompare } from "./MaterialCompare";
import { RoomTemplates } from "./RoomTemplates";
import { MemberAudit } from "./MemberAudit.tsx";
import { OrcaReplay } from "./OrcaReplay.tsx";
import { MemberLessons, OtherMethods } from "./MemberLessons.tsx";
import { elapsedLabel, RoomActivity } from "./RoomActivity";
import { RoomFiles } from "./RoomFiles";
import { RoomTransfers } from "./RoomTransfers.tsx";
import { WebViewer } from "./WebViewer.tsx";
import { DeviceTransfer } from "./DeviceTransfer";
import { ReplyIncidents } from "./ReplyIncidents.tsx";
import { RoomContext } from "./RoomContext.tsx";
import { excerptUsage } from "./roomContext.ts";
import { SeatDocuments } from "./SeatDocuments.tsx";
import { RoomHandoffs } from "./RoomHandoffs.tsx";
import { RoomDevice } from "./RoomDevice";
import { RoomImage } from "./RoomImage";
import { RoomSkills } from "./RoomSkills";
import { RoomMarks } from "./RoomMarks";
import { RoomLearning } from "./RoomLearning";
import type { MuseV9Model } from "./shellModel";

export type BookProps = {m:MuseV9Model; close:()=>void};
export const stateLabel = (r:Reply) => states[r.state];

export function takeToDesk(m:MuseV9Model, text:string) {
  if (!text.trim()) return;
  if (m.quickText && m.quickText !== text) {
    m.org.setError("「记一件事」中已有草稿，请先处理，原文已保留。");
    return;
  }
  m.setQuickText(text);
  m.setMode("input");
}

function exportText(text:string,name="绽-文稿.txt",json=false) {
  const a = document.createElement("a");
  a.href = URL.createObjectURL(new Blob([text],{type:json ? "application/json;charset=utf-8" : "text/plain;charset=utf-8"}));
  a.download = name;
  a.click();
  setTimeout(() => URL.revokeObjectURL(a.href),30000);
}

function useVisiblePage(m:MuseV9Model,index:number) {
  const slot=m.split ? m.crewSlot : null;
  const [covered,set]=useState(false);
  useLayoutEffect(()=>{
    const check=()=>set(!!slot?.hasChildNodes());
    check();
    if (!slot) return;
    const observer=new MutationObserver(check);
    observer.observe(slot,{childList:true});
    return ()=>observer.disconnect();
  },[slot]);
  return !covered && m.bookPage===index && !m.org.panel && !m.activeShelf && !m.profileReturn &&
    (m.mode==="ai_book" || (m.split && m.mode==="idle"));
}

export function WritingPage({m,close}:BookProps) {
  const visible=useVisiblePage(m,0);
  const editor = useRef<HTMLTextAreaElement>(null);
  const [reading, setReading] = useState(false);
  const [removed, remember] = useState("");
  const [clearing, askClear] = useState(false);
  const [notice, tell] = useState("");
  const o = m.org, room = o.current;
  const page = o.draft.page ?? "";
  if (!room) return null;
  const back = () => o.setTool(undefined);
  const insert = (text:string) => {
    if (o.draft.text || o.draft.titles?.length || o.draft.quote || o.pending || o.busy || o.saved?.archived || Array.from(text).length > 1200)
      return false;
    o.edit({text});
    back();
    m.forceBookPage(1);
    return true;
  };
  const append = (part:string) => {
    const text = [o.draft.text,part].filter(Boolean).join("\n\n");
    if (o.draft.titles?.length || o.draft.quote || o.draft.origin || o.pending || o.busy || o.saved?.archived ||
        Array.from(text).length>1200) return false;
    o.edit({text});
    back();
    m.forceBookPage(1);
    return true;
  };
  if (o.tool?.name === "compare") return <MaterialCompare key={room.id} back={back} insert={insert}
    append={o.draft.text && !o.draft.origin && !o.draft.quote && !o.draft.titles?.length ? append : undefined}
    initial={o.tool.files}/>;
  if (o.tool?.name === "image") return <RoomImage key={room.id} back={back}/>;
  if (m.personalSpace && o.tool?.name === "transfers") return <RoomTransfers key={room.id} room={room}
    visible={visible} archived={!!o.saved?.archived} responding={!!o.saved?.jobs.some(active)} connection={o.usage?.revision}
    quote={draft=>{
      if (draft.room!==room.id || draft.revision!==o.saved?.revision || o.saved?.archived ||
          !o.saved?.people.includes(draft.actor) || !o.bots.some(b=>b.id===draft.actor))
        return "话题或收件人已有变化，请重新核对。";
      if (o.pending || o.busy || o.draft.origin || o.draft.follow || o.draft.text || o.draft.quote ||
          o.draft.titles?.length || o.material) return "对话中已有草稿或待处理内容，请先处理。";
      o.edit({mode:"ask",to:draft.actor,text:draft.text,follow:undefined,named:undefined});
      o.setTool(undefined);
      m.forceBookPage(1);
      if (!o.usage?.model) o.setError("选段已放入草稿。要请成员回答，请先连接本机模型。");
    }}
    pair={()=>{o.setTool({room:room.id,name:"pair"});m.forceBookPage(2);}}
    bots={o.bots} request={o.transfers} back={back} refresh={o.refreshNow} initial={o.tool.files?.[0]}
    focus={o.tool.initial} blocked={!!(o.pending || o.busy || o.draft.origin)}/>;
  if (o.tool?.name === "skills") return <RoomSkills key={o.tool.actor} m={m} back={back}/>;
  if (o.tool?.name === "files") return <RoomFiles key={room.id} back={back} insert={insert}
    transfer={m.personalSpace ? file=>o.setTool({room:room.id,name:"transfers",files:[file]}) : undefined}
    write={text => {
      const joined = [page,text].filter(Boolean).join("\n\n");
      if (joined.length > 30000) return false;
      o.edit({page:joined});
      back();
      return true;
    }}
    compare={files => o.setTool({room:room.id,name:"compare",files})}/>;
  if (o.tool?.name === "templates" && m.members) return <RoomTemplates key={room.id} initial={o.tool.initial ?? ""}
    request={o.templates} back={back} insert={insert}/>;
  function passage() {
    const box = editor.current;
    return box && box.selectionEnd > box.selectionStart ? page.slice(box.selectionStart,box.selectionEnd) : page;
  }
  const send = () => {
    const next = [o.draft.text,passage()].filter(Boolean).join("\n");
    if (Array.from(next).length > 1200) { tell("一次最多带 1200 字，选中需要的段落再试。"); return; }
    o.edit({text:next});
    m.forceBookPage(1);
  };
  const importFile = async (file?:File) => {
    const box=editor.current;
    if (!file || !box || reading) return;
    if (file.size > 120000) {tell("仅支持小型纯文本文件。"); return;}
    setReading(true);
    askClear(false);
    try {
      const plain = new TextDecoder("utf-8",{fatal:true}).decode(await file.arrayBuffer());
      // Don't resurrect an old draft after changing rooms. The editor stays
      // writable during I/O, so append to its *current* text, including edits.
      if (box !== editor.current || !box.isConnected) return;
      const joined = box.value ? box.value+"\n"+plain : plain;
      if (plain.includes("\0") || !plain.trim() || joined.length > 30000) throw new Error();
      o.put(room!,{page:joined});
      remember("");
      tell("已放入文稿，尚未发送。");
    } catch {tell("请选用 UTF-8 纯文本，合计不超过三万字。");}
    finally {setReading(false);}
  };
  return <div className="room-paper">
    <details className="v9-fold writing-tools">
      <summary>文稿工具</summary>
      <div className="org-heading"><h3>{titleOf(room,o.bots)} · 文稿</h3>
      <label className="org-upload">{reading?"正在读取…":"导入文本"}<input type="file" disabled={reading} accept=".txt,.md,.csv,text/plain" aria-label="导入文本"
        onChange={e => {void importFile(e.target.files?.[0]);e.target.value="";}}/></label></div>
    <div className="room-extras">
      <button type="button" onClick={() => o.setTool({room:room.id,name:"files"})}>本机文件</button>
      <button type="button" onClick={() => o.setTool({room:room.id,name:"image"})}>截图涂黑</button>
      <button type="button" onClick={() => o.setTool({room:room.id,name:"compare"})}>材料对照</button>
      <button type="button" onClick={() => o.setTool({room:room.id,name:"templates"})}>任务模板</button>
      <button type="button" onClick={() => o.setTool({room:room.id,name:"skills"})}>技能库</button>
      {page.trim() && <button type="button" onClick={() => o.setTool({room:room.id,name:"templates",initial:passage()})}>存为模板</button>}
      {!!page && !reading && !clearing && <button type="button" onClick={()=>askClear(true)}>清空文稿</button>}
      {!page && removed && <button type="button" onClick={()=>{o.edit({page:removed});remember("");tell("");}}>撤销清空</button>}
    </div>
    </details>
    {clearing && !!page && <div className="room-extras"><span>清空本话题的文稿？</span>
      <button type="button" onClick={()=>askClear(false)}>取消</button>
      <button type="button" onClick={()=>{
        remember(page);o.edit({page:""});askClear(false);tell("已清空，离开或继续写之前可以撤销。");
      }}>确认清空</button></div>}
    <textarea ref={editor} className="room-editor" aria-label="创作文稿" maxLength={30000} value={page}
      onChange={e => {tell("");remember("");askClear(false);o.edit({page:e.target.value});}}
      placeholder="写点什么…"/>
    <p className="org-hint" role="status">{o.draftWarning || notice || (page ? page.length+" 字"+(o.encrypted ? "" : " · 仅当前页") : "")}</p>
    <div className="room-actions">
      <button type="button" onClick={close}>返回</button>
      {!!page && <><button type="button" disabled={!page} onClick={() => void safeCopyText(passage()).then(ok => tell(ok ? "已复制" : "请选中文字复制"))}>复制</button>
      <button type="button" disabled={!page} onClick={() => exportText(page)}>下载</button>
      <button type="button" className="btn-primary" disabled={!page.trim() || o.busy || !!o.pending || !!o.saved?.archived} onClick={send}>带回对话</button></>}
    </div>
  </div>;
}

function ContextUse({reply}:{reply:Reply}) {
  const info=reply.contextMeter;
  if (!info || reply.state!=="answered" || !reply.prompt || !reply.completion ||
      ![info.window,info.included,info.required,info.shortened,info.omitted].every(n=>Number.isSafeInteger(n) && n>=0) ||
      info.window<reply.prompt+reply.completion || info.included<info.required+info.shortened) return null;
  return <small className="context-usage">本次上下文占用 {reply.prompt+reply.completion} / {info.window} 词元。
    {info.included ? "带入 "+info.included+" 条前文" : "未带入前文"}
    {info.required>0 && "，含指定引用或同轮意见 "+info.required+" 条"}
    {info.shortened>0 && "，其中 "+info.shortened+" 条仅取首尾"}。
    {info.omitted>0 && "另有 "+info.omitted+" 条近期内容未带入。"}
    {info.lessonUsed!==undefined && (info.lessonUsed ? "已带入你为本轮选用的做法。" : "空间不足，未带入你选用的做法。")}
    {info.preferenceUsed===true && "已带入该成员的常驻指令。"}
    {info.answerDepthUsed===true && (info.answerDepth==="brief" ? "已带入简洁偏好。" : "已带入详细偏好。")}
    {info.answerDepthUsed===false && (info.answerDepthSkip==="instruction" ?
      "本次以你提出的回答要求为准。" : "本次优先保留材料，未带入回答深度偏好。")}
    {info.documentUsed!==undefined && (info.documentUsed ? "已带入" : "空间不足，未带入")+
      info.document+" 第 "+info.documentRevision+" 版。"}
    {excerptUsage(info)}
    {info.preferenceUsed===false && "本次优先保留问题和前文，未带入常驻指令。"}
    如需更早的内容，可回到原消息点引用。
  </small>;
}

function Trace({item}:{item:Turn}) {
  return <li><time>{moment(item.at)}</time>
    <p>{item.text}</p>{item.quote && <small>引用了{item.quote.name}的话</small>}
    {item.record && <p>{item.record}</p>}
    {item.mode === "note" && <small>私有笔记 · 未送给模型</small>}
    {item.replies.map(r => <details key={r.job}>
      <summary>{r.name}　{stateLabel(r)}</summary>
      {r.assignment && <small>本轮分工　{r.assignment}</small>}
      <p>{r.text ?? (r.state === "unknown" ? "未确认完整回复，用量仍占用。" : stateLabel(r))}</p>
      <small>{r.model}{r.threads && " · "+r.threads+" 线程"}{r.elapsedMs != null && ` · 输入 ${r.prompt}，输出 ${r.completion} 个词元 · ${elapsedLabel(r.elapsedMs)}`}</small>
      <ContextUse reply={r}/>
    </details>)}
  </li>;
}

function KeepTranscript({m,room}:{m:MuseV9Model;room:Room}) {
  const form=useRef<HTMLDetailsElement>(null);
  const generation=useRef(0);
  const reading=useRef(false);
  const [status,tell]=useState("");
  const visible=m.bookPage===2 && !m.org.panel && !m.activeShelf && !m.profileReturn &&
    (m.mode==="ai_book" || (m.split && m.mode==="idle"));
  useLayoutEffect(()=>{
    const cancel=()=>{generation.current++;reading.current=false;};
    const hide=()=>{if(document.hidden){cancel();tell("");}};
    // In split view the crew pane covers the book without unmounting it.
    // Opening and closing it must not resume a previous plaintext export.
    const crew=m.split && m.crewSlot;
    const observer=crew && new MutationObserver(()=>{cancel();tell("");});
    if (crew && observer) observer.observe(crew,{childList:true});
    tell("");
    document.addEventListener("visibilitychange",hide);
    return ()=>{cancel();if (observer) observer.disconnect();document.removeEventListener("visibilitychange",hide);};
  },[visible,room.id,room.revision,room.labelVersion,m.split,m.crewSlot]);
  const save=async(json:boolean)=>{
    if (reading.current || !visible || document.hidden) return;
    const step=++generation.current;
    const current=()=>step===generation.current && !!form.current?.open && !document.hidden &&
      !(m.split && m.crewSlot?.hasChildNodes()) && form.current.getClientRects().length>0 &&
      getComputedStyle(form.current).visibility==="visible";
    reading.current=true;
    tell("正在核对全部记录…");
    try {
      const rows=await m.org.transcript(room,current);
      if (!current()) return;
      exportText(formatTranscript(titleOf(room,m.org.bots),rows,json),
        "绽-话题记录-"+new Date().toISOString().slice(0,10)+(json ? ".json" : ".txt"),json);
      tell("已请求下载 "+rows.length+" 条记录。");
    } catch {
      if (current()) tell("未能核对完整话题，请刷新后重试。");
    } finally {
      if (step===generation.current) reading.current=false;
    }
  };
  const waiting=room.jobs.some(active) || !!m.org.pending || m.org.busy;
  return <details ref={form} className="room-archive" onToggle={e=>{
    if (!e.currentTarget.open) {generation.current++;reading.current=false;tell("");}
  }}>
    <summary>保存本话题记录</summary>
    <p className="org-hint">下载全部 {room.revision} 条明文记录，含本机笔记、引用和回复，不含草稿、个人标记或其他话题。</p>
    <div className="room-extras">
      <button type="button" disabled={waiting} onClick={()=>void save(false)}>下载文本</button>
      <button type="button" disabled={waiting} onClick={()=>void save(true)}>下载 JSON</button>
    </div>
    {(waiting || status) && <p className="org-hint" role="status">{waiting ? "本轮结束并核对送达后可下载。" : status}</p>}
  </details>;
}

export function TracePage({m,close}:BookProps) {
  const visible=useVisiblePage(m,2);
  const o = m.org, room = o.current;
  if (!room) return null;
  if (m.personalSpace && (o.tool?.name==="pair" || o.tool?.name==="browser")) {
    return <div className="room-paper dt-surface">
      {o.tool.name==="browser" ? <WebViewer visible={visible}/> : <DeviceTransfer key={room.id} visible={visible}
        target={{topic:titleOf(room,o.bots),insert:text=>{
          if (!visible || o.tool?.room!==room.id || o.saved?.archived || o.busy || o.pending || o.material ||
              o.draft.text || o.draft.titles?.length || o.draft.origin || o.draft.quote || o.draft.follow ||
              o.draft.todo || o.draft.memory || o.draft.submission || Array.from(text).length>1200) return false;
          o.edit({text,connection:null});
          return true;
        }}}/>}
      <div className="room-actions"><button type="button" onClick={()=>o.setTool(undefined)}>返回</button></div>
    </div>;
  }
  if (o.tool?.name === "device") return <RoomDevice key={o.tool.section} section={o.tool.section} read={o.device} sources={m.personalSpace ? o.sources : undefined}
    snapshots={m.personalSpace ? o.snapshots : undefined} changed={o.refreshNow} back={()=>o.setTool(undefined)}/>;
  if (o.tool?.name === "marks") return <RoomMarks m={m} key={o.tool.actor}/>;
  if (o.tool?.name === "activity") return <RoomActivity key={o.tool.actor ?? o.tool.section} section={o.tool.section} bots={o.bots} actor={o.tool.actor} request={o.activity}
    timeline={m.personalSpace ? <><MemberAudit m={m} actor={o.tool.actor} initial={o.tool.section==="audit"}/>
      {!o.tool.actor && <OrcaReplay m={m} initial={o.tool.section==="replay"}/>}</> : undefined}
    funding={m.personalSpace ? o.funding : undefined}
    picker={m.personalSpace ? {read:o.snapshots,changed:o.refreshNow} : undefined}
    sources={m.personalSpace ? o.sources : undefined}
    back={() => o.setTool(undefined)} jump={(id,turn) => {if (o.jump(id,turn)) m.forceBookPage(1);}}/>;
  if (o.tool?.name === "learning") {
    const select:Parameters<typeof MemberLessons>[0]["select"]=ref=>{
      if (o.draft.origin || o.pending || o.busy || o.draft.follow || (ref.source && o.draft.quote)) {
        m.showToast("请先处理未完成的分支、引用、追问或投递。"); return;
      }
      if (o.material) {m.showToast("请先移除本次已选的资料。");return;}
      if (!o.usage?.model) {m.showToast("请先连接本机模型。");return;}
      o.edit({mode:"ask",to:ref.actor,follow:undefined});
      o.attach({room:room.id,ref});
      o.setTool(undefined);
      m.forceBookPage(1);
    };
    return <RoomLearning client={m.discussions}
    back={() => o.setTool(undefined)} open={id => {
      o.setTool(undefined); m.setSpace("decisions");
      m.setSheetTarget({kind:"discussion",id}); m.setMode("sheet");
    }}>
      {m.personalSpace && o.saved && <MemberLessons key={room.id} room={room.id} request={o.lessons} select={select}/>}
      {m.personalSpace && room.kind==="direct" && !o.saved?.goal && !o.saved?.archived && !o.draft.origin &&
        <OtherMethods key={"other-"+room.id} room={room.id} actor={room.people[0]} request={o.lessons} select={select}
          member={titleOf(room,o.bots)} active={visible}/>}
    </RoomLearning>;
  }
  return <div className="room-paper"><div className="room-trace"><details className="v9-fold"><summary>记录与用量</summary>
    <button type="button" className="org-forward" onClick={()=>o.setTool({room:room.id,name:"marks"})}>
      <span>我的标记</span><small>收藏与待核实的回复</small><Icon name="chevron" size={15}/></button>
    <button className="org-forward" type="button" onClick={() => o.setTool({room:room.id,name:"activity"})}>
      <span>活动与用量</span><small>成员贡献与每日清单</small><Icon name="chevron" size={15}/></button>
    {m.discussions && <button className="org-forward" type="button" onClick={() => o.setTool({room:room.id,name:"learning"})}>
      <span>选择与经验</span><small>想法、结果与提醒</small><Icon name="chevron" size={15}/></button>}
    </details>
    {m.personalSpace && o.saved && <ReplyIncidents m={m} key={"incident-"+room.id} room={room.id}/>}
    {m.personalSpace && o.saved && <RoomContext m={m} key={room.id} room={room.id}/>}
    {m.personalSpace && o.saved && room.kind!=="direct" && <>
      <RoomHandoffs m={m}/>
      <SeatDocuments key={room.id} room={o.saved} bots={o.bots} read={o.documents} select={ref=>{
        if (o.draft.origin || o.pending || o.busy || o.draft.follow) {
          m.showToast("请先处理未完成的分支、追问或投递。");
          return;
        }
        if (!o.usage?.model) { m.showToast("先连接本机模型，再为这次提问选用资料。"); return; }
        o.edit({mode:"ask",to:ref.actor,follow:undefined});
        o.attach({room:room.id,ref});
        m.forceBookPage(1);
      }}/>
    </>}
    <div className="org-heading"><h3>{room.kind === "direct" ? "对话对象" : "参与和分工"}</h3>
      <button type="button" onClick={() => o.setPanel("usage")}>本机用量<Icon name="chevron" size={15}/></button></div>
    {room.people.map(id => {
      const person = o.bots.find(p => p.id === id);
      const responsible = (o.saved?.lead ?? room.people[0])===id;
      return <button type="button" className="org-choice" key={id} onClick={() => showMember(m,id,true)}>
        <BotMark person={person} chief={id === o.bots[0]?.id} size={38}/><span>
          <strong>{shortName(person)}{room.people.length > 1 && responsible && " · 负责人"}</strong>
          <small>{room.kind === "swarm" && responsible ? "汇总各方意见，给出下一步建议" : person?.purpose}</small>
        </span><Icon name="chevron" size={15}/></button>;
    })}
    {!!o.saved?.revision && <div className="org-heading"><h3>话题记录</h3></div>}
    {!!o.saved?.revision && <KeepTranscript m={m} room={o.saved}/>}
    {o.turns[0]?.turn > 1 && <button type="button" className="org-link" onClick={() => void o.older()}>查看更早记录</button>}
    {o.turns.length ? <ol>{o.turns.map(item => <Trace item={item} key={item.id}/>)}</ol>
      : null}
  </div><div className="room-actions"><button type="button" onClick={close}>返回</button>
    <button type="button" className="btn-primary" onClick={() => m.forceBookPage(1)}>回到对话</button></div></div>;
}
