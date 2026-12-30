import {useEffect, useRef, useState, type ReactNode} from "react";
import {stamp, type FundingRow} from "./fundingView";
import {safeCopyText} from "./storage";
import {names, notices, parseQuota, platforms, requirement, type Change, type Platform} from "./subscriptionQuota";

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

function Reader({read,render}:Props) {
  const [source,select]=useState<Platform>();
  const [view,show]=useState<ReturnType<typeof parseQuota>>();
  const [error,warn]=useState("");
  const [busy,wait]=useState<"check"|"read"|"clear">();
  const sequence=useRef(0);
  const active=useRef(false);
  const channel=useRef<BroadcastChannel>(undefined);
  const chosen=source ?? view?.allowed[0] ?? "minimax";
  const reading=view?.readings.find(item=>item.source===chosen);
  const enabled=view?.allowed.includes(chosen);
  const legacy=chosen==="qoder" || chosen==="qoder-cn";

  async function load(change?:Change) {
    if (active.current) return;
    active.current=true;
    const id=++sequence.current;
    warn("");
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
    <label className="statement-person">订阅平台
      <select className="org-field" value={chosen} disabled={!!busy} onChange={e=>select(e.target.value as Platform)}>
        {names.map(key=><option key={key} value={key}>{platforms[key]}</option>)}
      </select>
    </label>
    {busy && <p className="org-hint" role="status">{busy==="read" ? "正在向所选平台查询…" : "正在核对本机记录…"}</p>}
    {error && <p className="org-hint" role="alert">{error}</p>}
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
    {(error || view?.running) && <button type="button" className="org-link" onClick={()=>void load()}>查看本机记录</button>}
  </>;
}

export function SubscriptionQuota(props:Props) {
  const [open,expand]=useState(false);
  return <section className="funding-compare focus-bill" aria-label="查询订阅额度">
    <button type="button" className="org-link" aria-expanded={open} onClick={()=>expand(!open)}>查询订阅额度</button>
    {open && <Reader {...props}/>}
  </section>;
}
