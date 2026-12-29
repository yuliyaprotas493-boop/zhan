import { useLayoutEffect, useRef, useState } from "react";
import { available, titleOf } from "./conversationClient";
import type { Member } from "./membersClient";
import {
  accept, confirmed, page, prepare, response, typesHint, downloadOriginal,
  quotable, memberLabel, recipientLabel, transferAccess, transferDraft, transferLines,
  type Receipt, type Source, type TransferDraft, type TransferPage, type TransferScope,
} from "./roomTransfers.ts";
import { TransferQuote, type Excerpt } from "./TransferQuote.tsx";
import "./styles/room-transfers.css";

type Props = TransferScope & {
  quote?:(draft:TransferDraft)=>string|void;
  bots:Member[]; request:(body?:unknown)=>Promise<unknown>;
  back:()=>void; pair?:()=>void; refresh:()=>void; initial?:File; focus?:string;
};
type Call = (fields:Record<string,unknown>)=>Promise<unknown>;
type Choice = {file:File} | {original:Receipt;source:Source};
const when = (time:number) => new Date(time).toLocaleString("zh-CN",{hour12:false});
const merge = (rows:Receipt[]) => [...new Map(rows.map(item=>[item.id,item])).values()];

// Only a request id survives a same-tab refresh. Never persist bytes, names, hashes or grant data here.
function pendingKey(room:string, value?:string) {
  const slot="zhan.v9.transfers."+room;
  try {
    if (value===undefined) {
      const saved=sessionStorage.getItem(slot) || "";
      return /^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/.test(saved) ? saved : "";
    }
    if (value) sessionStorage.setItem(slot,value);
    else sessionStorage.removeItem(slot);
  } catch { /* The owner can still reconcile in this open page. */ }
  return value || "";
}

export function RoomTransfers(props:Props) {
  const {room,bots,back,refresh,blocked,initial,focus,visible,archived,responding,connection}=props;
  const latest=useRef(props);
  latest.current=props;
  const serial=useRef(0);
  const scroll=useRef<HTMLDivElement>(null);
  const [data,setData]=useState<TransferPage>();
  const [excerpt,preview]=useState<Excerpt>();
  const [choice,choose]=useState<Choice|undefined>(initial ? {file:initial} : undefined);
  const [to,choosePeople]=useState<string[]>(room.kind==="direct" ? room.people : []);
  const [expanded,expand]=useState(focus || "");
  const [busy,wait]=useState("");
  const [pending,setPending]=useState(()=>pendingKey(room.id));
  const [notice,tell]=useState("");
  const people=room.people.map(id=>bots.find(p=>p.id===id)).filter((p):p is Member=>!!p && available(p));
  const active=(actor:string)=>people.some(p=>p.id===actor);
  const currentName=(actor:string)=>bots.find(p=>p.id===actor)?.name;
  const source=choice && "source" in choice ? choice.source : undefined;
  const disabled=!!busy || !!pending;
  const {read,send:allowed}=transferAccess(props,data);
  const canSend=allowed && choice && to.length>0 && to.every(active) && (!source || active(source.actor));

  const excerptActive=!!(excerpt && read && !blocked && active(excerpt.actor) && props.quote);
  useLayoutEffect(()=>{
    if (excerpt && !excerptActive) {
      ++serial.current;
      preview(undefined);wait("");tell("话题或成员状态已变，请重新核对。");
    }
  },[excerpt,excerptActive]);

  function remember(id:string) {
    pendingKey(room.id,id);
    setPending(id);
  }
  async function run(label:string, work:(call:Call,valid:()=>boolean)=>Promise<void>) {
    if (!latest.current.visible) return;
    const ticket=++serial.current;
    const valid=()=>ticket===serial.current && latest.current.visible && latest.current.room.id===room.id;
    wait(label);
    tell("");
    try {
      await work(async fields=>{
        if (!valid()) throw new Error();
        const result=await latest.current.request({...fields,room:room.id});
        if (!valid()) throw new Error();
        return result;
      },valid);
    } catch (error) {
      if (valid()) {
        preview(undefined);
        tell(error instanceof Error && /[一-龥]/.test(error.message) ? error.message :
          "暂时未能核对文件，请刷新后重试。");
      }
    } finally { if (valid()) wait(""); }
  }

  function list(before?:number, target?:string) {
    void run("正在核对收件箱…",async (call,valid)=>{
      const result=page(await call({op:"list",before,focus:target}),room,before,target);
      if (!valid()) return;
      setData(old=>({...result,rows:merge([...(result.focus?[result.focus]:[]),
        ...(before && old ? old.rows : []),...result.rows])}));
      if (result.revision!==room.revision || result.archived!==archived || result.session!==connection) refresh();
    });
  }

  useLayoutEffect(()=>{
    preview(undefined);
    expand(focus || "");
    if (!pending) stage(initial ? {file: initial} : undefined);
  },[room.id,focus,initial]);

  // The desk keeps all book pages mounted. Never resume a prior operation on
  // return, or discard the pending id of a send already submitted.
  useLayoutEffect(()=>{
    wait("");
    if (!visible) preview(undefined);
    else list(undefined,focus);
    return ()=>{ ++serial.current; };
  },[room.id,focus,initial,visible,archived,connection]);

  function stage(next?:Choice) {
    choose(next);
    choosePeople(room.kind==="direct" ? room.people : []);
    tell("");
    if (scroll.current) scroll.current.scrollTop=0;
  }

  function saved(item:Receipt) {
    remember("");
    stage();
    expand(item.id);
    setData(old=>old && {...old,revision:Math.max(old.revision,item.turn),rows:merge([item,...old.rows])});
    tell("已存入 "+item.recipients.map(p=>recipientLabel(room,item,p.actor,currentName(p.actor))).join("、")+" 的本机收件箱。");
    refresh();
  }

  function send() {
    if (!canSend || !choice || !data || disabled) return;
    void run("正在校验并投递…",async (call,valid)=>{
      const file="file" in choice ? await prepare(choice.file) : choice.original;
      if (!valid()) return;
      const current=latest.current;
      if (!transferAccess(current,data).send || ![...to,...(source?[source.actor]:[])].every(actor=>
          current.room.people.includes(actor) && current.bots.some(p=>p.id===actor && available(p))))
        throw new Error("话题、连接或成员状态已变化，请刷新核对收件人。");
      const requestId=crypto.randomUUID();
      const {people,kind,title,revision}=room;
      remember(requestId);
      const payload=source ? {source:{id:source.id,actor:source.actor,sha256:file.sha256}} : {file};
      const raw=await call({op:"send",requestId,people,kind,title,revision,session:data.session,to,...payload});
      if (!valid()) return;
      const receipt=confirmed(raw,room,requestId,{file,to,source});
      if (receipt) saved(receipt);
    });
  }

  function resolve() {
    void run("正在核对原请求…",async (call,valid)=>{
      const status=response(await call({op:"resolve",id:pending}),room);
      if (!valid()) return;
      const found=confirmed(status,room,pending);
      setData(old=>old && {...old,session:status.session,archived:status.archived,revision:status.revision});
      if (found) saved(found);
      else {
        remember("");
        tell("已核对，原请求没有投递。请核对后重新发送。");
        refresh();
      }
    });
  }

  function download(item:Receipt,actor:string) {
    if (!data || !read || disabled || !active(actor)) return;
    void run("正在取回并核对文件…",async (call,valid)=>{
      const current=()=>valid() && transferAccess(latest.current,data).read &&
        latest.current.room.people.includes(actor) && latest.current.bots.some(p=>p.id===actor && available(p));
      const download=await downloadOriginal(call,current,room,item,actor,data.session);
      if (!current() || !download) return;
      const {entry,file}=download;
      setData(old=>old && {...old,rows:old.rows.map(r=>r.id===entry.id ? entry : r)});
      const url=URL.createObjectURL(file);
      try {
        const link=document.createElement("a");
        link.href=url;
        link.download=item.name;
        link.click();
        tell("原文件校验一致，已请求下载。保存结果请看本机下载记录。");
      } finally { window.setTimeout(()=>URL.revokeObjectURL(url),30000); }
    });
  }

  function readExcerpt(item:Receipt,actor:string,selected?:Set<number>) {
    if (!data || !read || blocked || disabled || choice || !active(actor) || !props.quote) return;
    void run("正在核对原件和收件人…",async (call,valid)=>{
      const raw=await call({op:"fetch",id:item.id,actor,sha256:item.sha256});
      const lines=await transferLines(raw,room,item,actor,data.session);
      if (!valid()) return;
      const current=latest.current;
      if (!transferAccess(current,data).read || current.blocked || !current.room.people.includes(actor) ||
          !current.bots.some(p=>p.id===actor && available(p)) || !current.quote)
        throw new Error("话题或成员状态已变，请刷新收件箱。");
      if (!selected) {preview({item,actor,lines});return;}
      const reason=current.quote(transferDraft(room,item,actor,lines,selected,current.bots.find(p=>p.id===actor)?.name));
      if (reason) tell(reason);
      else preview(undefined);
    });
  }

  if (excerpt && excerptActive) return <TransferQuote {...excerpt}
    room={room} currentName={currentName(excerpt.actor)} busy={busy} notice={notice} take={selection=>readExcerpt(excerpt.item,excerpt.actor,selection)}
    back={()=>{serial.current++;wait("");tell("");preview(undefined);}}/>;

  return <section className="room-paper room-transfers" aria-label="同区文件">
    <div className="room-trace" ref={scroll}>
      <h2 onDoubleClick={back}>同区文件</h2>
      {props.pair && <button type="button" className="org-link" disabled={!!(busy||choice||pending)}
        onClick={props.pair}>传到另一台设备</button>}
      <p className="rt-room"><bdi>{titleOf(room,bots)}</bdi></p>
      <p>原件只存入本机收件箱。入箱、预览和本人取回都不代表成员已读。选段须由你发送后才交给模型。</p>
      <div className="rt-actions">
        <label className="org-upload">{choice ? "换个文件" : "选择文件"}
          <input type="file" aria-label="选择同区文件" accept={accept} disabled={disabled || !allowed}
            onChange={event=>{
              const file=event.currentTarget.files?.[0];
              event.currentTarget.value="";
              if (file) stage({file});
            }}/>
        </label>
        <button type="button" disabled={!!busy} onClick={()=>list(undefined,expanded || undefined)}>刷新收件箱</button>
      </div>
      {archived || data?.archived ? <p>话题已归档，请恢复后刷新收件箱。</p> :
        data && data.session!==connection ? <p>本机连接已变化，请刷新收件箱后核对。</p> :
        responding ? <p>成员正在回复，请等本轮结束后再送件。</p> :
        room.kind==="swarm" && !room.revision ? <p>请先建立蜂群话题。</p> :
        blocked ? <p>请先处理本话题中未完成的发言或分支。</p> :
        data && room.revision!==data.revision ? <p>话题已有变化，请刷新收件箱后核对。</p> :
        !choice && <p>{typesHint}</p>}
      {choice && <div className="rt-stage">
        <strong><bdi>{"file" in choice ? choice.file.name : choice.original.name}</bdi></strong>
        {source && <p>由我从{memberLabel(room,source.actor,source.name,currentName(source.actor))}的收件箱转交原件。</p>}
        {room.kind==="direct" ? <p>收件人　{people[0]?.name || "该成员暂不可用"}</p> :
          <fieldset disabled={disabled || !allowed}>
            <legend>收件成员</legend>
            {people.filter(p=>p.id!==source?.actor).map(person=><label key={person.id}>
              <input type="checkbox" checked={to.includes(person.id)}
                onChange={e=>choosePeople(e.target.checked ? [...to,person.id] : to.filter(id=>id!==person.id))}/>
              <bdi>{memberLabel(room,person.id,person.name)}</bdi>
            </label>)}
          </fieldset>}
        <p>原件可能带有照片位置或其他私密信息，请确认后再发。</p>
        <div className="rt-actions">
          <button type="button" disabled={disabled} onClick={()=>stage()}>取消选择</button>
          <button type="button" className="rt-send" disabled={!canSend || disabled} onClick={send}>
            {source ? "确认转交" : "发送到同区"}
          </button>
        </div>
      </div>}
      {data && <h3>本话题的收件记录</h3>}
      {data && !data.rows.length && <p>还没有同区文件。</p>}
      {data?.rows.map(item=><div className="rt-record" key={item.id}>
        <button type="button" className="rt-title" disabled={!!busy} aria-expanded={expanded===item.id}
          onClick={()=>expand(expanded===item.id ? "" : item.id)}>
          <bdi>{item.name}</bdi>
        </button>
        {expanded===item.id && <div className="rt-detail">
          <p>{when(item.at)}　{item.source ? "我从"+memberLabel(room,item.source.actor,item.source.name,currentName(item.source.actor))+"的收件箱转交" : "我发送的文件"}</p>
          {item.recipients.map(box=><div key={box.actor} className="rt-box">
            <span><bdi>{recipientLabel(room,item,box.actor,currentName(box.actor))}</bdi>　已入箱</span>
            <p>{box.verified ? "本人首次取回并校验　"+when(box.verified) : "本人尚未确认取回"}</p>
            {!active(box.actor) ? <p>原成员暂不可用，不能取回。</p> :
              <div className="rt-actions">
                <button type="button" disabled={disabled || !read}
                  onClick={()=>download(item,box.actor)}>取回并下载</button>
                {props.quote && quotable(item) && <button type="button" disabled={!read || !!blocked || disabled || !!choice}
                  onClick={()=>readExcerpt(item,box.actor)}>查看并引用</button>}
                {people.some(p=>p.id!==box.actor) && <button type="button" disabled={!allowed || disabled || !!choice}
                  onClick={()=>stage({original:item,source:{id:item.id,actor:box.actor,name:box.name}})}>同区转交</button>}
              </div>}
          </div>)}
          <details><summary>核对文件指纹</summary><p>SHA-256</p><code>{item.sha256}</code></details>
        </div>}
      </div>)}
      {data?.next && <button type="button" disabled={!!busy} onClick={()=>list(data.next!)}>更早的文件</button>}
    </div>
    {(busy || notice) && <p role="status">{busy || notice}</p>}
    {pending && !busy && <div className="rt-actions">
      <span>投递待核对，未重发。</span>
      <button type="button" onClick={resolve}>核对回执</button>
    </div>}
    <div className="room-actions"><button type="button" onClick={back}>返回</button></div>
  </section>;
}
