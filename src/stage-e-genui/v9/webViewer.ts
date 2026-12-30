// The operator is one of two local views, never a person or account identity.
export const maxTabs=6;
export const duration=60_000;
export type Operator="owner"|"reader";
export type Grant={tab:number;operator:Operator;until:number;deadline:number};

// Local to one tab, with no free-text fields for a URL, anchor, title or identity.
export const activityLimit=8;
export const revocations={
  withdraw:"主窗口撤回操作权",return:"已交还操作权",expire:"授权到期",blur:"窗口失焦，已撤回",
  hidden:"窗口隐藏，已撤回",switch:"切换标签，已撤回",leave:"切换页面，已撤回",
  replace:"重新载入，已撤回",share:"开启共读，已撤回",end:"共读结束，已撤回",
};
const activityLabels={...revocations,grant:"获得 60 秒操作权",up:"已上翻",down:"已下翻",
  top:"上翻时已到页首",bottom:"下翻时已到页尾",fits:"整页已可见",failed:"未能翻页",
  jump:"已跳到页内位置",missing:"未能定位页内位置"};
export type ActivityKey=keyof typeof activityLabels;
export type Activity={operator:Operator;key:ActivityKey;at:number};
export function recent(history:Activity[],operator:Operator,key:ActivityKey,at=Date.now()):Activity[] {
  return [{operator,key,at},...history.slice(0,activityLimit-1)];
}
export function describe({operator,key}:Activity) {
  return (operator==="reader" ? "共读窗口" : "主窗口")+" · "+activityLabels[key];
}
export function turnResult(step:number,before:number,after:number,height:number,total:number):ActivityKey {
  if (height<=0) return "failed";
  if (total<=height) return "fits";
  if (step<0) return after<before ? "up" : after<=0 ? "top" : "failed";
  return after>before ? "down" : after+height>=total-1 ? "bottom" : "failed";
}
export function grant(tab:number,operator:Operator="owner"):Grant {
  return {tab,operator,until:Date.now()+duration,deadline:performance.now()+duration};
}
export function remaining(permit:Grant|undefined,tab:number,now=Date.now(),tick=performance.now()) {
  return permit?.tab===tab ? Math.max(0,Math.ceil(Math.min(permit.until-now,permit.deadline-tick)/1000)) : 0;
}
export function mayDrive(permit:Grant|undefined,tab:number,operator:Operator,now=Date.now(),tick=performance.now()) {
  return permit?.operator===operator && remaining(permit,tab,now,tick)>0;
}

// A new, blank, local window. Keep the exact Document so a later navigation
// cannot inherit controls, content, or even a request to close its window.
export type Reader={win:Window;doc:Document;root:HTMLElement};
export function currentReader(reader:Reader) {
  try {
    return !reader.win.closed && reader.win.document===reader.doc && reader.doc.URL==="about:blank" &&
      reader.win.opener===null && reader.root.isConnected;
  } catch {return false;}
}
export function openReader(title:string):Reader|undefined {
  let win:Window|null=null;
  try {
    win=window.open("about:blank","_blank","popup,width=700,height=780");
    if (!win) return;
    win.opener=null;
    const doc=win.document;
    const policy=doc.createElement("meta");
    policy.httpEquiv="Content-Security-Policy";
    policy.content="default-src 'none'; style-src 'unsafe-inline'; base-uri 'none'; form-action 'none'";
    const viewport=doc.createElement("meta");
    viewport.name="viewport";viewport.content="width=device-width, initial-scale=1";
    doc.head.append(policy,viewport);
    doc.documentElement.lang="zh-CN";
    doc.title="本机共读 · "+title;
    const root=doc.createElement("div");
    root.className="mv9-app wv-reader";
    doc.body.append(root);
    const reader={win,doc,root};
    if (currentReader(reader)) return reader;
  } catch { /* Blocked or no longer the initial blank document. */ }
  try {if (win?.document.URL==="about:blank") win.close();} catch { /* Already detached. */ }
}

export function scrollPosition(position:number,extent:number,targetExtent:number) {
  if (extent<=0 || targetExtent<=0) return 0;
  return Math.max(0,Math.min(position/extent,1))*targetExtent;
}
export function followScroll(from:HTMLElement,to:HTMLElement) {
  to.scrollTop=scrollPosition(from.scrollTop,from.scrollHeight-from.clientHeight,to.scrollHeight-to.clientHeight);
  to.scrollLeft=scrollPosition(from.scrollLeft,from.scrollWidth-from.clientWidth,to.scrollWidth-to.clientWidth);
}

export function publicAddress(input:string,ownHost=location.hostname) {
  const raw=input.trim();
  if (!raw || raw.length>2048 || /[\s\\\u0000-\u001f\u007f]/.test(raw) || raw.startsWith("/") ||
      (/^[\w+.-]+:/.test(raw) && !/^https:\/\//i.test(raw))) return;
  try {
    const url=new URL(/^https:\/\//i.test(raw) ? raw : "https://"+raw);
    const host=url.hostname;
    if (url.protocol!=="https:" || url.port || url.username || url.password || host===ownHost ||
        !host.includes(".") || !/^[a-z0-9.-]+$/i.test(host) || host.split(".").some(s=>!s || s.length>63 ||
          s.startsWith("-") || s.endsWith("-")) ||
        /\.(?:\d+|local|localhost|lan|home|corp|intranet|internal|invalid|test|example|arpa|onion)$/i.test(host) ||
        /(?:password|token|api[_-]?key|secret|authorization)=/i.test(raw)) return;
    return url;
  } catch {return;}
}

// Chromium sends Sec-Required-CSP. Sites refusing the additional restrictions
// must stay blocked. Never retry via a proxy, raw fetch or less restrictive frame.
export const framePolicy="default-src 'none'; script-src 'none'; style-src 'unsafe-inline'; img-src data:; font-src data:; base-uri 'none'; form-action 'none'";
export function restrictedFrame(url:URL) {
  const frame=document.createElement("iframe");
  if (!("credentialless" in frame && "csp" in frame && "inert" in frame) || !publicAddress(url.href)) return;
  frame.setAttribute("credentialless","");
  frame.setAttribute("csp",framePolicy);
  frame.setAttribute("sandbox","");
  frame.setAttribute("allow","camera 'none'; microphone 'none'; geolocation 'none'; payment 'none'; fullscreen 'none'");
  frame.inert=true;
  frame.tabIndex=-1;
  frame.referrerPolicy="no-referrer";
  frame.title="只看网页 · "+url.hostname;
  frame.src=url.href;
  return frame;
}

const allowed=new Set("h1 h2 h3 h4 h5 h6 p br hr div section article main header footer nav aside ul ol li dl dt dd blockquote pre code kbd em strong b i u s span small sub sup mark figure figcaption table caption thead tbody tfoot tr th td".split(" "));
const omit=new Set("title style script template noscript link meta base iframe frame frameset object embed svg math canvas video audio source track input button textarea select option datalist".split(" "));
export type LocalPage={title:string;body:HTMLElement;targets:Map<string,HTMLElement>};
export function projectLocal(name:string,text:string):LocalPage {
  const body=document.createElement("article");
  const targets=new Map<string,HTMLElement>();
  if (name.toLowerCase().endsWith(".txt")) {
    const pre=document.createElement("pre");
    pre.textContent=text;
    body.append(pre);
    return {title:name,body,targets};
  }
  // Template contents are inert. No source node, URL, style, event, id or
  // custom element is ever adopted into the live DOM.
  const source=document.createElement("template");
  source.innerHTML=text;
  let nodes=0;
  function copy(parent:Node,out:HTMLElement,depth:number) {
    for (const n of parent.childNodes) {
      if (++nodes>12000 || depth>48) throw Error("页面结构过大，请改用纯文本。");
      if (n.nodeType===3) {out.append(n.textContent??"");continue;}
      if (n.nodeType!==1) continue;
      const el=n as Element, tag=el.localName;
      if (omit.has(tag) || el.hasAttribute("hidden") || el.namespaceURI!=="http://www.w3.org/1999/xhtml") continue;
      if (tag==="img") {out.append(el.getAttribute("alt")??"");continue;}
      const href=tag==="a" && el.getAttribute("href");
      let clean:HTMLElement;
      if (href && href.startsWith("#") && href.length>1) {
        const jump=document.createElement("button");
        jump.type="button";jump.disabled=true;
        try {jump.dataset.anchor=decodeURIComponent(href.slice(1));} catch {continue;}
        clean=jump;
      } else {
        clean=document.createElement(allowed.has(tag) ? tag : tag==="details" ? "section" : tag==="summary" ? "strong" : "span");
      }
      if (tag==="td" || tag==="th") for (const attr of ["colspan","rowspan"]) {
        const n=Number(el.getAttribute(attr));
        if (Number.isInteger(n) && n>1 && n<=32) clean.setAttribute(attr,String(n));
      }
      if (el.id && !targets.has(el.id)) {
        clean.dataset.wvTarget=String(targets.size);
        targets.set(el.id,clean);
      }
      copy(el,clean,depth+1);
      out.append(clean);
    }
  }
  copy(source.content,body,0);
  if (!body.textContent?.trim()) throw Error("没有可读的静态文字。动态页面或图片不会加载。");
  return {body,targets,title:source.content.querySelector("title")?.textContent?.trim().slice(0,80) || name};
}

export async function readLocal(file:File) {
  if (!/\.(?:html?|txt)$/i.test(file.name) || !file.size || file.size>1024*1024 ||
      /(?:private[_ -]?key|password|credentials?|密钥|密码|凭据)/i.test(file.name))
    throw Error("请选择 1 MB 以内、可公开的 HTML 或 TXT 文件。");
  const bytes=await file.arrayBuffer();
  const text=new TextDecoder("utf-8",{fatal:true}).decode(bytes);
  if (!text.trim() || text.includes("\0") || /-----BEGIN [\w ]*PRIVATE KEY-----/.test(text))
    throw Error("内容为空或不适合公开浏览。");
  return projectLocal(file.name,text);
}

export function findText(root:HTMLElement,query:string,after?:Range) {
  if (!query.trim()) return;
  const walker=document.createTreeWalker(root,NodeFilter.SHOW_TEXT);
  let first:Range|undefined,passed=!after;
  for (let n=walker.nextNode(); n; n=walker.nextNode()) {
    const offset=after?.endContainer===n ? after.endOffset : 0;
    const text=n.textContent??"";
    const match=(from:number)=>{
      const i=text.indexOf(query,from);
      if (i<0) return;
      const range=new Range();
      range.setStart(n!,i);range.setEnd(n!,i+query.length);
      return range;
    };
    first??=match(0);
    if (offset) passed=true;
    const result=passed && match(offset);
    if (result) return result;
  }
  return first;
}
