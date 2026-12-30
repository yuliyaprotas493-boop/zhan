import {useEffect,useLayoutEffect,useRef,useState} from "react";
import {DeviceLink,parseInvite,type Connection} from "./deviceLink";
import {accept,typesHint} from "./roomTransfers";
import {TransferSave,ReceivedText,type DraftTarget} from "./TransferSave.tsx";
import {OfflineParcel} from "./OfflineParcel.tsx";
import "./styles/device-transfer.css";

const byteCount=(n:number)=>n.toLocaleString("zh-CN")+" 字节";

export function DeviceTransfer({visible,target}:{visible:boolean;target:DraftTarget}) {
  const [view,set]=useState<Connection>({phase:"ready"});
  const [code,edit]=useState("");
  const [note,tell]=useState("");
  const [busy,wait]=useState(false);
  const [file,pick]=useState<File>();
  const [invited,join]=useState(false);
  const [offline,carry]=useState(false);
  const client=useRef<DeviceLink>(undefined);
  const shown=useRef<HTMLTextAreaElement>(null);
  const active=useRef(false);
  const confirmed=view.phase==="connected";
  const starting=view.phase==="ready" || view.phase==="closed";
  function reset(message?:string) {
    client.current?.close(message);
    client.current=undefined;
    wait(false);edit("");pick(undefined);tell("");join(false);
  }
  useEffect(()=>{
    active.current=true;
    const leave=()=>reset();
    window.addEventListener("pagehide",leave);
    return ()=>{
      active.current=false;
      window.removeEventListener("pagehide",leave);
      client.current?.close();
      client.current=undefined;
    };
  },[]);
  useEffect(()=>{
    if (!visible) carry(false);
    if (!visible) reset("已离开互传页，连接已解除。");
  },[visible]);
  // An incoming offer or a refusal must not discard a locally selected file.
  useLayoutEffect(()=>{if (view.sent) pick(undefined);},[view.sent]);
  async function run(task:(link:DeviceLink)=>void|Promise<void>) {
    if (busy || !visible) return;
    wait(true);tell("");
    const link=client.current??new DeviceLink(next=>{
      if (!active.current) return;
      set(next);
      if (next.phase==="closed") {
        client.current=undefined;
        edit("");pick(undefined);join(false);wait(false);tell("");
      }
      if (next.phase==="checking" || next.phase==="connected") {edit("");tell("");}
    });
    client.current=link;
    try {
      await task(link);
    } catch(e) {
      if (active.current && link===client.current) {
        const reason=e instanceof Error && /^[\u4e00-\u9fff]/.test(e.message) ?
          e.message : confirmed ? "本次操作未完成。请再试一次，若连接已断开请重新配对。" :
          "暂时无法直连。请确认两端均使用支持 WebRTC 的浏览器，且在同一局域网。";
        if (!confirmed) reset(reason); else tell(reason);
      }
    } finally {if (active.current && link===client.current) wait(false);}
  }
  function connect() {
    const input=code.trim();
    try {
      if (starting) parseInvite(input,"offer");
      else client.current?.validateReply(input);
    } catch(e) {
      tell(!starting && !input.startsWith("zhan-link-") ? "配对资料无效，请重新粘贴完整的回应。" : e instanceof Error ? e.message : "配对资料有误，请重新核对。");
      return;
    }
    void run(c=>starting ? c.join(input) : c.finish(input));
  }
  async function copy() {
    const key=view.outgoing;
    if (!key) return;
    try {
      await navigator.clipboard.writeText(key);
      if (shown.current?.value===key) tell("已复制，请只交给要配对的人。");
    } catch {
      if (shown.current?.value!==key) return;
      shown.current.focus();shown.current.select();tell("已选中，请手动复制。");
    }
  }
  const transfer=view.incoming ?? view.sending;
  const supported=!!(globalThis.RTCPeerConnection && globalThis.crypto?.subtle);
  if (visible && offline) return <OfflineParcel close={()=>carry(false)} target={target}/>;
  return <section className="device-transfer" aria-label="设备互传">
    <div className="dt-title">
      <h3>设备互传</h3>
    </div>
    {(note || view.notice) && <p role="status">{note || view.notice}</p>}
    {starting && !busy && !invited && globalThis.crypto?.subtle &&
      <button type="button" onClick={()=>{reset();carry(true);}}>
        {view.phase==="closed" ? "改用离线文件互传" : "不在同一网络？用离线文件互传"}
      </button>}
    {!supported ? <p>这个浏览器不支持安全直连。可使用「同区文件」在工作台内传递。</p> : <>
      {starting && <><p>两端分别打开《绽》，连接同一个局域网。只传选定的原件，聊天、成员和权限不会同步。</p>
        <div className="dt-row">
          <button type="button" disabled={busy} onClick={()=>void run(c=>c.create())}>发起配对</button>
          <button type="button" disabled={busy} aria-expanded={invited} onClick={()=>{join(!invited);edit("");}}>我收到了邀请</button>
        </div></>}
      {view.phase==="closed" && view.notice?.includes("同网地址") &&
        <p>请确认两端在同一局域网，访客网络可能隔离设备。可换一款支持同网直连的浏览器再试，或用上方的离线互传。</p>}
      {view.phase==="preparing" && <p role="status">正在准备本机直连…</p>}
      {view.outgoing && <div>
        <p>{view.phase==="inviting"?"把邀请发给另一端，在那里选「我收到了邀请」。":"把回应交回发起端，由对方粘贴并连接。"}</p>
        <textarea ref={shown} rows={2} readOnly aria-label={view.phase==="inviting"?"本机邀请":"本机回应"}
          value={view.outgoing} autoComplete="off" spellCheck={false}/>
        <div className="dt-row">
          <button type="button" onClick={()=>void copy()}>{view.phase==="inviting"?"复制邀请":"复制回应"}</button>
          <small>含临时连接资料，请勿公开</small>
        </div>
      </div>}
      {view.phase==="joining" && !view.outgoing && <p role="status">正在连接对方…</p>}
      {(starting && invited || view.phase==="inviting") && <div>
        <label>{starting?"对方的邀请":"对方的回应"}
          <textarea rows={2} spellCheck={false} autoComplete="off" placeholder="粘贴完整内容" maxLength={32768}
            value={code} onChange={e=>{edit(e.target.value);tell("");}}/></label>
        <button type="button" disabled={busy||!code.trim()}
          onClick={connect}>{starting?"生成回应":"连接对方"}</button>
      </div>}
      {view.phase==="checking" && <>
        <p>请用可信方式和对方核对这组数字和字母。不一致就断开。配对后，每份文件仍须单独确认收发。</p>
        <p className="dt-match" aria-label="配对核对码">{view.compare}</p>
        {view.local ? <p>等对方核对…</p> : <button type="button" onClick={()=>void run(c=>c.confirm())}>两边一致，确认配对</button>}
      </>}
      {confirmed && <>
        <p className="dt-ready">已连接 · 同网直传</p>
        {transfer && <section className="dt-incoming" aria-label={view.incoming?"收到文件申请":"发出的文件申请"}>
          <bdi>{transfer.name}</bdi>　{byteCount(transfer.size)}
          {view.progress!==undefined && <div className="dt-progress">
            <progress max={transfer.size} value={view.progress} aria-label={view.incoming?"本机接收进度":"对方回报的接收进度"}/>
            <small>{view.incoming?"本机已收到":"对方报告已收到"} {view.progress.toLocaleString("zh-CN")} / {byteCount(transfer.size)}</small>
          </div>}
          <details><summary>核对文件指纹</summary><small>SHA-256　{transfer.sha256}</small></details>
          {view.incoming && view.progress===undefined && <div className="dt-row">
            <button type="button" onClick={()=>void run(c=>c.accept(true))}>接收并校验</button>
            <button type="button" onClick={()=>void run(c=>c.accept(false))}>拒绝接收</button>
          </div>}
        </section>}
        {view.received && <div>
          <p>已收到 <bdi>{view.received.name}</bdi>　{byteCount(view.received.size)}</p>
          <div className="dt-row">
            <TransferSave file={view.received}/>
            <button type="button" onClick={()=>client.current?.forget()}>移除副本</button>
          </div>
        </div>}
        {view.received && <ReceivedText file={view.received} target={target}/>}
        {view.received && <small>准备接收下一份时，请先保存原件，再移除本页副本。</small>}
        {view.sent && <details><summary>上次送达回执</summary>
          <p><bdi>{view.sent.name}</bdi>　{byteCount(view.sent.size)}</p><small>SHA-256　{view.sent.sha256}</small>
        </details>}
        {!transfer && <>
          <p>{typesHint} 发出前请确认内容可以分享。</p>
          <label className="dt-choose">选择要发送的文件
            <input type="file" aria-label="选择互传文件" disabled={busy} accept={accept}
              onChange={e=>{
                const selected=e.target.files?.[0];
                if (selected) {pick(selected);e.target.value="";tell("");}
              }}/>
          </label>
          {file && <div className="dt-row">
            <bdi>{file.name}</bdi>　{byteCount(file.size)}
            <button type="button" disabled={busy} onClick={()=>void run(c=>c.propose(file))}>
              发给配对设备
            </button>
            <button type="button" disabled={busy} onClick={()=>{pick(undefined);tell("");}}>取消选择</button>
          </div>}
        </>}
      </>}
      {(view.sending || view.progress!==undefined) && <small>如需停止传输，请断开并清空。重试需要重新配对。</small>}
      {view.until && <small>{confirmed?"连接":"邀请"}在 {new Date(view.until).toLocaleTimeString("zh-CN",{hour12:false})} 前有效。离开互传页即断开，未保存的文件会清空。</small>}
    </>}
    {!starting && <button type="button" onClick={()=>reset()}>断开并清空</button>}
  </section>;
}
