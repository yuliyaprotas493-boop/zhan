import {useLayoutEffect, useRef, useState} from "react";
import {available, titleOf} from "./conversationClient";
import {checkBoard, intakeToken, IntakeError, readIntake, todoText, type IntakeRow} from "./externalIntake";
import type {MuseV9Model} from "./shellModel";
import "./styles/external-intake.css";

type Props={m:MuseV9Model};
const empty={group:"",actor:"",text:""};

function FeishuDraft({m}:Props) {
  const o=m.org, saved=o.feishuDraft;
  const [draft,edit]=useState(saved ?? empty);
  const [hint,tell]=useState("");
  const people=o.bots.filter(available);
  const filled=draft.group.trim() || draft.actor || draft.text.trim();
  const same=saved && saved.group===draft.group && saved.text===draft.text && saved.actor===draft.actor;
  function change(patch:Partial<typeof draft>) {
    edit({...draft,...patch});tell("");
  }
  return <details className="ei-draft">
    <summary>飞书提问草稿</summary>
    <p>绽未连接飞书。群名和回复人只作备忘，不会派活或通知对方。请勿填写密钥。</p>
    <label>飞书群名<input type="text" autoComplete="off" maxLength={80} value={draft.group}
      onChange={e=>change({group:e.target.value})}/></label>
    <label>拟请谁回复<select value={draft.actor} onChange={e=>change({actor:e.target.value})}>
      <option value="">不指定</option>
      {draft.actor && !people.some(p=>p.id===draft.actor) && <option disabled value={draft.actor}>原成员已不可选</option>}
      {people.map(p=><option key={p.id} value={p.id}>{p.name}</option>)}
    </select></label>
    <label>想问什么<textarea rows={3} maxLength={2000} value={draft.text}
      onChange={e=>change({text:e.target.value})}/></label>
    <div className="ei-actions">
      <button type="button" disabled={!filled || same} onClick={()=>{o.setFeishuDraft(draft);tell("");}}>保存草稿</button>
      <button type="button" disabled={!draft.text.trim()} onClick={async()=>{
        try {await navigator.clipboard.writeText(draft.text);tell("已复制提问文字，未发送。");}
        catch {tell("复制失败，请在上方选中文字复制。");}
      }}>只复制提问</button>
      <button type="button" disabled={!saved && !filled} onClick={()=>{
        edit(empty);o.setFeishuDraft(undefined);tell("已清除群名、回复人和草稿。");
      }}>清除设置与草稿</button>
    </div>
    <p role="status">{hint || (same ? (o.encrypted ? "已加密保存在本次会话，刷新可续写。" :
      "当前只在页面中保留，请在离开前复制。") : "只在本次会话保留。请先保存再离开。")}</p>
  </details>;
}

function Preview({row,m}:{row:IntakeRow}&Props) {
  const o=m.org;
  const rooms=o.rooms.filter(r=>!r.archived);
  const [chosen,choose]=useState("");
  const room=rooms.find(r=>r.id===chosen);
  const [hint,tell]=useState("");
  const [busy,wait]=useState(false);
  const latest=useRef(m);
  const request=useRef(0);
  useLayoutEffect(()=>{latest.current=m;});
  useLayoutEffect(()=>()=>{request.current++;},[]);
  const text=todoText(row);
  async function prepare() {
    if (!room || busy || o.busy || row.closed || row.ambiguous) return;
    wait(true);tell("");
    const ticket=++request.current;
    try {
      const token=await intakeToken(room.id,row);
      if (ticket!==request.current) return;
      const board=await o.board({room:room.id,probe:token});
      if (ticket!==request.current) return;
      const app=latest.current,org=app.org;
      const dest=org.rooms.find(r=>r.id===room.id && !r.archived);
      if (!dest || !app.personalSpace || !org.enabled || org.busy)
        throw new IntakeError("话题已变化，请重新选择。");
      const state=checkBoard(dest,token,board,!!org.books[dest.id]?.draft.todo,row.issueId);
      if (state!=="new") {
        tell(state==="open" ? "这个话题已有此待办，没有重复添加。" : "此待办已处理，没有重新添加。");
        return;
      }
      org.put(dest,{todo:{version:dest.boardVersion,token,person:null,text,issueId:row.issueId}});
      org.select(dest);org.setTool(undefined);org.setPanel("todos");app.enterAiBook(app.space);
    } catch (e) {
      if (ticket===request.current) tell(e instanceof IntakeError ? e.message : "暂时无法核对待办，请稍后再试。");
    } finally {if (ticket===request.current) wait(false);}
  }
  return <div className="ei-preview">
    <p>{row.from}{row.at!=null && "　"+new Date(row.at).toLocaleString("zh-CN")}</p>
    {row.text && <bdi>{row.text}</bdi>}
    {row.received && <p>本机收件副本 · 仅记录收到的新工单。未规划、未派发，当前状态请以仓库为准。</p>}
    {row.ambiguous ? <p>工单开关记录的时间缺失或冲突，无法判定先后。请在仓库核实当前状态。</p> :
      row.closed ? <p>这份副本显示工单已关闭，仅供回看。</p> :
      !rooms.length ? <p>请先创建一个话题，再将这条记录记为待办。</p> : <>
      <label>放到哪个话题<select value={room?.id ?? ""} disabled={busy} onChange={e=>{choose(e.target.value);tell("");}}>
        <option value="">选择已有话题</option>
        {rooms.map(r=><option key={r.id} value={r.id}>{titleOf(r,o.bots)}{r.topic && " · "+r.topic}</option>)}
      </select></label>
      {row.text.length+row.from.length+1>1200 && <p>文字较长，待办只取开头并标为节选。</p>}
      <button type="button" disabled={!room || o.busy || busy}
        onClick={()=>void prepare()}>{busy ? "正在核对…" : "填入待办草稿"}</button>
      <p role="status">{hint || "只在选定话题去重，点保存才记入待办，不会派发或发给模型。"}</p>
    </>}
  </div>;
}

export function ExternalIntake({m}:Props) {
  const input=useRef<HTMLInputElement>(null);
  const ticket=useRef(0);
  const [busy,wait]=useState(false);
  const [page,show]=useState<Awaited<ReturnType<typeof readIntake>>>();
  const [index,pick]=useState(0);
  const [error,tell]=useState("");
  useLayoutEffect(()=>()=>{ticket.current++;},[]);
  function clear() {
    ticket.current++;show(undefined);pick(0);tell("");wait(false);
  }
  async function load(file:File) {
    clear();wait(true);
    const id=ticket.current;
    try {
      const next=await readIntake(file);
      if (id===ticket.current) show(next);
    } catch (e) {
      if (id===ticket.current) tell(e instanceof IntakeError ? e.message : "无法读取，请选用 UTF-8 编码的旧版 JSON 副本。");
    } finally {if (id===ticket.current) wait(false);}
  }
  if (!m.personalSpace || !m.org.enabled) return null;
  return <details className="external-intake" onToggle={e=>{
    if (e.target===e.currentTarget && !e.currentTarget.open) clear();
  }}>
    <summary>外部工单与飞书</summary>
    <p>选择获准查看的 GitHub 工单收件摘要或飞书文字消息副本。仅在本机预览，未核验外部身份。</p>
    <div className="ei-actions">
      <input hidden type="file" accept=".json,application/json" aria-label="选择外部工单或飞书副本" ref={input}
        onChange={e=>{const file=e.target.files?.[0];e.target.value="";if (file) void load(file);}}/>
      <button type="button" disabled={busy} onClick={()=>input.current?.click()}>{busy ? "正在读取…" : "选择本机副本"}</button>
      {page && <button type="button" onClick={clear}>清除预览</button>}
    </div>
    {error && <p role="alert">{error}</p>}
    {page && <>
      <p>{page.rows.length} 条可查看{page.merged>0 && "，已合并 "+page.merged+" 条重复消息或工单变动"}
        {page.skipped>0 && "，跳过 "+page.skipped+" 条其它来源或未处理记录"}</p>
      {page.rows.length>1 && <select aria-label="选择要查看的记录" value={index} onChange={e=>pick(Number(e.target.value))}>
        {page.rows.map((r,i)=><option key={r.key} value={i}>{r.from}　{r.text.slice(0,50)}</option>)}
      </select>}
      <Preview key={page.rows[index].key} row={page.rows[index]} m={m}/>
    </>}
    <FeishuDraft m={m}/>
    <details><summary>接入与副本说明</summary>
      <p>每次选一份 JSON，最多 100 条。请勿选择原始通知或配置。关闭本栏会清除预览。</p>
      <p>GitHub 支持旧版已处理摘要和单次拉取工具导出的新收件副本。仓库显示为代号，同一工单按编号合并。此处不会连接 Cloudflare 或向仓库回写。</p>
      <p>飞书只读旧版解析后的提问或文字消息，按消息编号合并。企业应用授权和机器人收发尚未接入。</p>
    </details>
  </details>;
}
