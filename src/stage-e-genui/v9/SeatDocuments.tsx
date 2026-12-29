import {useRef,useState} from "react";
import {ConversationError,type Room} from "./conversationClient";
import type {Member} from "./membersClient";
import {exportOriginal,filenames,importOriginal,parsePage,size,type DocumentRef,type Filename,type Page} from "./seatDocuments";
import "./styles/seat-documents.css";

type Props={room:Room;bots:Member[];read:(body?:unknown)=>Promise<unknown>;select:(doc:DocumentRef)=>void};
type Query={before?:number;revision?:number;change?:{restore:number}|{field:Filename;text:string}};
const reason = (e:unknown) => e instanceof Error && /[一-龥]/.test(e.message) ? e.message : "暂时无法核对，请刷新资料。";

export function SeatDocuments({room,bots,read,select}:Props) {
  const [open,expand]=useState(false);
  const [actor,choose]=useState(room.people[0]);
  const [name,changeName]=useState<Filename>("MEMORY.md");
  const [page,show]=useState<Page>();
  const [draft,edit]=useState<string>();
  const [busy,wait]=useState(false);
  const [notice,tell]=useState("");
  const [review,compare]=useState(false);
  const file=useRef<HTMLInputElement>(null);
  const selected=page?.shown;
  const saved=selected?.text??"";
  const text=draft??saved;
  const dirty=text!==saved;
  const old=!!selected && selected.revision!==page?.latest;
  const editable=page?.editable && !room.archived;

  async function load(query:Query={},mid=actor,document=name) {
    if (busy) return;
    wait(true); tell("");
    const scope={room:room.id,actor:mid,document};
    const switched=actor!==mid || name!==document;
    if (switched) {choose(mid);changeName(document);show(undefined);edit(undefined);compare(false);}
    try {
      const raw=await read({...scope,...query,...(query.change && {version:page?.stamp,requestId:crypto.randomUUID()})});
      const p=parsePage(raw,scope);
      if (query.before && page && page.stamp===p.stamp) {
        show({...page,history:[...page.history,...p.history],next:p.next,editable:p.editable});
        return;
      }
      show(p);
      if (dirty && !switched && !query.change && text!==p.shown?.text) {
        compare(true); tell("已读到最新版本，编辑框里保留了你的草稿。");
      } else {
        edit(undefined);compare(false);
        if (query.change) tell("restore" in query.change ? "已恢复为新版本。" : "已保存，仅在你选用时才会带入。");
      }
    } catch (e) {
      if (e instanceof ConversationError && e.denied) {show(undefined);edit(undefined);compare(false);}
      tell(reason(e));
    } finally {wait(false);}
  }

  async function pick(f:File) {
    wait(true);tell("");
    try {edit(await importOriginal(f,name));tell("已读入原件，核对话题、成员和内容后再保存。");}
    catch(e) {tell(reason(e));}
    finally {wait(false);}
  }

  if (room.kind==="direct" || !room.people.length) return null;
  return <section className="seat-documents" aria-label="席位资料">
    <button type="button" className="org-link" aria-expanded={open} disabled={busy}
      onClick={()=>{expand(!open);if(!open) void load();else if(!dirty) show(undefined);}}>席位记忆与风格</button>
    {open && <>
      <div className="sd-fields">
        <select value={actor} aria-label="资料所属成员" disabled={busy||dirty}
          onChange={e=>void load({},e.target.value)}>
          {room.people.map((id,i)=><option key={id} value={id}>{bots.find(b=>b.id===id)?.name || "成员 "+(i+1)}</option>)}
        </select>
        <select value={name} aria-label="资料类型" disabled={busy||dirty}
          onChange={e=>void load({},actor,e.target.value as Filename)}>
          {filenames.map(f=><option key={f}>{f}</option>)}
        </select>
      </div>
      <p className="org-hint">{name==="MEMORY.md"?"本话题中这位成员的业务记忆。":"本话题中这位成员的表达风格，不能改变身份和权限。"}
        可从旧版导入同名 UTF-8 原件，最多 64 KB。</p>
      {page && <>
        {selected && <small>第 {selected.revision} 版　{new Date(selected.at).toLocaleString("zh-CN")}{old && "　历史版本"}</small>}
        {review && <details><summary>对照最新保存的原文</summary><pre>{saved || "空白"}</pre></details>}
        <textarea aria-label={name+" 原文"} rows={6} value={text} readOnly={!editable||old}
          disabled={busy} spellCheck={false} autoComplete="off" onChange={e=>{edit(e.target.value);tell("");}}/>
        {!editable && <p className="org-hint">成员已停用或话题已归档，只能查阅。</p>}
        <div className="member-actions">
          {!old && editable && !dirty && <>
            <input hidden type="file" accept=".md" ref={file} onChange={e=>{
              const f=e.target.files?.[0]; e.target.value=""; if(f) void pick(f);
            }}/>
            <button type="button" disabled={busy} onClick={()=>file.current?.click()}>导入原件</button>
          </>}
          {dirty ? <>
            {editable && <button type="button" disabled={busy||size(text)>65536}
              onClick={()=>void load({change:{field:name,text}})}>{!text?"确认清空":review?"保存为新版本":"保存资料"}</button>}
            <button type="button" disabled={busy} onClick={()=>{edit(undefined);tell("");compare(false);}}>撤销编辑</button>
          </> : selected && <>
            <button type="button" disabled={busy} onClick={()=>exportOriginal(name,saved)}>导出原件</button>
            {old && editable && <button type="button" disabled={busy}
              onClick={()=>void load({change:{restore:selected.revision}})}>恢复为新版本</button>}
          </>}
        </div>
        {size(text)>65536 && <p className="org-hint">已超过 64 KB，无法保存。</p>}
        {editable && selected && !dirty && !!saved.trim() && (size(saved)>page.limit ?
          <p className="org-hint">这份资料较长，可保存和导出。单次引用最多约 400 个汉字。</p> : <>
            <p className="org-hint">只供本次单独点名时参考。群内可见的回复可能提及原文。</p>
            <button className="org-link" type="button" disabled={busy}
              onClick={()=>select({actor,document:name,seal:selected.seal,revision:selected.revision})}>仅本次提问使用第 {selected.revision} 版</button>
          </>)}
      </>}
      {(notice||busy) && <p className="org-hint" role="status">{busy?"正在核对资料…":notice}</p>}
      <button type="button" className="org-link" disabled={busy} onClick={()=>void load()}>{old?"回到最新版":"刷新资料"}</button>
      {!!page?.history.length && <details><summary>变更记录</summary>
        {page.history.map(h=><button type="button" key={h.revision} className="sd-history" disabled={busy||dirty}
          onClick={()=>void load({revision:h.revision})}>第 {h.revision} 版　我{h.source?"从第 "+h.source+" 版恢复":"保存"}
          <small>{new Date(h.at).toLocaleString("zh-CN")}</small></button>)}
        {page.next && <button className="org-link" type="button" disabled={busy||dirty}
          onClick={()=>void load({before:page.next!})}>更早记录</button>}
      </details>}
    </>}
  </section>;
}
