import {useLayoutEffect, useRef, useState} from "react";
import {available, titleOf} from "./conversationClient";
import {checkBoard, draftBlock, feishuCheckHint, feishuStates, intakeToken, IntakeError,
  feishuBindingHint, readFeishuBinding, readFeishuCheck, readIntake, todoText,
  type FeishuBinding, type FeishuCheck, type IntakeRow} from "./externalIntake";
import type {MuseV9Model} from "./shellModel";
import {BindingManager,LocalIssues} from "./LocalInboxes";
import "./styles/external-intake.css";

type Props={m:MuseV9Model};
const empty={group:"",actor:"",text:""};

function FeishuCheckResult({check:c}:{check:FeishuCheck|FeishuBinding}) {
  const binding="status" in c;
  const [now,update]=useState(()=>Date.now());
  const [tag,edit]=useState("");
  const [invalid,reject]=useState(false);
  useLayoutEffect(()=>{
    const deadlines=[c.checkedAt*1000+300001];
    if (binding && c.expiresAt) deadlines.push(c.expiresAt*1000);
    const due=Math.min(...deadlines.filter(t=>t>now));
    if (!Number.isFinite(due) || due-now>300001) return;
    const timer=setTimeout(()=>update(Date.now()),Math.max(1,due-Date.now()));
    return ()=>clearTimeout(timer);
  },[c,now,binding]);
  function recordedTime(at:number) {
    const value=new Date(at*1000);
    return value.toDateString()===new Date(c.checkedAt*1000).toDateString() ?
      value.toLocaleTimeString("zh-CN",{hour12:false}) : when(at*1000);
  }
  const canCompare=!binding || (c.status==="pending" || c.status==="verified") &&
    c.checkedAt*1000<=now && now<=c.checkedAt*1000+300000 && now<(c.expiresAt??0)*1000;
  return <section aria-label={binding?"飞书绑定记录":"飞书自查结果"}>
    {binding ? <>
      <p>{feishuBindingHint(c,now)}</p>
      <p>导出于 {when(c.checkedAt*1000)}。{c.verifiedAt && <>核验于 {recordedTime(c.verifiedAt)}。</>}
        {c.revokedAt ? <>撤销于 {recordedTime(c.revokedAt)}。</> :
          c.expiresAt && <>登记到期于 {recordedTime(c.expiresAt)}。</>}</p>
    </> : <>
      <p>自查于 {when(c.checkedAt*1000)}。{feishuCheckHint(c,now)}</p>
      <p>应用编号 {feishuStates[c.appState]} · 应用密钥 {feishuStates[c.secretState]} · 群编号 {feishuStates[c.chatState]}</p>
    </>}
    {c.chatTag && canCompare && <>
      <label>从可信来源另行取得的群标签
        <input type="text" autoComplete="off" spellCheck={false} value={tag}
          placeholder="只填 12 位标签，不填群编号" onChange={e=>{
            const next=e.currentTarget.value.trim();
            const ok=/^[a-f0-9]{0,12}$/.test(next);
            edit(ok?next:"");reject(!ok);
          }}/>
      </label>
      <p role="status">{invalid ? "请只填 12 位小写十六进制标签。" : tag.length!==12 ?
        "请向群管理员独立核实标签。" :
        tag===c.chatTag ? "群标签与这份"+(binding?"记录":"自查")+"一致，仍须核实实际群和授权。" : "群标签不一致，请先核对目标群。"}</p>
    </>}
    <p>{binding ? "这是未签名的本机记录，无法证明当前权限。选入文件不会启用绑定或发送提醒。" :
      "此文件没有签名，仅反映导出时的配置。自查不绑定企业、不授予权限、不发送消息。"}</p>
  </section>;
}

function FeishuSetup({binding=false,m}:{binding?:boolean}&Props) {
  const [visible,expand]=useState(false);
  const input=useRef<HTMLInputElement>(null);
  const ticket=useRef(0);
  const [check,show]=useState<FeishuCheck|FeishuBinding>();
  const [failed,fail]=useState(false);
  useLayoutEffect(()=>()=>{ticket.current++;},[]);
  function clear() {
    ticket.current++;show(undefined);fail(false);
  }
  async function load(file:File) {
    clear();
    const id=ticket.current;
    try {
      const result=binding ? await readFeishuBinding(file) : await readFeishuCheck(file);
      if (id===ticket.current) show(result);
    } catch {
      if (id===ticket.current) fail(true);
    }
  }
  return <details className="ei-export" onToggle={e=>{
    if (e.target!==e.currentTarget)return;
    expand(e.currentTarget.open);
    if (!e.currentTarget.open) clear();
  }}>
    <summary>{binding?"飞书绑定与撤销":"飞书配置自查"}</summary>
    {binding ? <>
      <p>先自查并核对群标签。这里可管理本机登记，也可选入脱敏记录。联网核验和发送须分别授权。</p>
      {visible&&<BindingManager m={m}/>}
      <details>
        <summary>如何绑定、撤销和核对</summary>
        <p>启动应用时用 <code>--feishu-state</code> 指定提醒工具使用的同一个本人私有目录。需要新登记时，另由安全保管注入 FEISHU_APP_ID 和 FEISHU_CHAT_ID。应用不需要密钥。</p>
        <p>向群管理员核对 12 位群标签，按获准期限填写 1 至 1440 分钟，再点「仅在本机登记」。</p>
        <p>得到企业授权后才能运行联网核验。核验只检查应用和机器人是否在群，不会发送消息。每条提醒仍须单独确认。</p>
        <p>本机撤销立即停止后续核验和提醒。已发请求无法收回，企业权限须由管理员处理。</p>
        <p>在安装包目录查看工具帮助。使用 <code>--binding-status --report</code> 导出一份新记录。</p>
        <pre><code>python3 -IB tools/zhan_feishu_reminder.py --help</code></pre>
      </details>
    </> : <>
    <p>无需先有审批。用随包工具在本机检查提醒配置，工作台只读取你选入的脱敏结果。</p>
    <details>
      <summary>如何生成自查文件</summary>
      <p>请由企业管理员确认自建应用已启用机器人并已加入目标群。通过安全保管向本机工具注入 FEISHU_APP_ID、FEISHU_APP_SECRET 和 FEISHU_CHAT_ID。</p>
      <p>群标签是群编号 UTF-8 字节的 SHA-256 前 12 位小写十六进制。请另向群管理员核实。</p>
      <p>在安装包目录运行下方命令，替换成本人独用目录中的新文件路径。只检查编号格式和密钥是否已注入，不会联网或覆盖文件。</p>
      <pre><code>python3 -IB tools/zhan_feishu_reminder.py --check-config --report /个人目录/feishu-check.json</code></pre>
    </details>
    </>}
    <div className="ei-actions">
      <input ref={input} hidden type="file" accept=".json" onChange={e=>{
        const file=e.currentTarget.files?.[0];e.currentTarget.value="";
        if (file) void load(file);
      }}/>
      <button type="button" onClick={()=>input.current?.click()}>{binding?"选入绑定记录":"选入自查文件"}</button>
      {(check || failed) && <button type="button" onClick={clear}>{binding?"清除绑定预览":"清除自查结果"}</button>}
    </div>
    {failed && <p role="alert">{binding ? "无法读取绑定记录。请只选工具导出的脱敏绑定记录。" :
      "无法读取自查文件。只选随包工具导出的自查结果，请勿选择配置或密钥。"}</p>}
    {check && <FeishuCheckResult key={ticket.current} check={check}/>}
  </details>;
}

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

const when=(at?:number)=>at===undefined ? "时间未记录" : new Date(at).toLocaleString("zh-CN");

function History({row}:{row:IntakeRow}) {
  if (!row.events?.length) return null;
  return <details className="ei-history">
    <summary>旧版处理记录 · {row.events.length} 条</summary>
    {row.received && <p>本机收到新工单　{when(row.receivedAt)}</p>}
    <p>按旧版接收时间列出。工单的当前状态请回仓库核对。</p>
    <ol>{row.events.map((event,i)=><li key={i}>
      {event.kind==="issue" ? "初次登记" : event.kind==="issue_update" ? "工单更新" :
        event.kind==="issue_comment" ? "收到评论" : event.closed ? "已关闭" : "重新打开"}
      <small>{when(event.at)}</small>
    </li>)}</ol>
  </details>;
}

export function TopicTodo({row,m,verify}:{row:IntakeRow;verify?:()=>Promise<void>}&Props) {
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
  const block=draftBlock(row);
  async function prepare() {
    if (!room || busy || o.busy || block) return;
    wait(true);tell("");
    const ticket=++request.current;
    try {
      const token=await intakeToken(room.id,row);
      if (ticket!==request.current) return;
      const board=await o.board({room:room.id,probe:token});
      if (ticket!==request.current) return;
      if (verify) {
        await verify();
        if (ticket!==request.current) return;
      }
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
  return <>
    {block ? <p role="status">{block}</p> :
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
  </>;
}

function Preview({row,m,verify}:{row:IntakeRow;verify?:()=>Promise<void>}&Props) {
  return <div className="ei-preview">
    <p>{row.from}{row.at!=null && "　"+new Date(row.at).toLocaleString("zh-CN")}</p>
    {row.text && <bdi>{row.text}</bdi>}
    {row.received && !row.events && <p>本机收件副本 · 仅记录收到的新工单。未规划、未派发，当前状态请以仓库为准。</p>}
    {row.received && row.events && row.issueId && <p>本机收件与旧版初次登记的工单编号和标识一致。</p>}
    {row.localQueue && <p>此副本来自本机队列，确认只在本机有效，未核实云端收件。</p>}
    {row.received&&(row.confirmation?<p className="ei-confirmations">自本机开始记录后，收到投递 {row.confirmation.deliveries} 次，队列确认 {row.confirmation.confirmed} 次。
      {row.confirmation.confirmed<row.confirmation.deliveries&&<>还有 {row.confirmation.deliveries-row.confirmation.confirmed} 次回执待核。</>}
      {row.confirmation.lastConfirmedAt&&<>最近确认于 {when(row.confirmation.lastConfirmedAt*1000)}。</>}
    </p>:<p>这份副本没有队列确认记录。</p>)}
    <History row={row}/>
    <TopicTodo row={row} m={m} verify={verify}/>
  </div>;
}

export function ExternalIntake({m,initial=false}:Props & {initial?:boolean}) {
  const input=useRef<HTMLInputElement>(null);
  const [open,expand]=useState(initial);
  const ticket=useRef(0);
  const [busy,wait]=useState(false);
  const [page,show]=useState<Awaited<ReturnType<typeof readIntake>>>();
  const [index,pick]=useState(0);
  const [error,tell]=useState("");
  useLayoutEffect(()=>()=>{ticket.current++;},[]);
  function clear() {
    ticket.current++;show(undefined);pick(0);tell("");wait(false);
  }
  async function load(files:File[]) {
    clear();wait(true);
    const id=ticket.current;
    try {
      const next=await readIntake(files);
      if (id===ticket.current) show(next);
    } catch (e) {
      if (id===ticket.current) tell(e instanceof IntakeError ? e.message : "无法读取，请选用 UTF-8 编码的旧版 JSON 副本。");
    } finally {if (id===ticket.current) wait(false);}
  }
  if (!m.personalSpace || !m.org.enabled) return null;
  return <details open={open} className="external-intake" onToggle={e=>{
    if (e.target!==e.currentTarget) return;
    expand(e.currentTarget.open);
    if (!e.currentTarget.open) clear();
  }}>
    <summary>外部工单与飞书</summary>
    {open&&!page&&!busy&&<LocalIssues m={m} render={(row,verify)=>
      <Preview key={row.key} row={row} m={m} verify={verify}/>}/>}
    <p>也可选择获准查看的 GitHub 工单摘要或飞书文字消息。可同时选入工单收件页和旧版处理记录。仅在本机预览，未核验外部身份。</p>
    <div className="ei-actions">
      <input hidden type="file" multiple accept=".json,.jsonl,application/json,application/x-ndjson" aria-label="选择外部工单或飞书副本" ref={input}
        onChange={e=>{const files=Array.from(e.target.files??[]);e.target.value="";if (files.length) void load(files);}}/>
      <button type="button" disabled={busy} onClick={()=>input.current?.click()}>{busy ? "正在读取…" : "选择本机副本"}</button>
      {page && <button type="button" onClick={clear}>清除预览</button>}
    </div>
    {error && <p role="alert">{error}</p>}
    {page && <>
      <p>{page.files} 份副本，{page.rows.length} 条可查看{page.merged>0 && "，已合并 "+page.merged+" 条重复消息或工单变动"}
        {page.skipped>0 && "，跳过 "+page.skipped+" 条其它来源或未处理记录"}</p>
      {page.rows.length>1 && <select aria-label="选择要查看的记录" value={index} onChange={e=>pick(Number(e.target.value))}>
        {page.rows.map((r,i)=><option key={r.key} value={i}>{r.from}　{r.text.slice(0,50)}</option>)}
      </select>}
      <Preview key={page.rows[index].key} row={page.rows[index]} m={m}/>
    </>}
    {open && <><FeishuSetup m={m}/><FeishuSetup m={m} binding/></>}
    <FeishuDraft m={m}/>
    <details><summary>接入与副本说明</summary>
      <p>每批最多 5 份，每份最多 100 条，合计不超过 512 KB。飞书和 GitHub 请分批选择。关闭本栏会清除预览。</p>
      <p>飞书可选旧版机器人已解析的文字提问 JSON，或桥接程序逐行输出的文字消息 JSONL，每行一条。按消息编号合并。没有连接企业或机器人。</p>
      <p>GitHub 可选本机收件副本和旧版已处理摘要。请一并选入初次登记及后续状态页，便于核对关闭和重开。仓库只显示代号。</p>
      <details className="ei-export">
        <summary>从本机收件库导出</summary>
        <p>需要已有的收件库和有效授权策略。请在安装包目录运行，把示例路径换成本人私有目录下的策略文件和全新输出文件。</p>
        <pre><code>python3 -IB tools/zhan_intake_export.py --policy /个人配置/policy.json --output /个人导出/issues-01.json --page 1 --confirmations</code></pre>
        <p>暂停拉取后逐页导出，每页更换输出文件名。此命令只读本机库，不连接 Cloudflare，不确认队列消息，不读取凭据。</p>
        <p>只在上面选择导出的 JSON。请勿选择数据库、配置、密钥、原始回调或队列消息。</p>
      </details>
    </details>
  </details>;
}
