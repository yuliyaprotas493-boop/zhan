import {useLayoutEffect,useRef,useState} from "react";
import {createPortal} from "react-dom";
import {safeCopyText} from "./storage";
import {activityLimit,currentReader,describe,findText,followScroll,grant,maxTabs,mayDrive,openReader,publicAddress,readLocal,
  recent,remaining,restrictedFrame,turnResult,type Activity,type ActivityKey,type Grant,type LocalPage,type Operator,
  type Reader,type revocations} from "./webViewer";
import viewerStyles from "./styles/web-viewer.css?inline";

type Tab={id:number;title:string};
type Source=File|URL;
type Props={id:number;active:boolean;visible:boolean;rename:(name:string)=>void};
type Reason=keyof typeof revocations;

function Page({id,active,visible,rename}:Props) {
  const pane=useRef<HTMLDivElement>(null);
  const mirror=useRef<HTMLDivElement>(null);
  const jumped=useRef<{host:HTMLElement;top:number}|undefined>(undefined);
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
  const [control,display]=useState<{operator:Operator;seconds:number}>();
  const [reader,share]=useState<Reader>();
  const [history,record]=useState<Activity[]>([]);
  const remote=source instanceof URL;
  function log(who:Operator,key:ActivityKey) {
    const at=Date.now();
    record(prev=>recent(prev,who,key,at));
  }
  function revoke(reason:Reason) {
    const prior=permit.current;
    if (prior) log(prior.operator,remaining(prior,id) ? reason : "expire");
    permit.current=undefined;display(undefined);jumped.current=undefined;
  }
  function disconnect(reason:Reason) {revoke(reason);share(undefined);}
  function ready() {
    return active && visible && !document.hidden && (!reader || (currentReader(reader) && !reader.doc.hidden));
  }
  function permitted(operator:Operator="owner") {
    return ready() && (operator==="owner" || !!reader) && mayDrive(permit.current,id,operator);
  }
  function authorize(operator:Operator) {
    if (!ready()) {tell("请让两个窗口都保持可见，再开启操作。");return;}
    if (permit.current || operator==="reader" && !reader) return;
    const next=grant(id,operator);
    permit.current=next;display({operator,seconds:remaining(next,id)});tell("");
    log(operator,"grant");
    // Start from the owner's reading position, never from a follower's
    // independent scrolling before the grant.
    if (reader && pane.current && mirror.current) followScroll(pane.current,mirror.current);
  }
  function startReading() {
    if (!page || reader || !ready()) return;
    revoke("share");
    const opened=openReader(page.title);
    if (!opened) {tell("未能打开共读窗口。请允许本机工作台打开弹窗，再试一次。");return;}
    share(opened);tell("");
  }
  function stop() {
    ++generation.current;
    disconnect("replace");wait(false);show(undefined);match.current=undefined;
    pane.current?.replaceChildren();
    tell("已停止。需要再次打开时请点刷新。");
  }
  useLayoutEffect(()=>{
    if (!active || !visible) {if (busy) stop();else disconnect(active?"leave":"switch");return;}
    const blur=()=>{if (!reader) revoke("blur");};
    const hide=()=>{if(document.hidden || reader?.doc.hidden) revoke("hidden");};
    const leave=()=>disconnect("leave");
    window.addEventListener("blur",blur);
    window.addEventListener("pagehide",leave);
    document.addEventListener("visibilitychange",hide);
    reader?.doc.addEventListener("visibilitychange",hide);
    return ()=>{
      window.removeEventListener("blur",blur);
      window.removeEventListener("pagehide",leave);
      document.removeEventListener("visibilitychange",hide);
      reader?.doc.removeEventListener("visibilitychange",hide);
    };
  },[active,visible,busy,reader]);
  useLayoutEffect(()=>()=>{++generation.current; permit.current=undefined;},[]);
  useLayoutEffect(()=>{
    if (!reader || !page || !mirror.current || !pane.current) return;
    if (!currentReader(reader)) {disconnect("end");return;}
    // Copy only the inert projection. Keep the file, URLs, other tabs, search,
    // permissions and application state out of the second document.
    mirror.current.replaceChildren(reader.doc.importNode(page.body,true));
    followScroll(pane.current,mirror.current);
    let departed=false;
    const leave=()=>{departed=true;disconnect("end");};
    reader.win.addEventListener("pagehide",leave);
    const clear=()=>{
      const close=!departed && currentReader(reader);
      reader.root.remove();
      reader.doc.title="共读已结束";
      if (close) reader.win.close();
    };
    window.addEventListener("pagehide",clear);
    return ()=>{
      window.removeEventListener("pagehide",clear);
      if (currentReader(reader)) reader.win.removeEventListener("pagehide",leave);
      clear();
    };
  },[reader,page]);
  const operator=control?.operator;
  useLayoutEffect(()=>{
    if (!page) return;
    const targets=page.targets;
    function enable(root:HTMLElement,who:Operator) {
      for (const b of root.querySelectorAll("button"))
        b.disabled=operator!==who || !targets.has(b.dataset.anchor??"");
    }
    enable(page.body,"owner");
    if (mirror.current) enable(mirror.current,"reader");
  },[operator,reader,page]);
  useLayoutEffect(()=>{
    if (!operator && !reader) return;
    const timer=setInterval(()=>{
      if (reader && !currentReader(reader)) {disconnect("end");return;}
      if (!operator) return;
      const seconds=remaining(permit.current,id);
      if (!seconds || !ready()) {revoke(seconds ? "hidden" : "expire");return;}
      display(prev=>prev?.operator===operator && prev.seconds!==seconds ? {operator,seconds} : prev);
    },operator ? 250 : 1000);
    return ()=>clearInterval(timer);
  },[operator,id,reader,active,visible]);
  useLayoutEffect(()=>{
    if (!busy || !remote) return;
    const timer=setTimeout(()=>{stop();tell("载入超时，已停止。站点可能不允许受限嵌入。");},20000);
    return ()=>clearTimeout(timer);
  },[busy,remote]);

  async function open(value:Source) {
    if (!active || !visible || !pane.current) return;
    const host=pane.current;
    const token=++generation.current;
    disconnect("replace");tell("");search("");match.current=undefined;show(undefined);wait(true);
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
  function sync(who:Operator) {
    if (!reader || !permitted(who) || !pane.current || !mirror.current) return;
    const [from,to]=who==="owner" ? [pane.current,mirror.current] : [mirror.current,pane.current];
    const previous=jumped.current;
    jumped.current=undefined;
    if (previous?.host===from && previous.top===from.scrollTop) return;
    followScroll(from,to);
  }
  function jump(who:Operator,node:EventTarget) {
    if (!page || !permitted(who) || !pane.current) return;
    const key=(node as Element).closest?.("button")?.dataset.anchor;
    if (!key) return;
    const target=page.targets.get(key);
    if (!target) {log(who,"missing");return;}
    const other=mirror.current?.querySelector<HTMLElement>('[data-wv-target="'+target.dataset.wvTarget+'"]');
    if (reader && !other) {log(who,"missing");return;}
    function position(host:HTMLElement,point:HTMLElement) {
      host.scrollTop+=point.getBoundingClientRect().top-host.getBoundingClientRect().top-8;
      const view=host.getBoundingClientRect(),box=point.getBoundingClientRect();
      return view.height>0 && box.bottom>=view.top && box.top<view.bottom;
    }
    let located=position(pane.current,target);
    if (reader && mirror.current && other) {
      located=position(mirror.current,other) && located;
      // The exact anchor wins over proportional scrolling on differently sized panes.
      const host=who==="owner" ? pane.current : mirror.current;
      jumped.current={host,top:host.scrollTop};
    }
    log(who,located ? "jump" : "missing");
  }
  function turns(who:Operator) {
    return [-1,1].map(step=><button type="button" key={step} disabled={operator!==who} onClick={e=>{
      const host=who==="owner" ? pane.current : mirror.current;
      if (!e.isTrusted || !host || !permitted(who)) return;
      const before=host.scrollTop;
      host.scrollBy(0,step*host.clientHeight*.85);
      sync(who);
      log(who,turnResult(step,before,host.scrollTop,host.clientHeight,host.scrollHeight));
    }}>{step===1 ? "下翻" : "上翻"}</button>);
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

  const status=control ? (operator==="reader" ? "共读窗口操作" : reader ? "主窗口操作" : "本人操作")+
    " · "+control.seconds+" 秒" : reader ? "两窗只看" : "只看";
  const statusLabel=<span className="wv-status" data-active={!!control}>{status}</span>;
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
      {page && <button type="button" onClick={e=>{if(e.isTrusted) reader ? disconnect("end") : startReading();}}>
        {reader ? "结束共读" : "另开共读窗口"}
      </button>}
      {statusLabel}
      {source && !busy && <button type="button" onClick={e=>{
        if (e.isTrusted) control ? revoke("withdraw") : authorize("owner");
      }}>{control ? "立即撤回" : "本人操作 60 秒"}</button>}
      {reader && !control && <button type="button" onClick={e=>{if(e.isTrusted) authorize("reader");}}>
        授权共读窗口 60 秒
      </button>}
    </div>
    {operator==="owner" && <div className="wv-bar wv-options">
      <span>{reader ? "主窗口带动双方翻页和跳转" : "仅本标签可换地址、跳转或翻页"}</span>
      {turns("owner")}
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
    {page && <p className="org-hint">{reader ?
      "只共读本机这页。授权后同步滚动、翻页和页内跳转。切换标签或更换内容即结束。" :
      "本机静态阅读 · 已去除脚本、表单和外部资源。共读只打开本机这页，默认只看。"}</p>}
    {(notice || busy) && <p className="org-hint" role="status">{busy ? "正在载入…" : notice}</p>}
    {!!history.length && <details className="org-hint" aria-label="本标签操作记录"
      style={{overflowY:"auto",maxHeight:"24%",flexShrink:0}}>
      <summary>本轮操作 · {history.length}</summary>
      <small>仅保留本标签最近 {activityLimit} 条，关闭标签即清除。</small>
      <ol>{history.map((entry,index)=><li key={index}>
        <time>{new Date(entry.at).toLocaleTimeString("zh-CN",{hour12:false})}</time>　{describe(entry)}
      </li>)}</ol>
    </details>}
    <div className="wv-content" aria-label="页面内容" ref={pane} tabIndex={0}
      onScroll={e=>{if(e.isTrusted) sync("owner");}} onClick={e=>{if(e.isTrusted) jump("owner",e.target);}}/>
    {/* Portal events must not reach the workspace's swipe or shortcut handlers. */}
    {reader && page && createPortal(<section className="web-viewer" aria-label="本机共读窗口"
      onTouchStart={e=>e.stopPropagation()} onTouchEnd={e=>e.stopPropagation()}
      onClick={e=>e.stopPropagation()} onKeyDown={e=>e.stopPropagation()}>
      <style>{viewerStyles}</style>
      <div className="wv-title"><bdi>{page.title}</bdi></div>
      <div className="wv-bar wv-options">
        {statusLabel}
        {turns("reader")}
        {operator==="reader" && <button type="button" onClick={e=>{if(e.isTrusted) revoke("return");}}>交还操作权</button>}
        <button type="button" onClick={e=>{if(e.isTrusted) disconnect("end");}}>退出共读</button>
      </div>
      <p className="org-hint">{operator==="reader" ? "你可以带动双方滚动、翻页和页内跳转。" :
        operator==="owner" ? "正在跟随主窗口。你在这里浏览不会改变主窗口。" :
        "本机共读 · 各自浏览。主窗口授权后才能带动双方翻页和跳转。"}</p>
      <div className="wv-content" aria-label="共读页面内容" ref={mirror} tabIndex={0}
        onScroll={e=>{if(e.isTrusted) sync("reader");}} onClick={e=>{if(e.isTrusted) jump("reader",e.target);}}/>
    </section>,reader.root)}
    {!source && <div className="wv-intro">
      <h3>浏览公开资料</h3>
      <p>选择本机 HTML 或 TXT 文件（UTF-8，最多 1 MB），可直接查找、选取和复制文字。</p>
      <p>只有点打开或刷新时才会向指定网站请求网页。支持隔离嵌入时才能查看，网页可能无法完整显示。</p>
      <p>本机文件可另开窗口共读。每次只授权一个窗口操作 60 秒，切换标签或隐藏页面即撤回。</p>
    </div>}
  </div>;
}

export function WebViewer({visible=true}:{visible?:boolean}) {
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
    <style>{viewerStyles}</style>
    <div className="wv-tabs" role="group" aria-label="浏览器标签">
      {tabs.map(({id,title},n)=><div key={id} className={active===id ? "current" : ""}>
        <button type="button" aria-pressed={active===id} title={title} onClick={()=>choose(id)}>{title}</button>
        <button type="button" aria-label={"关闭第 "+(n+1)+" 个标签"} onClick={()=>close(id)}>×</button>
      </div>)}
      <button type="button" disabled={tabs.length>=maxTabs} onClick={add} aria-label="新建浏览器标签">＋</button>
    </div>
    {tabs.map(t=><Page key={t.id} id={t.id} active={active===t.id} visible={visible} rename={title=>
      change(prev=>prev.map(p=>p.id===t.id ? {...p,title} : p))}/>)}
  </section>;
}
