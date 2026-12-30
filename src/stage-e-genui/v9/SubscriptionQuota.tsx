import {useEffect, useRef, useState, type ReactNode} from "react";
import {stamp, type FundingRow} from "./fundingView";
import {safeCopyText} from "./storage";
import {teamReport} from "./qoderTeam";
import {names, notices, parseQuota, platforms, readSeries, requirement, sevenSources, type Change, type Platform} from "./subscriptionQuota";

type Props={read:(body?:unknown)=>Promise<unknown>; render:(rows:FundingRow[])=>ReactNode};

function Guide({source}:{source:Platform}) {
  const [message,tell]=useState("");
  if (source==="zcode") return <p className="org-hint">暂不支持单独查询 ZCode 余额。请在 ZCode 的「设置 → 使用统计」核对。使用 GLM 编程套餐时，可在这里选择对应地区的 GLM。</p>;
  const manual=source!=="qoder" && source!=="qoder-cn";
  const once="python3 -IB tools/zhan_quota_snapshot.py --read-once --prompt-key --provider "+source+' --output "$HOME/zhan-quota-$(date +%s)/quota-live.json"';
  return <details>
    <summary>怎样开启查询</summary>
    {manual && <>
      <p className="org-hint">只查一次也可以。在解压的项目目录打开终端，运行下面的命令，在终端隐藏输入对应地区的套餐密钥。</p>
      <code>{once}</code>
      <button type="button" className="org-link" onClick={async()=>{
        tell(await safeCopyText(once) ? "已复制一次查询命令。" : "请手动复制上方命令。");
      }}>复制一次查询命令</button>
      <p className="org-hint">查询后在下方「接入旧版快照」选择个人主目录下新建的 zhan-quota-时间戳 文件夹里的 quota-live.json。请把数据留在项目包外。</p>
    </>}
    <p className="org-hint">需要{requirement(source)}。请按安装包说明在 Muse 中登记相应的只读连接，不要在这里粘贴密钥或登录信息。</p>
    <p className="org-hint">将所选平台的启动选项加到原启动命令末尾，再打开个人空间。下次省略该选项即可停用。</p>
    <button type="button" className="org-link" onClick={async()=>{
      const ok=await safeCopyText("--quota-provider "+source);
      tell(ok ? "已复制 "+platforms[source]+" 的启动选项。" : "无法复制，请查看安装包中的订阅额度说明。");
    }}>复制启动选项</button>
    {message && <p className="org-hint" role="status">{message}</p>}
  </details>;
}

function Team({render}:Pick<Props,"render">) {
  const file=useRef<HTMLInputElement>(null);
  const [report,show]=useState<Awaited<ReturnType<typeof teamReport>>>();
  const [error,warn]=useState(false);
  const sequence=useRef(0);
  function clear(){sequence.current++;show(undefined);warn(false);}
  async function pick(raw:File) {
    clear();
    const id=sequence.current;
    try {const next=await teamReport(raw);if(sequence.current===id)show(next);}
    catch {if(sequence.current===id)warn(true);}
  }
  return <details onToggle={e=>{if(!e.currentTarget.open)clear();}}>
    <summary>核对 Qoder 组织成员用量</summary>
    <p>仅限有权查看的组织成员配额原件。先在项目包根目录运行转换命令，只在本机选择生成的 qoder-team.json。收起后清除。</p>
    <code>python3 -IB tools/zhan_quota_snapshot.py --input-qoder-team "$HOME/private.json" --output "$HOME/zhan-team-$(date +%s)/qoder-team.json"</code>
    <p className="org-hint">把 private.json 换为单个成员的原件。请勿上传原件、密钥或身份资料。</p>
    <input type="file" ref={file} hidden aria-label="组织用量文件" accept=".json" onChange={e=>{
      const selected=e.currentTarget.files?.[0];e.currentTarget.value="";
      if(selected)void pick(selected);
    }}/>
    <button type="button" className="org-link" onClick={()=>file.current?.click()}>选择组织用量副本</button>
    {error&&<p role="alert">文件格式或合计无法核对，请选择转换出的组织用量副本。</p>}
    {report&&<div role="status">
      <p>组织历史记录 · 积分</p>
      <p>{report.start} 至 {report.end} UTC</p>
      <p>原件没有采集时间，无法证明当前个人余额。</p>
      {report.rows.length?render(report.rows):<p>记录显示当时组织已限制该成员使用服务。</p>}
      <button type="button" className="org-link" onClick={clear}>移除组织用量副本</button>
    </div>}
  </details>;
}

type AreaChoice=Partial<Record<"minimax"|"glm",Platform>>;
type SummaryProps={progress:string;areas:AreaChoice;choose:(areas:AreaChoice)=>void;stopping:boolean;view:ReturnType<typeof parseQuota>;busy:boolean;running:boolean;
  submit:(sources:Platform[])=>void;stop:()=>void;inspect:(source:Platform)=>void};
function Overview({progress,areas,choose,stopping,view,busy,running,submit,stop,inspect}:SummaryProps) {
  const sources=sevenSources(view.allowed,areas);
  const selected=sources.filter(n=>view.allowed.includes(n));
  const [copied,tell]=useState("");
  const cmd="python3 -IB tools/zhan_quota_snapshot.py --read-once "+
    sources.map(n=>"--provider "+n).join(" ")+' --output "$HOME/zhan-quota-$(date +%s)/quota-live.json"';
  return <section aria-label="七项订阅接入情况">
    <p>打开只查看本机记录。MiniMax 和 GLM 各选一区，Qoder 两区分别列出。点平台名称查看接入方法。</p>
    {(["minimax","glm"] as const).map((key,i)=>
      <label key={key} className="statement-person">{key==="minimax"?"MiniMax 地区":"GLM 地区"}
        <select className="org-field" value={sources[i]} disabled={busy} onChange={e=>{
          choose({...areas,[key]:e.target.value as Platform});tell("");
        }}>
          {names.filter(n=>n===key||n.startsWith(key+"-")).map(n=><option key={n} value={n}>{platforms[n]}</option>)}
        </select>
      </label>)}
    <dl>{sources.map(source=>{
      const record=view.readings.find(r=>r.source===source);
      const result=record?.status==="ok"?(record.expiresAt!>Date.now()?
        record.rows.map(r=>r.name+" "+r.value).join("、"):notices.expired):record?(record.status==="unavailable"?"本机没有可用的 Muse 连接器":notices[record.status]):
          source==="zcode"?"请在客户端核对":source===view.running?"查询中":selected.includes(source)?"已开启，尚未查询":"本次未开启";
      return <div key={source}><dt><button type="button" className="org-link" onClick={()=>inspect(source)}
        disabled={busy}>{platforms[source]}</button></dt><dd>{result}</dd></div>;
    })}</dl>
    {!!selected.length&&!view.running&&<>
      <p>依次只读 {selected.map(n=>platforms[n]).join("、")}，每项一次。关闭此面板会停止后续查询。</p>
      {selected.some(n=>n.startsWith("qoder"))&&<p>Qoder 沿用旧接口，平台未确认支持。</p>}
      {running ? <button type="button" className="org-link" disabled={stopping} onClick={stop}>{stopping?"正在等当前项结束":"查完当前项后停止"}</button> :
        <button type="button" className="btn-touch btn-ghost" disabled={busy}
          onClick={()=>submit(selected)}>查询已开启的 {selected.length} 项</button>}
    </>}
    {progress && <p className="org-hint" role="status">{progress}</p>}
    <p>已有 Muse 只读连接器时，可在包根目录运行下方命令。会依次尝试六个查询，ZCode 只登记为待核对。之后用「接入旧版快照」选生成的 quota-live.json。</p>
    <code>{cmd}</code>
    <button className="org-link" type="button" onClick={async()=>tell(await safeCopyText(cmd)?
      "已复制。本次没有查询任何平台。":"请手动复制上方命令。")}>复制七项快照命令</button>
    {copied&&<p role="status">{copied}</p>}
  </section>;
}

function Reader({read,render}:Props) {
  const [summary,overview]=useState(false);
  const [areas,choose]=useState<AreaChoice>({});
  const [progress,report]=useState("");
  const [stopping,mark]=useState(false);
  const stop=useRef(false);
  function halt() {
    if(busy==="series") {stop.current=true;mark(true);}
  }
  const [source,select]=useState<Platform>();
  const [view,show]=useState<ReturnType<typeof parseQuota>>();
  const [error,warn]=useState("");
  const [busy,wait]=useState<"check"|"read"|"clear"|"series">();
  const sequence=useRef(0);
  const active=useRef(false);
  const channel=useRef<BroadcastChannel>(undefined);
  const chosen=source ?? view?.allowed[0] ?? "minimax";
  const reading=view?.readings.find(item=>item.source===chosen);
  const enabled=view?.allowed.includes(chosen);
  const legacy=chosen==="qoder" || chosen==="qoder-cn";

  async function start(sources:Platform[]) {
    if(active.current||!view||view.running)return;
    stop.current=false;
    const id=++sequence.current;
    active.current=true;
    let completed=0;
    const feedback=()=>report(completed===sources.length ? `已核对全部 ${completed} 项接入情况` :
      `正在核对 ${platforms[sources[completed]]}（${completed+1}/${sources.length}）`);
    wait("series");warn("");mark(false);feedback();
    try {
      await readSeries(view,sources,read,()=>!stop.current&&id===sequence.current,next=>{
        if(id===sequence.current){show(next);completed++;feedback();}
      });
      if (id===sequence.current&&completed<sources.length)report(`已停止。本次核对了 ${completed}/${sources.length} 项，余下项目未查询。`);
    } catch {
      if(sequence.current===id) {
        show(undefined);
        report("");warn("核对中断，请查看本机记录。没有自动重发。");
      }
    } finally {
      if(sequence.current===id){
        active.current=false;
        wait(undefined);
        channel.current?.postMessage("changed");
      }
    }
  }
  async function load(change?:Change) {
    if (active.current) return;
    active.current=true;
    const id=++sequence.current;
    warn("");
    if(change)report("");
    wait(change?.action ?? "check");
    show(undefined);
    try {
      const next=parseQuota(await read({op:"quota",...change}),change);
      if (sequence.current!==id) return;
      show(next);
      select(current=>current ?? next.allowed[0] ?? "minimax");
    } catch {
      if (sequence.current===id) warn(change ?
        "未能确认本次结果，请先查看本机记录。不会自动重试。" : "无法核对本机记录，请检查个人空间连接。");
    } finally {
      if (sequence.current===id) {
        wait(undefined);
        active.current=false;
        if (change) channel.current?.postMessage("changed");
      }
    }
  }

  useEffect(()=>{
    const check=()=>{if (document.visibilityState==="visible") void load();};
    // A focus change or another tab can only recheck local state. Never poll a provider.
    try {
      channel.current=new BroadcastChannel("zhan.v9.subscriptionQuota");
      channel.current.onmessage=check;
    } catch { /* The visibility check still works in restricted browsers. */ }
    document.addEventListener("visibilitychange",check);
    window.addEventListener("pageshow",check);
    const start=sequence.current;
    void Promise.resolve().then(()=>{if(sequence.current===start) void load();});
    return ()=>{
      sequence.current++;
      active.current=false;
      document.removeEventListener("visibilitychange",check);
      window.removeEventListener("pageshow",check);
      channel.current?.close();
      channel.current=undefined;
    };
  },[]);
  useEffect(()=>{
    if (!view) return;
    const ends=view.readings.flatMap(item=>item.expiresAt===null ? [] : [item.expiresAt]);
    if (!ends.length) return;
    const timer=window.setTimeout(()=>void load(),Math.max(30,Math.min(...ends)-view.readAt));
    return ()=>window.clearTimeout(timer);
  },[view]);

  const change=(action:Change["action"])=>{
    if (enabled && !busy && !view.running) void load({action,source:chosen,expected:view.revision});
  };
  return <>
    <button type="button" className="org-link" aria-expanded={summary} onClick={()=>{
      if(summary)halt();
      overview(!summary);
    }}>{summary?"返回单项查询":"查看七项订阅"}</button>
    {summary ? view && <Overview view={view} busy={!!busy} running={busy==="series"}
      areas={areas} choose={choose} stopping={stopping} progress={progress}
      submit={sources=>void start(sources)} stop={halt}
      inspect={source=>{select(source);overview(false);}}/> : <>
    <label className="statement-person">订阅平台
      <select className="org-field" value={chosen} disabled={!!busy} onChange={e=>select(e.target.value as Platform)}>
        {names.map(key=><option key={key} value={key}>{platforms[key]}</option>)}
      </select>
    </label>

    {view && <>
      {legacy && <p className="org-hint">沿用旧版的只读接口，平台未公开确认它支持直接查询。也可在 Qoder 客户端查看用量。</p>}
      {view.running ? <p className="org-hint" role="status">另一个窗口正在查询 {platforms[view.running]}，稍后可查看本机记录。</p>
        : !enabled && chosen!=="zcode" && <p className="org-hint">本次未开启 {platforms[chosen]} 查询。可在下方接入旧版快照。</p>}
      {reading && <div role="status">
        <p className="org-hint">查询时间　{stamp(reading.checkedAt)}</p>
        {reading.status==="ok" && reading.expiresAt>Date.now() ? <>
          {render(reading.rows)}
          <p className="org-hint">读数保留至 {stamp(reading.expiresAt)}，关停后清除。</p>
        </> : <p>{notices[reading.status==="ok"?"expired":reading.status]}</p>}
      </div>}
      {enabled && !view.running && <>
        <p className="org-hint">只向 {platforms[chosen]} 查询一次，不调用模型。</p>
        <button className="btn-touch btn-ghost" type="button" onClick={()=>change("read")}>
          {reading ? "刷新平台额度" : "向平台查询一次"}
        </button>
        {reading && <button className="org-link" type="button" onClick={()=>change("clear")}>清除本机读数</button>}
      </>}
      <Guide key={chosen} source={chosen}/>
    </>}
    </>}
    {progress && !summary && (busy==="series"||stopping) && <p className="org-hint" role="status">{progress}</p>}
    {busy && busy!=="series" && <p className="org-hint" role="status">{busy==="read" ? "正在向所选平台查询…" : "正在核对本机记录…"}</p>}
    {error && <p className="org-hint" role="alert">{error}</p>}
    {(error || view?.running) && <button type="button" className="org-link" onClick={()=>void load()}>查看本机记录</button>}
  </>;
}

export function TeamQuota({render}:Pick<Props,"render">) {
  return <section className="funding-compare focus-bill" aria-label="组织额度副本"><Team render={render}/></section>;
}

export function SubscriptionQuota(props:Props) {
  const [open,expand]=useState(false);
  return <section className="funding-compare focus-bill" aria-label="查询订阅额度">
    <button type="button" className="org-link" aria-expanded={open} onClick={()=>expand(!open)}>查询订阅额度</button>
    {open && <Reader {...props}/>}
  </section>;
}
