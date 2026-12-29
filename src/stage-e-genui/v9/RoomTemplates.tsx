import { useEffect, useRef, useState } from "react";
import "./styles/roomTemplates.css";

type Props = {
  initial:string;
  back:()=>void;
  insert:(text:string)=>boolean;
  request:(body?:unknown)=>Promise<unknown>;
};
type Item = {id:string; title:string; text:string; revision:number; archived:boolean};
type Fields = Pick<Item,"id"|"title"|"text"|"revision">;

function blank(text=""):Fields {
  return {id:crypto.randomUUID(), title:"", text, revision:0};
}

function read(data:unknown):Item[] {
  const result = data as {version?:number; actionAllowed?:boolean; templates?:Item[]};
  if (result?.version !== 1 || result.actionAllowed !== false || !Array.isArray(result.templates) ||
      !result.templates.every(t => t && typeof t.id === "string" && typeof t.title === "string" &&
        typeof t.text === "string" && Number.isSafeInteger(t.revision) && t.revision > 0 &&
        typeof t.archived === "boolean")) throw new Error("未能核对模板，请重新读取。");
  return result.templates;
}

// Keep values local to this preview. Even repeated fields are substituted only once.
function fill(text:string, values:Map<string,string>) {
  const names = new Set<string>();
  const preview = text.replace(/\{\{([^{}\r\n]+)\}\}/g, (raw, label:string) => {
    const name = label.trim();
    if (name) names.add(name);
    return values.get(name)?.trim() || raw;
  });
  const fields = Array.from(names);
  return {preview, fields, complete:fields.every(name => values.get(name)?.trim())};
}

export function RoomTemplates({initial, back, insert, request}:Props) {
  const [items, list] = useState<Item[]>();
  const [query, search] = useState("");
  const [focus, select] = useState("");
  const [current, show] = useState<Item>();
  const [editor, edit] = useState<Fields|undefined>(() => initial.trim() ? blank(initial) : undefined);
  const [values, setValues] = useState(new Map<string,string>());
  const [busy, wait] = useState(false);
  const [error, warn] = useState("");
  const [notice, tell] = useState("");
  const [leaving, confirmLeave] = useState(false);
  const gesture = useRef<{x:number; y:number}|undefined>(undefined);
  const latest = useRef({request, insert});
  latest.current = {request, insert};
  const serial = useRef(0);

  async function sync(body?:unknown, done?:(rows:Item[])=>void) {
    const ticket = ++serial.current;
    wait(true); warn(""); tell("");
    try {
      const rows = read(await latest.current.request(body));
      if (ticket !== serial.current) return;
      list(rows);
      done?.(rows);
    } catch (err) {
      if (ticket === serial.current) warn(err instanceof Error && /[一-龥]/.test(err.message)
        ? err.message : "还不能确认模板内容，请重新读取。");
    } finally {
      if (ticket === serial.current) wait(false);
    }
  }

  useEffect(() => {
    if (!initial.trim()) void sync();
    return () => {serial.current++;};
  }, []);

  const keyword = query.trim().toLowerCase();
  const matches = items?.filter(t => !keyword || (t.title+"\n"+t.text).toLowerCase().includes(keyword));
  const selected = matches?.find(t => t.id === focus);
  const {fields, preview, complete} = fill(current?.text ?? "", values);
  const length = Array.from(editor?.text ?? preview).length;
  const title = editor?.title.trim() || "";
  const titleLength = Array.from(title).length;
  const dirty = editor && (editor.title !== (current?.title ?? "") ||
    editor.text !== (current?.text ?? (items ? "" : initial)));

  function open(item?:Item) {
    show(item); edit(undefined); setValues(new Map()); warn(""); tell(""); confirmLeave(false);
  }
  function leave() {
    if (busy && (current || editor)) return;
    if (dirty && !leaving) {confirmLeave(true); return;}
    if (editor && items) open(current);
    else if (current) {select(""); open();}
    else back();
  }
  function save() {
    if (!editor) return;
    const {id, text, revision} = editor;
    const body = revision ? {action:"edit",id,title,text,revision} : {action:"create",id,title,text};
    void sync(body, rows => {
      const saved = rows.find(t => t.id === id);
      if (!saved) {warn("未能核对保存结果，请重新读取。"); return;}
      search(""); select(id); open(saved);
      tell(saved.title === title && saved.text === text ? "已保存到当前空间。" : "模板已有新版本，请核对内容。");
    });
  }
  function archive(item:Item) {
    const {id, revision, archived} = item;
    void sync({action:archived ? "restore" : "archive",id,revision}, () => {
      open(); select(""); tell(archived ? "已找回模板。" : "已归档，可在「已归档」中找回。");
    });
  }
  function apply(item:Item) {
    // Check the grant and revision again before moving private text into a draft.
    void sync(undefined, rows => {
      if (!rows.some(t => t.id === item.id && !t.archived && t.revision === item.revision)) {
        warn("模板已更新，请返回列表重新查看。"); return;
      }
      if (!latest.current.insert(preview)) warn("未填入，请先返回检查草稿。原文已保留。");
    });
  }
  function group(archived:boolean) {
    const rows = matches?.filter(t => t.archived === archived);
    if (!rows?.length) return null;
    return <section>
      <h4>{archived ? "已归档" : "可用"}</h4>
      {rows.map(t => <div key={t.id}>
        <button type="button" className="template-row" aria-pressed={focus === t.id} disabled={busy}
          onClick={() => select(t.id)} onDoubleClick={() => open(t)}
          onKeyDown={e => {if (e.key === "Enter") {e.preventDefault(); open(t);}}}>{t.title}</button>
        {t.id === focus && <p className="org-hint template-excerpt">{t.text.trim().split(/[。！？\n]/,1)[0] || t.title}</p>}
      </div>)}
    </section>;
  }

  return <section className="room-paper room-templates" aria-label="任务模板">
    <div className="template-scroll" key={editor ? "edit" : current ? "preview" : "list"}
      onDoubleClick={e => {
        if (current && !editor && !(e.target as Element).closest("input,label")) leave();
      }}
      onTouchStart={e => {
        const point = e.touches[0];
        gesture.current = current && !editor && point && !e.currentTarget.scrollTop &&
          !(e.target as Element).closest("input,label") ? {x:point.clientX,y:point.clientY} : undefined;
      }}
      onTouchEnd={e => {
        const start = gesture.current, end = e.changedTouches[0];
        gesture.current = undefined;
        if (!start || !end) return;
        const dx = end.clientX-start.x, dy = end.clientY-start.y;
        if (dx > Math.max(70,Math.abs(dy)) || dy > Math.max(70,Math.abs(dx))) leave();
      }}>
      <h3>{editor ? editor.revision ? "编辑模板" : "新建模板" : current?.title ?? "任务模板"}</h3>
      {editor ? <>
        <input className="org-field" aria-label="模板标题" placeholder="模板标题" value={editor.title}
          readOnly={busy} onChange={e => {edit({...editor,title:e.target.value}); confirmLeave(false); warn("");}}/>
        <textarea className="room-editor" aria-label="模板正文" placeholder="写下想复用的内容" value={editor.text}
          readOnly={busy} onChange={e => {edit({...editor,text:e.target.value}); confirmLeave(false); warn("");}}/>
        <p className="org-hint">{titleLength > 56 ? "标题最多 56 字。" : length > 1200 ? "正文最多 1200 字，请缩短后再保存。" :
          "可用 {{参数名}} 留出每次要填的内容。"}　{length} / 1200</p>
      </> : current ? <>
        {!current.archived && fields.map(name => <label key={name}>{name}
          <input className="org-field" aria-label={"模板参数 "+name} readOnly={busy} value={values.get(name) ?? ""}
            onChange={e => {setValues(new Map(values).set(name,e.target.value)); warn(""); tell("");}}/>
        </label>)}
        <h4>{current.archived ? "已归档" : "预览"}</h4>
        <p className="template-text">{preview}</p>
        {!current.archived && <p className="org-hint">{length > 1200 ? "超过 1200 字，请先缩短内容。" :
          complete ? "只填入空草稿，不会发送。" : "填好参数后即可放入草稿。"}</p>}
      </> : <>
        <input className="org-field" type="search" aria-label="搜索模板" placeholder="搜索标题或正文"
          value={query} onChange={e => {search(e.target.value); select(""); tell("");}}/>
        {group(false)}{group(true)}
        {items && !matches?.length && <p className="org-hint">{keyword ? "没有匹配的模板。" :
          "还没有模板。可以新建，或从创作和消息中选择文字保存。"}</p>}
      </>}
    </div>
    {leaving ? <p role="alert" className="org-hint">改动还没保存，确定放弃吗？</p> :
      (busy || error || notice) && <p role={error ? "alert" : "status"} className="org-hint">
        {busy ? "正在核对模板…" : error || notice}</p>}
    <div className="room-actions">
      <button type="button" disabled={busy && !!(editor || current)} onClick={leave}>{leaving ? "放弃修改" : "返回"}</button>
      {leaving ? <button type="button" className="btn-primary" onClick={() => confirmLeave(false)}>继续编辑</button> :
        editor ? <button type="button" className="btn-primary" disabled={busy || !title || titleLength > 56 ||
          !editor.text.trim() || length > 1200} onClick={save}>保存模板</button> :
        current ? <>
          {!current.archived && <button type="button" disabled={busy} onClick={() => {edit(current); tell(""); warn("");}}>编辑</button>}
          <button type="button" disabled={busy} onClick={() => archive(current)}>{current.archived ? "找回" : "归档"}</button>
          {!current.archived && <button type="button" className="btn-primary" disabled={busy || !complete || length > 1200}
            onClick={() => apply(current)}>填入草稿</button>}
        </> : <>
          {selected ? <button type="button" disabled={busy} onClick={() => open(selected)}>预览</button> :
            <button type="button" disabled={busy} onClick={() => void sync()}>重新读取</button>}
          <button type="button" className="btn-primary" disabled={busy || !items}
            onClick={() => {edit(blank()); tell(""); warn("");}}>新建模板</button>
        </>}
    </div>
  </section>;
}
