import {useEffect,useMemo,useRef,useState} from "react";
import type {MuseV9Model} from "./shellModel";
import {CrewPair} from "./CrewPair";
import type {ReadCrew} from "./crew_pair";
import {addCrewFiles,crewCounts,crewQuestion,crewQuestions,crewReply,type CrewEntry,type CrewSelection} from "./crew_results.ts";

function ReplyCheck({row}:{row:CrewEntry}) {
  const input=useRef<HTMLInputElement>(null);
  const version=useRef(0);
  const [busy,wait]=useState(false);
  const [status,tell]=useState("");
  useEffect(()=>()=>{version.current++;},[]);
  async function compare(file:File) {
    const seq=++version.current;
    wait(true);tell("");
    try {
      const same=await crewReply(row,file);
      if (seq===version.current) tell(same ? "回复原文摘要一致。" : "与此条回复不符，请核对空格和换行。");
    } catch {
      if (seq===version.current) tell("无法核对，请选择 4 MiB 内的非空文本。");
    } finally {if (seq===version.current) wait(false);}
  }
  return <>
    <input hidden type="file" ref={input} accept=".txt,text/plain" aria-label="选择回复文本" onChange={e=>{
      const file=e.currentTarget.files?.[0];
      e.currentTarget.value="";
      if (file) void compare(file);
    }}/>
    <button type="button" className="org-link" disabled={busy} onClick={()=>input.current?.click()}>
      用回复原文核对
    </button>
    {(busy || status) && <p role="status">{busy?"正在核对回复…":status}</p>}
  </>;
}

function Entries({rows}:{rows:CrewEntry[]}) {
  const [member,choose]=useState("");
  const [limit,more]=useState(10);
  const {members,answered,replies,failed,missing,uncertain}=crewCounts(rows);
  const filtered=member ? rows.filter(r=>r.member===member) : rows;
  return <>
    <p>同一提问有 {members.length} 个成员，{answered} 个成员有回复。</p>
    <p>有回复 {replies} 条 · 未回复 {failed} 条 · 缺原件 {missing} 条 · 待核对 {uncertain} 条</p>
    {members.length>1 && <select className="org-field" aria-label="按 CrewVela 成员筛选" value={member}
      onChange={event=>{choose(event.target.value);more(10);}}>
      <option value="">全部成员</option>
      {members.map(name=><option key={name}>{name}</option>)}
    </select>}
    {filtered.some(r=>r.method.startsWith("交接")) && <p>按每步的提问分别核对，无法据此认定交接已完成。</p>}
    {filtered.some(r=>r.method==="队列问答") && <p>队列有回复不代表已经送达。</p>}
    {filtered.some(r=>r.answer) && <p>核对回复时请选择与保存内容完全相同的 UTF-8 文本，含空格与换行。</p>}
    <ul>{filtered.slice(0,limit).map(row=><li key={row.key}>
      <div><bdi>{row.member}</bdi><span>{row.status}</span></div>
      <p>{row.method}{row.local?" · 本机模型":""}{row.status==="未回复" && !row.sent?" · 未发出":""}
        {" · "}{new Date(row.at).toLocaleString("zh-CN",{hour12:false})}</p>
      {row.answer && <>
        <p>回复 SHA-256　<code>{row.answer}</code></p>
        <ReplyCheck row={row}/>
      </>}
    </li>)}</ul>
    {filtered.length>limit && <button type="button" className="org-link" onClick={()=>more(limit+20)}>查看更多记录</button>}
  </>;
}

export function CrewResults({read,owner}:{read?:ReadCrew;owner?:MuseV9Model}) {
  return <>{read && <CrewPair read={read} owner={owner}/>}<ArchiveResults/></>;
}

function ArchiveResults() {
  const [selection,set]=useState<CrewSelection>();
  const [chosen,select]=useState("");
  const [busy,wait]=useState(false);
  const [note,tell]=useState("");
  const input=useRef<HTMLInputElement>(null),original=useRef<HTMLInputElement>(null);
  const seq=useRef(0);
  const data=useMemo(()=>selection && crewQuestions(selection),[selection]);
  const questions=Array.from(data?.questions.keys()??[]);
  const current=chosen || questions[0];
  const entries=data?.questions.get(current);
  function clear() {
    seq.current++;
    set(undefined);select("");tell("");wait(false);
  }
  useEffect(()=>()=>{seq.current++;},[]);
  async function read(files:File[],question=false) {
    if (!files.length || busy) return;
    const id=++seq.current;
    tell("");wait(true);
    try {
      if (question) {
        const hash=await crewQuestion(files[0]);
        if (id!==seq.current) return;
        select(hash);
        tell(questions.includes(hash)?"提问原件摘要一致。":"没有与该原件一致的提问，请核对空格和换行。");
      } else {
        const next=await addCrewFiles(selection,files,()=>id===seq.current);
        if (id!==seq.current) return;
        set(next);
        select("");
      }
    } catch {
      if (id!==seq.current) return;
      if (!question) set(undefined);
      select(question?"unknown":"");
      tell(question?"无法核对，请选择 4 MiB 内的非空原件。":"本次记录已清除。请检查原文件名、内容格式与大小。");
    } finally {if (id===seq.current) wait(false);}
  }
  return <details className="cd-connections" onToggle={event=>{
    if (event.target===event.currentTarget && !event.currentTarget.open) clear();
  }}>
    <summary>CrewVela 原件核对{selection && <span>{questions.length} 个提问</span>}</summary>
    <p>选择 messages.jsonl 和 results 里的对应 JSON 文件，可分批加入。最多 1,024 条，合计 4 MiB。</p>
    <p>可核对单问、群答、交接、模板和队列问答。只在此页处理，不上传正文，不计费。收起即清除。</p>
    <input hidden multiple ref={input} type="file" accept=".jsonl,.json" aria-label="选择会话日志或结果文件"
      onChange={event=>{const files=Array.from(event.currentTarget.files??[]);event.currentTarget.value="";void read(files);}}/>
    <input hidden ref={original} type="file" accept=".txt" aria-label="选择提问文本"
      onChange={event=>{const files=Array.from(event.currentTarget.files??[]);event.currentTarget.value="";void read(files,true);}}/>
    <div className="rc-actions">
      <button type="button" className="org-link" disabled={busy} onClick={()=>input.current?.click()}>
        {selection?"继续加入原件":"选择会话原件"}
      </button>
      {(selection || busy) && <button type="button" className="org-link" onClick={clear}>清除本次核对</button>}
    </div>
    {(busy || note) && <p role="status">{busy?"正在核对原件…":note}</p>}
    {!busy && selection && data && <>
      {!!selection.duplicate && <p>已忽略 {selection.duplicate} 条重复记录。</p>}
      {!!selection.excluded && <p>已略过 {selection.excluded} 条其他类型记录。</p>}
      {!!data.conflicts && <p role="alert">{data.conflicts} 个记录号对应不同内容，已从核对结果中排除。</p>}
      {!!questions.length && <>
        <p>仅认日志和结果文件一致的回复。同文不代表同一次群答，也无法据此核实签名或当前线路。</p>
        {(questions.length>1 || !entries) && <select className="org-field" aria-label="按提问摘要筛选" value={entries?current:""}
          onChange={event=>{select(event.target.value);tell("");}}>
          {!entries && <option value="" disabled>选择提问</option>}
          {questions.map((hash,i)=><option key={hash} value={hash}>提问 {i+1} · {hash.slice(0,12)}</option>)}
        </select>}
        {entries && <p>提问 SHA-256　<code>{current}</code></p>}
        <button type="button" className="org-link" onClick={()=>original.current?.click()}>用提问原文定位</button>
        {entries && <Entries key={current+selection.bytes} rows={entries}/>}
      </>}
    </>}
  </details>;
}
