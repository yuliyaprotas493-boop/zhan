import {useRef, useState} from "react";
import {ConversationError} from "./conversationClient";
import {choices, routeLabels, type Route, depths, engineSummary, historyText, limits, preferences, type Depth, type Field, type Change, type Preferences} from "./memberPreferences";
import type {MembersClient} from "./membersClient";
import "./styles/member-preferences.css";

const labels = {instruction:"常驻指令",note:"私有业务笔记",answerDepth:"回答深度",modelRoute:"模型选择"};
const content = (text:string) => text.trim() ? text : "";

export function MemberPreferences({client,id,changed}:{client:MembersClient;id:string;changed:()=>void}) {
  const [open,expand] = useState(false);
  const [view,show] = useState<Preferences>();
  const [field,choose] = useState<Field>("instruction");
  const [draft,edit] = useState<string>();
  const [busy,wait] = useState(false);
  const [message,tell] = useState("");
  const [review,compare] = useState(false);
  const pending = useRef(false);
  const saved = view?.current[field] ?? "";
  const value = draft ?? saved;
  const dirty = content(value) !== saved;
  const clearing = dirty && !content(value);

  async function load(change?:Change, before?:number) {
    if (pending.current) return;
    pending.current = true;
    wait(true); tell("");
    try {
      const next = await preferences(client,id,change && view ?
        {version:view.stamp,change,requestId:crypto.randomUUID()} : {before});
      if (before && view && next.stamp === view.stamp) {
        show({...next,history:[...view.history,...next.history]});
        return;
      }
      show(next);
      if (change || !dirty || next.current[field] === content(value)) {
        edit(undefined); compare(false);
      } else compare(next.current[field] !== saved);
      if (change && next.current.modelRoute!==view?.current.modelRoute) changed();
      if (change) tell("restore" in change ? "已恢复为新版本，其他内容未改动。" :
        change.field==="modelRoute" ? "后续提问使用"+routeLabels[change.text]+"，已派发的回复保持原设置。" :
        change.field==="answerDepth" ? "回答深度已改为"+depths[next.current.answerDepth]+"。" :
        change.text ? "已保存。" : "已清空，可在变更记录中恢复。");
      else if (dirty) tell(next.current[field] === content(value) ? "最新版本已包含这份内容。" :
        "已读取最新版本，草稿保留在编辑框中。");
      else if (before) tell("记录有更新，已从最新版本显示。");
    } catch (error) {
      if (error instanceof ConversationError && error.denied) {
        edit(undefined); show(undefined); compare(false); tell("个人空间授权已失效。");
      } else {
        tell((error instanceof ConversationError ? error.message : "暂时无法确认结果，请刷新核对。") +
          (dirty ? "草稿仍在，请先刷新档案内容。" : ""));
      }
    } finally {pending.current = false; wait(false);}
  }

  return <section className="member-preferences" aria-label="成员工作偏好">
    <button type="button" className="member-link" aria-expanded={open} disabled={busy} onClick={()=>{
      expand(!open);
      if (!open) void load();
      else if (!dirty) {show(undefined); edit(undefined); tell("");}
    }}>工作偏好与私有笔记</button>
    {open && <>
      {view && <form onSubmit={e=>{
        e.preventDefault();
        if (view.editable && dirty && !busy) void load({field,text:content(value)});
      }}>
        <label className="mp-depth">回答深度
          <select value={view.current.answerDepth} disabled={busy || dirty || !view.editable}
            onChange={e=>void load({field:"answerDepth",text:e.target.value as Depth})}>
            {Object.entries(depths).map(([key,label])=><option key={key} value={key}>{label}</option>)}
          </select>
        </label>
        <small>只调整回答详略，以你当次的要求为准。上下文不足时会略过。</small>
        {view.current.modelRoute!==undefined && <label className="mp-route">这位成员的模型
          <select value={view.current.modelRoute} disabled={busy || dirty || !view.editable}
            onChange={e=>void load({field:"modelRoute",text:e.target.value as Route})}>
            {choices(view).map(key=><option key={key} value={key}>{routeLabels[key]}</option>)}
          </select>
        </label>}
        <small>{engineSummary(view.engine,view.backupUsed)}</small>
        <div className="member-actions" role="group" aria-label="档案内容">
          {(["instruction","note"] as const).map(f=>
            <button type="button" key={f} aria-pressed={field===f} disabled={busy || dirty}
              onClick={()=>{choose(f); edit(undefined); tell("");}}>{labels[f]}</button>)}
        </div>
        <p>{field==="instruction" ? "这位成员本机回复时可参考你的工作偏好，空间不足时会略过。指令不能改变身份或权限。" :
          "只在本机个人空间查阅，不会交给模型。清空后仍保留历史版本。"}</p>
        {review && <><h3>最新保存的内容</h3><p className="mp-text">{saved || "已清空"}</p></>}
        <textarea aria-label={labels[field]} value={value} rows={field==="instruction" ? 3 : 6}
          disabled={busy} readOnly={!view.editable} autoComplete="off" spellCheck={false}
          onChange={e=>{edit(e.target.value); tell("");}}/>
        <small>{Array.from(value).length} / {limits[field]} 字</small>
        {!view.editable ? <p>该成员已停用，目前仅供查阅。</p> : dirty && <>
          {clearing && <p>保存后将清空{labels[field]}，可以从历史版本恢复。</p>}
          <div className="member-actions">
            <button type="submit" disabled={busy || Array.from(value).length>limits[field]}>
              {clearing ? "确认清空" : review ? "将草稿保存为新版本" : "保存"}</button>
            <button type="button" disabled={busy}
              onClick={()=>{edit(undefined); compare(false); tell("");}}>撤销编辑</button>
          </div>
        </>}
      </form>}
      {(message || busy) && <p role="status">{busy ? "正在核对档案…" : message}</p>}
      <button type="button" className="member-link" disabled={busy} onClick={()=>void load()}>刷新档案内容</button>
      {!!view?.history.length && <details>
        <summary>记忆变更记录</summary>
        {view.history.map(row=><details key={row.revision} className="member-event">
          <summary>第 {row.revision} 版　我{row.source ? "恢复了" : row.text ? "编辑了" : "清空了"}{labels[row.field]}</summary>
          <small>{new Date(row.at).toLocaleString("zh-CN",{hour12:false})}{row.source && "　取自第 "+row.source+" 版"}</small>
          <h3>修改前</h3><p className="mp-text">{historyText(row.field,row.previous)}</p>
          <h3>修改后</h3><p className="mp-text">{historyText(row.field,row.text)}</p>
          {view.editable && row.text !== view.current[row.field] &&
            <button type="button" className="member-link" disabled={busy || dirty} onClick={()=>{
              if (row.field!=="answerDepth" && row.field!=="modelRoute") choose(row.field);
              void load({restore:row.revision});
            }}>将{labels[row.field]}恢复到第 {row.revision} 版</button>}
        </details>)}
        {view.next && <button type="button" className="member-link" disabled={busy}
          onClick={()=>void load(undefined,view.next!)}>更早记录</button>}
      </details>}
    </>}
  </section>;
}
