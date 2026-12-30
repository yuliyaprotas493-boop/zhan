import {useEffect,useRef,useState,type ReactNode} from "react";
import {currentBinding,currentIssues,type BindingDesk,type InboxPage,type IntakeRow} from "./externalIntake";
import type {MuseV9Model} from "./shellModel";

type Props={m:MuseV9Model};
type Change={action:"revoke"}|{action:"prepare";minutes:number;chatTag:string};
const stamp=(seconds:number)=>new Date(seconds*1000).toLocaleString("zh-CN",{hour12:false});
const bindingStates={
  unbound:"还没有本机登记。",
  pending:"已登记，尚未联网核验机器人是否在群。不能发送提醒。",
  verified:"此前已核验机器人在群。发送消息还需另行授权。",
  expired:"登记已过期。请重新核对群和期限。",
  revoked:"本机已撤销。企业后台的授权请另行核对。"
};

// Reading the selected journal and changing local registration are separate
// from verifying the bot online. No enterprise secret enters a browser request.
export function BindingManager({m}:Props) {
  const [data,show]=useState<BindingDesk>();
  const [tag,input]=useState("");
  const [minutes,setMinutes]=useState("");
  const [busy,wait]=useState(false);
  const [error,warn]=useState("");
  const sequence=useRef(0);
  const active=useRef(false);
  const record=data?.record;
  const locked=record?.status==="pending"||record?.status==="verified";
  const valid=!!data?.target&&tag===data.target.chatTag&&/^[1-9][0-9]{0,3}$/.test(minutes)&&Number(minutes)<=1440;
  const until=record&&Math.min((record.checkedAt+300)*1000,locked&&record.expiresAt?record.expiresAt*1000:Infinity);
  function forget() {
    sequence.current++;show(undefined);input("");setMinutes("");
    active.current=false;wait(false);
  }
  useEffect(()=>{
    if(!until)return;
    const check=()=>{
      if(Date.now()<until||active.current)return;
      forget();warn("记录已到核对期限，请重新查看本机登记。");
    };
    const timer=window.setTimeout(check,Math.max(5,until-Date.now()+1));
    document.addEventListener("visibilitychange",check);
    return ()=>{window.clearTimeout(timer);document.removeEventListener("visibilitychange",check);};
  },[until]);
  useEffect(()=>()=>{sequence.current++;},[]);
  async function load(change?:Change) {
    if(active.current)return;
    const id=++sequence.current;
    active.current=true;
    wait(true);warn("");
    try {
      const next=currentBinding(await m.org.feishu({op:"feishu",...(change&&{expected:data!.revision,...change})}));
      if(id!==sequence.current)return;
      if(change&&(!next.record||next.revision===data!.revision||(
        change.action==="prepare"?
          next.record.status!=="pending"||next.record.chatTag!==change.chatTag||
          next.record.expiresAt!==next.record.preparedAt!+change.minutes*60:
          next.record.status!=="revoked"||next.record.chatTag!==record?.chatTag)))throw Error();
      input("");setMinutes("");show(next);
    } catch {
      if(id===sequence.current) {
        show(undefined);input("");setMinutes("");
        warn(change?"登记状态可能已变。请重新查看，未自动重试。":"读不到本机登记，请核对目录、权限或其他终端的占用情况。");
      }
    } finally {
      if(id===sequence.current){active.current=false;wait(false);}
    }
  }
  return <section aria-label="管理本机飞书登记">
    <div className="ei-actions">
      <button type="button" disabled={busy} onClick={()=>void load()}>{data?"刷新本机登记":"查看本机登记"}</button>
      {data&&<button type="button" disabled={busy} onClick={forget}>收起本机记录</button>}
    </div>
    {busy&&<p role="status">正在核对本机记录…</p>}
    {error&&<p role="alert">{error}</p>}
    {data&&!record&&<p>尚未指定登记目录。请用 <code>--feishu-state</code> 加本人私有目录的绝对路径启动个人空间。</p>}
    {record&&<>
      <p role="status">{bindingStates[record.status]}</p>
      {record.chatTag&&<p>登记群标签 {record.chatTag}　{record.revokedAt?"撤销于 "+stamp(record.revokedAt):"期限至 "+stamp(record.expiresAt!)}</p>}
      {locked ? <>
        <p>撤销后停止这份登记的后续核验与发送。已发出的请求无法收回。</p>
        <button disabled={busy} type="button" onClick={()=>void load({action:"revoke"})}>撤销这份本机登记</button>
      </> : data?.target ? <>
        <p>已预选应用，标签 {data.target.appTag}。请向群管理员单独核对目标群标签。</p>
        <label>目标群标签
          <input autoComplete="off" type="text" spellCheck={false} value={tag} disabled={busy}
            placeholder="12 位小写标签，请勿填写群编号" onChange={e=>{
              const v=e.target.value.trim();
              input(/^[0-9a-f]{0,12}$/.test(v)?v:"");
            }}/>
        </label>
        {tag.length===12&&tag!==data.target.chatTag&&<p role="alert">与预选群不一致，未登记。</p>}
        <label>本次登记时长（分钟）
          <input type="text" inputMode="numeric" autoComplete="off" value={minutes} placeholder="1 至 1440" disabled={busy}
            onChange={e=>setMinutes(e.target.value)}/>
        </label>
        <button type="button" disabled={busy||!valid} onClick={()=>void load({action:"prepare",chatTag:tag,minutes:Number(minutes)})}>
          仅在本机登记</button>
      </> : <p>未指定应用和群。可用本机终端预选，两项编号留在终端，切勿在此填写密钥。</p>}
    </>}
  </section>;
}

type Ready=(row:IntakeRow,verify:()=>Promise<void>)=>ReactNode;
export function LocalIssues({m,render}:{render:Ready}&Props) {
  const [data,show]=useState<InboxPage>();
  const [index,pick]=useState(0);
  const [busy,wait]=useState(false);
  const [error,tell]=useState("");
  const generation=useRef(0);
  function clear() {generation.current++;show(undefined);pick(0);tell("");wait(false);}
  function expired() {clear();tell("读取授权、收件库或内容有变化。新增工单请重读第一页。策略有变更或重新授权后，请用有效策略重新打开个人空间。");}
  const until=data?.validUntil;
  useEffect(()=>{
    if(!until)return;
    const check=()=>{if(Date.now()>=until)expired();};
    const timer=window.setTimeout(check,Math.max(10,until-Date.now()+1));
    document.addEventListener("visibilitychange",check);
    return ()=>{window.clearTimeout(timer);document.removeEventListener("visibilitychange",check);};
  },[until]);
  useEffect(()=>()=>{generation.current++;},[]);
  async function load(page=1,revision?:string) {
    if(busy)return;
    clear();wait(true);
    const id=generation.current;
    try {
      const next=await currentIssues(await m.org.issues({op:"issues",page,revision}),page,revision);
      if(id===generation.current)show(next);
    } catch {
      if(id===generation.current)tell("未读到本机收件。收件库正被占用时，稍后重读第一页。策略已换、已过期或曾撤权时，需用有效策略重新打开个人空间。");
    } finally {if(id===generation.current)wait(false);}
  }
  async function verify() {
    if(!data?.revision||!until)throw Error();
    const id=generation.current;
    const {page,revision}=data;
    try {
      if(Date.now()>=until)throw Error();
      const next=await currentIssues(await m.org.issues({op:"issues",page,revision}),page,revision);
      if(id!==generation.current||Date.now()>=until||
        JSON.stringify(next.rows[index])!==JSON.stringify(data.rows[index]))throw Error();
    } catch {
      if(id===generation.current)expired();
      throw Error();
    }
  }
  return <section aria-label="直读本机工单">
    <div className="ei-actions">
      <button type="button" disabled={busy} onClick={()=>void load()}>{data?"重新读取第一页":"查看本机工单收件库"}</button>
      {data&&<button type="button" onClick={clear}>收起本机工单</button>}
    </div>
    {busy&&<p role="status">正在读取本机收件库…</p>}
    {error&&<p role="alert">{error}</p>}
    {data&&(!data.revision?<p>还没有连接收件库。启动时可用 <code>--issue-policy</code> 指定策略文件，或在下面选择已导出的副本。</p>:
      !data.rows.length?<p>已连接本机收件库，尚无工单。</p>:<>
        <p>第 {data.page} 页 · {data.rows.length} 条。本次只读收件库，未连接 GitHub 或 Cloudflare。</p>
        {data.rows.length>1&&<select value={index} aria-label="查看已收工单" onChange={e=>pick(Number(e.target.value))}>
          {data.rows.map((r,i)=><option key={r.key} value={i}>{r.from}　{r.text.slice(0,50)}</option>)}
        </select>}
        {render(data.rows[index],verify)}
        <div className="ei-actions">
          {data.page>1&&<button type="button" disabled={busy} onClick={()=>void load(data.page-1,data.revision!)}>上一页工单</button>}
          {data.more&&<button type="button" disabled={busy} onClick={()=>void load(data.page+1,data.revision!)}>下一页工单</button>}
        </div>
      </>)}
  </section>;
}
