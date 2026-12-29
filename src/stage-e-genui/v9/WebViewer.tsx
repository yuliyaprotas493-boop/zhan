import {useLayoutEffect,useRef,useState} from "react";
import {safeCopyText} from "./storage";
import {findText,grant,maxTabs,publicAddress,readLocal,remaining,restrictedFrame,type Grant,type LocalPage} from "./webViewer";
import "./styles/web-viewer.css";

type Tab={id:number;title:string};
type Source=File|URL;
type Props={id:number;active:boolean;rename:(name:string)=>void};

function Page({id,active,rename}:Props) {
  const pane=useRef<HTMLDivElement>(null);
  const input=useRef<HTMLInputElement>(null);
  const permit=useRef<Grant|undefined>(undefined);
  const generation=useRef(0);
  const match=useRef<Range|undefined>(undefined);
  const [source,set]=useState<Source>();
  const [page,show]=useState<LocalPage>();
  const [notice,tell]=useState("");
  const [address,edit]=useState("");
  const [query,search]=useState("");
  const [busy,wait]=useState(false);
  const [seconds,count]=useState(0);
  const remote=source instanceof URL;
  function revoke() {permit.current=undefined;count(0);}
  function permitted() {return active && !document.hidden && remaining(permit.current,id)>0;}
  function stop() {
    ++generation.current;
    revoke();wait(false);show(undefined);match.current=undefined;
    pane.current?.replaceChildren();
    tell("已停止。需要再次打开时请点刷新。");
  }
  useLayoutEffect(()=>{
    if (!active) {revoke();if (busy) stop();return;}
    const hide=()=>{if(document.hidden) revoke();};
    window.addEventListener("blur",revoke);
    document.addEventListener("visibilitychange",hide);
    return ()=>{
      window.removeEventListener("blur",revoke);
      document.removeEventListener("visibilitychange",hide);
    };
  },[active,busy]);
  useLayoutEffect(()=>()=>{++generation.current; permit.current=undefined;},[]);
  const allowed=seconds>0;
  useLayoutEffect(()=>{
    if (page) for (const b of page.body.querySelectorAll("button"))
      b.disabled=!allowed || !page.targets.has(b.dataset.anchor??"");
    if (!allowed) return;
    const timer=setInterval(()=>count(remaining(permit.current,id)),250);
    return ()=>clearInterval(timer);
  },[allowed,id,page]);
  useLayoutEffect(()=>{
    if (!busy || !remote) return;
    const timer=setTimeout(()=>{stop();tell("载入超时，已停止。站点可能不允许受限嵌入。");},20000);
    return ()=>clearTimeout(timer);
  },[busy,remote]);

  async function open(value:Source) {
    if (!active || !pane.current) return;
    const host=pane.current;
    const token=++generation.current;
    revoke();tell("");search("");match.current=undefined;show(undefined);wait(true);
    host.replaceChildren();host.scrollTop=0;
    set(value);
    if (value instanceof URL) {
      rename(value.hostname);edit(value.href);
      const frame=restrictedFrame(value);
      if (!frame) {wait(false);tell("此浏览器不支持无凭据隔离或嵌入策略，未请求网页。");return;}
      frame.onload=()=>{if(token===generation.current) wait(false);};
      frame.onerror=()=>{if(token===generation.current) {stop();tell("网页无法嵌入，已停止。");}};
      host.append(frame);
    } else {
      edit("");rename(value.name);
      try {
        const local=await readLocal(value);
        if (token!==generation.current) return;
        rename(local.title);show(local);host.append(local.body);
      } catch(e) {
        if (token===generation.current)
          tell(e instanceof Error && /^[\u4e00-\u9fa5]/.test(e.message) ? e.message : "不能读取文件，请重新选择 UTF-8 静态网页或文本。");
      } finally {if (token===generation.current) wait(false);}
    }
  }
  function jump(target:HTMLElement) {
    const host=pane.current;
    if (host) host.scrollTop+=target.getBoundingClientRect().top-host.getBoundingClientRect().top-8;
  }
  function find() {
    if (!page || !query.trim()) return;
    const hit=findText(page.body,query,match.current);
    match.current=hit;
    if (!hit) {tell("这页没有找到这段文字。");return;}
    tell("");
    const host=pane.current;
    if (host) host.scrollTop+=hit.getBoundingClientRect().top-host.getBoundingClientRect().top-host.clientHeight/3;
    const selected=window.getSelection();
    selected?.removeAllRanges(); selected?.addRange(hit);
  }

  return <div className="wv-page" hidden={!active}>
    <form className="wv-bar" onSubmit={e=>{
      e.preventDefault();
      if (!e.nativeEvent.isTrusted || busy) return;
      const url=publicAddress(address);
      if (!url) {tell("请填写公开 HTTPS 网址，不含登录信息、内网地址或自定义端口。");return;}
      if (source && !permitted()) {tell("更换当前地址前，请开启本人操作，或新建标签。");return;}
      void open(url);
    }}>
      <input className="org-field" aria-label="浏览器地址栏" autoComplete="off" spellCheck={false}
        autoCapitalize="off" inputMode="url" maxLength={2048} value={address} placeholder="公开 HTTPS 网址"
        onChange={e=>{edit(e.target.value);tell("");}}/>
      <button type="submit" disabled={busy || !address.trim()}>打开</button>
      {busy ? <button type="button" onClick={stop}>停止</button> : source &&
        <button type="button" onClick={e=>{if(e.isTrusted) void open(source);}}>刷新</button>}
    </form>
    <div className="wv-bar wv-options">
      <input hidden type="file" accept=".htm,.html,.txt" ref={input} onChange={e=>{
        const f=e.target.files?.[0];e.target.value="";if (f) void open(f);
      }}/>
      <button type="button" disabled={busy} onClick={()=>input.current?.click()}>打开本机文件</button>
      <span>{allowed ? "本人操作 · "+seconds+" 秒" : "只看"}</span>
      {source && !busy && <button type="button" aria-pressed={allowed} onClick={e=>{
        if (allowed) revoke();
        else if (active && e.isTrusted && !document.hidden) {
          permit.current=grant(id);count(remaining(permit.current,id));tell("");
        }
      }}>{allowed ? "立即撤回" : "本人操作 60 秒"}</button>}
    </div>
    {allowed && <div className="wv-bar wv-options">
      <span>仅本标签可换地址、跳转或翻页</span>
      {[-1,1].map(step=><button type="button" key={step} onClick={()=>{
        const host=pane.current;
        if (host && permitted()) host.scrollBy(0,step*host.clientHeight*.85);
      }}>{step===1 ? "下翻" : "上翻"}</button>)}
    </div>}
    {page && <form className="wv-bar" onSubmit={e=>{e.preventDefault();find();}}>
      <input type="search" className="org-field" placeholder="查找本页文字" aria-label="查找本页文字" autoComplete="off"
        value={query} onChange={e=>{search(e.target.value);match.current=undefined;}}/>
      <button type="submit" disabled={!query.trim()}>查找下一处</button>
      <button type="button" onMouseDown={e=>e.preventDefault()} onClick={async()=>{
        const selected=window.getSelection();
        if (!selected || !page.body.contains(selected.anchorNode) || !page.body.contains(selected.focusNode) ||
            !selected.toString()) {tell("请先选择正文中的文字。");return;}
        const token=generation.current,ok=await safeCopyText(selected.toString());
        if (generation.current===token) tell(ok?"已复制所选文字。":"无法复制，请直接选中文字复制。");
      }}>复制选段</button>
    </form>}
    {remote && <p className="org-hint">只看 {source.hostname} 的隔离页面，不沿用登录，不允许表单、脚本或页内导航。若空白或残缺，可能是站点拒绝嵌入或依赖外部资源。</p>}
    {page && <p className="org-hint">本机静态阅读 · 已去除脚本、表单和外部资源。本人操作期间可点页内链接。</p>}
    {(notice || busy) && <p className="org-hint" role="status">{busy ? "正在载入…" : notice}</p>}
    <div className="wv-content" aria-label="页面内容" ref={pane} tabIndex={0} onClick={e=>{
      if (!page || !permitted() || !(e.target instanceof Element)) return;
      const target=page.targets.get(e.target.closest("button")?.dataset.anchor??"");
      if (target) jump(target);
    }}/>
    {!source && <div className="wv-intro">
      <h3>浏览公开资料</h3>
      <p>选择本机 HTML 或 TXT 文件（UTF-8，最多 1 MB），可直接查找、选取和复制文字。</p>
      <p>只有点打开或刷新时才会向指定网站请求网页。支持隔离嵌入时才能查看，网页可能无法完整显示。</p>
      <p>仅限本人在本机操作。切换标签或离开窗口即撤回操作权限，关闭后不保留本页记录。</p>
    </div>}
  </div>;
}

export function WebViewer() {
  const next=useRef(1);
  const [tabs,change]=useState<Tab[]>([{id:1,title:"新标签"}]);
  const [active,choose]=useState(1);
  function add() {
    const id=++next.current;
    change([...tabs,{id,title:"新标签"}]);choose(id);
  }
  function close(id:number) {
    const remaining=tabs.filter(t=>t.id!==id);
    if (!remaining.length) remaining.push({id:++next.current,title:"新标签"});
    change(remaining);
    if (active===id) choose(remaining.at(-1)!.id);
  }
  return <section className="web-viewer" aria-label="受限浏览器">
    <div className="wv-tabs" role="group" aria-label="浏览器标签">
      {tabs.map(({id,title},n)=><div key={id} className={active===id ? "current" : ""}>
        <button type="button" aria-pressed={active===id} title={title} onClick={()=>choose(id)}>{title}</button>
        <button type="button" aria-label={"关闭第 "+(n+1)+" 个标签"} onClick={()=>close(id)}>×</button>
      </div>)}
      <button type="button" disabled={tabs.length>=maxTabs} onClick={add} aria-label="新建浏览器标签">＋</button>
    </div>
    {tabs.map(t=><Page key={t.id} id={t.id} active={active===t.id} rename={title=>
      change(prev=>prev.map(p=>p.id===t.id ? {...p,title} : p))}/>)}
  </section>;
}
