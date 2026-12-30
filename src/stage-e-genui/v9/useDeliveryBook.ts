import {useEffect,useLayoutEffect,useMemo,useRef,useState} from "react";
import {ConversationError,type Post,type conversationClient} from "./conversationClient";
import {Changed,Waiting,adjustTicket,paused,waiting,scanOrder,mayDispatch,isPending,type QueueAction,phaseNote,pruneExpired,records,readJournal,forgetCopy,releaseTicket,transition,writeTicket,
  type DeliveryScope,type Ticket,type Returned} from "./deliveryJournal";

type API=ReturnType<typeof conversationClient>;
type Handlers={
  pending:(post:Post)=>void;
  complete:(post:Post)=>void;
  issue:(e:unknown)=>void;
};
const conflict=()=>new ConversationError("发件箱已由其他窗口更新，正在重新核对。",false,true);
const inaccessible=()=>new ConversationError("暂时不能安全保存这条消息。请检查浏览器存储或重新连接，草稿未发送。");

export function useDeliveryBook(personal:boolean,scope:DeliveryScope|undefined,api:API|undefined,handlers:Handlers) {
  const [entries,show]=useState<Ticket[]>([]);
  const [returns,receipts]=useState<Returned[]>([]);
  const [problem,report]=useState("");
  const [lastScan,setLastScan]=useState(0);
  const [lastReceiptCheck,setLastReceiptCheck]=useState(0);
  const [checking,setChecking]=useState("");
  const [notices,tell]=useState<Record<string,string>>({});
  const inspecting=useRef<string>("");
  const ref=useRef(handlers);
  useLayoutEffect(()=>{ref.current=handlers;},[handlers]);
  // A connection can change without changing the encrypted storage scope.
  const generation=useMemo(()=>Symbol(),[scope,api]);
  const owner=useRef<symbol>(undefined);
  const active=useRef<symbol>(undefined);
  const update=useRef<BroadcastChannel>(undefined);
  const epoch=useRef(0);
  const poll=useRef<()=>void>(()=>{});

  const owns=()=>owner.current===generation;
  function current(grant:DeliveryScope) {
    if (grant!==scope || !owns()) throw new ConversationError("原空间已切换，本次结果请回原话题核对。",false,true);
  }
  function feedback(stamp:string,message:string) {
    tell(old=>({...old,[stamp]:message}));
  }

  async function scan(grant:DeliveryScope) {
    const n=++epoch.current;
    const {active:items,returned}=await readJournal(grant);
    current(grant);
    if (epoch.current===n) {
      show(items);receipts(returned);
      report("");
      tell(old=>Object.fromEntries(items.filter(t=>t.phase==="failed" && old[t.stamp]).map(t=>[t.stamp,old[t.stamp]])));
      for (const t of items) if (isPending(t)) ref.current.pending(t.post);
    }
    return items;
  }
  function changed(grant:DeliveryScope) {
    if (!owns()) return;
    update.current?.postMessage("refresh");
    void scan(grant).catch(()=>{if (owns()) report("发件箱暂时无法读取。");});
  }
  async function advance(grant:DeliveryScope,t:Ticket,phase:Ticket["phase"]) {
    current(grant);
    const result=await writeTicket(grant,transition(t,phase),t);
    current(grant);
    changed(grant);
    return result;
  }

  async function checkReceipt(grant:DeliveryScope,t:Ticket) {
    if (!api || t.phase!=="failed") throw new Changed();
    current(grant);
    const found=await api.registered(t.post);
    current(grant);
    setLastReceiptCheck(Date.now());
    feedback(t.stamp,"");
    return found;
  }

  // A manual lookup must never wake a sender, even through another tab's
  // refresh channel. Other tabs pick up a confirmed receipt on their next scan.
  async function inspect(t:Ticket) {
    if (!scope || !api || !owns() || t.phase!=="failed" || inspecting.current) return;
    const stamp=t.stamp;
    const note=(message:string)=>feedback(stamp,message);
    if (active.current===generation) return note("正在巡检，请稍后再查。");
    if (!navigator.onLine) return note("当前离线，联网后再查回执。");
    inspecting.current=stamp;
    setChecking(stamp);
    try {
      const rows=await records(scope);
      current(scope);
      const original=rows.find(r=>r.stamp===stamp && r.phase==="failed" && r.post.requestId===t.post.requestId);
      if (!original) throw new Changed();
      if (rows.some(r=>r.phase==="sending")) return note("正在投递其他消息，请稍后再查。");
      const found=await checkReceipt(scope,original);
      current(scope);
      if (!found) return note("暂未查到回执，请稍后再查，勿重复发送。");
      const receipt=await writeTicket(scope,transition(original,"delivered"),original);
      current(scope);
      // Any journal read begun before this receipt may still contain the old
      // failed ticket. Do not let it restore a pending state after confirmation.
      epoch.current++;
      show(old=>old.map(r=>r.stamp===stamp ? receipt : r));
      ref.current.complete(original.post);
    } catch(e) {
      if (!owns()) return;
      if (e instanceof ConversationError && e.denied) ref.current.issue(e);
      else note(e instanceof Changed ? "记录已变化，请等待下次巡检。" : "回执核对未完成，请稍后再查。");
    } finally {
      if (owns() && inspecting.current===stamp) {
        inspecting.current="";setChecking("");
      }
    }
  }

  async function dispatch(grant:DeliveryScope,t:Ticket,initial=false) {
    if (!api || !waiting(t)) throw conflict();
    current(grant);
    if (!navigator.onLine) throw new ConversationError(phaseNote.queued,false,true);
    if (initial && !mayDispatch(await records(grant),t)) throw new Waiting();
    current(grant);
    const post=t.post;
    // The check has no side effect. Only failures here may be retried automatically.
    let found=false;
    try { found=await api.registered(post); }
    catch(e) {
      if (e instanceof ConversationError && e.denied) throw e;
      const next=await advance(grant,t,"queued");
      throw new ConversationError(phaseNote[next.phase],false,true);
    }
    current(grant);
    if (found) {
      await advance(grant,t,"delivered");
      current(grant);
      ref.current.complete(post);
      return;
    }
    const leased=await advance(grant,t,"sending");
    current(grant);
    let result:Awaited<ReturnType<API["post"]>>;
    try { result=await api.post(post); }
    catch(e) {
      current(grant);
      if (e instanceof ConversationError && e.denied) throw e;
      if (initial && e instanceof ConversationError && !e.uncertain) {
        // A definitive rejection while the original editor is open leaves a draft.
        await releaseTicket(grant,leased,false);
        changed(grant);
      } else {
        await advance(grant,leased,"failed");
        throw new ConversationError(phaseNote.failed,false,true);
      }
      throw e;
    }
    current(grant);
    await advance(grant,leased,"delivered");
    current(grant);
    if (!initial) ref.current.complete(post);
    return result;
  }

  // One draining loop per tab. A strict storage transaction chooses the sole
  // sender for each request. Other windows can only reread a stale lease.
  useLayoutEffect(()=>{
    owner.current=generation;
    show([]);receipts([]);report("");
    setLastScan(0);setLastReceiptCheck(0);tell({});
    inspecting.current="";setChecking("");
    return ()=>{owner.current=undefined;epoch.current++;};
  },[generation]);
  useEffect(()=>{
    if (!scope || !api) return;
    let stopped=false,timer=0,again=false;
    const live=()=>!stopped && owns();
    let channel:BroadcastChannel|undefined;
    const schedule=(delay:number)=>{
      if (!live()) return;
      clearTimeout(timer);
      timer=window.setTimeout(drain,delay);
    };
    const drain=async()=>{
      if (!live() || document.hidden) return;
      if (active.current===generation || inspecting.current) {schedule(900);return;}
      active.current=generation;
      let delay=45000;
      try {
        const rows=await scan(scope);
        if (!live()) return;
        setLastScan(Date.now());
        let blocked=false;
        for (let t of scanOrder(rows)) {
          if (!live()) return;
          if (!navigator.onLine || t.phase==="delivered" || t.phase==="dead") continue;
          if (paused(t) || t.phase==="queued" && blocked) continue;
          if (t.due>Date.now()) {
            if (t.phase==="queued" || t.phase==="sending") blocked=true;
            delay=Math.min(delay,Math.max(250,t.due-Date.now()));
            continue;
          }
          if (t.phase==="sending") {
            // Expiry is not evidence of nondelivery. Never reclaim an attempted POST.
            t=await advance(scope,t,"failed");
          }
          if (t.phase==="failed") {
            let found=false;
            try { found=await checkReceipt(scope,t); }
            catch(e) {
              // An unavailable old receipt is not a new POST or a send lease.
              // Keep checking it periodically without starving unrelated rooms.
              if (e instanceof ConversationError && e.denied) throw e;
              if (live()) feedback(t.stamp,"有旧回执暂时无法核对。稍后只查原消息，不会重发。");
              continue;
            }
            if (found) {
              await advance(scope,t,"delivered");
              if (!live()) return;
              ref.current.complete(t.post);
            }
          } else {
            await dispatch(scope,t);
          }
        }
      } catch(e) {
        if (live()) {
          if (e instanceof ConversationError && e.denied) ref.current.issue(e);
          else if (!(e instanceof Changed || e instanceof Waiting || e instanceof ConversationError)) report("发件箱暂时无法读取，请重新核对。");
        }
        const rows=live() ? await records(scope).catch(()=>[]) : [];
        if (rows.some(waiting)) delay=2000;
      } finally {
        if (active.current===generation) active.current=undefined;
        schedule(again ? 250 : delay);
        again=false;
      }
    };
    const wake=()=>{if (active.current===generation) again=true; else schedule(100);};
    poll.current=wake;
    try {
      channel=new BroadcastChannel("zhan.v9.delivery."+scope.box);
      update.current=channel;
      channel.onmessage=wake;
    } catch { /* Visibility and periodic reconciliation also work without cross-tab hints. */ }
    document.addEventListener("visibilitychange",wake);
    window.addEventListener("online",wake);
    void pruneExpired(scope).catch(()=>{});
    void drain();
    return ()=>{
      stopped=true;clearTimeout(timer);
      document.removeEventListener("visibilitychange",wake);
      window.removeEventListener("online",wake);
      channel?.close();update.current=undefined;poll.current=()=>{};
    };
  },[scope,api,generation]);

  async function send(post:Post) {
    if (!api) throw inaccessible();
    if (!personal) return api.post(post);
    if (!scope || !globalThis.indexedDB) throw inaccessible();
    let staged=false;
    try {
      current(scope);
      const prior=(await records(scope)).find(r=>r.post.room===post.room);
      current(scope);
      if (prior && isPending(prior)) {
        changed(scope);
        throw new ConversationError("这个话题还有待核对的消息，当前草稿未发送。");
      }
      const now=Date.now();
      const t=await writeTicket(scope,{post,phase:"queued",created:now,changed:now,due:now,attempt:0},prior);
      staged=true;
      current(scope);
      changed(scope);
      const result=await dispatch(scope,t,true);
      current(scope);
      if (!result) throw conflict();
      return result;
    } catch(e) {
      current(scope);
      if (staged) poll.current();
      if (e instanceof Waiting) throw new ConversationError("已加密排队。前面的消息完成投递或停止尝试后自动继续。",false,true);
      if (e instanceof ConversationError) throw e;
      if (e instanceof Changed || staged) { changed(scope); throw conflict(); }
      throw inaccessible();
    }
  }

  async function finish(post:Post, registered:boolean) {
    if (!scope) return;
    const t=(await records(scope)).find(t=>t.post.requestId===post.requestId);
    current(scope);
    if (!t || !isPending(t)) return;
    if (registered) await advance(scope,t,"delivered");
    else {await releaseTicket(scope,t);current(scope);changed(scope);}
  }
  async function adjust(t:Ticket,action:QueueAction,notify:(message:string)=>void) {
    if (!scope || !owns() || t.phase!=="queued") return;
    try {
      await adjustTicket(scope,t,action);
      if (owns()) {changed(scope);poll.current();}
    } catch(e) {
      if (!owns()) return;
      poll.current();
      notify(e instanceof Changed ? "投递状态已变，本次调整没有生效，请查看最新顺序。" :
        "暂时无法保存调整，请刷新发件箱核对。");
    }
  }
  async function retry(t:Ticket) {
    if (!scope || t.phase!=="dead") return;
    try {await advance(scope,t,"queued");if (owns()) poll.current();}
    catch {if (owns()) ref.current.issue(conflict());}
  }
  async function remove(receipt:Returned) {
    if (!scope || !receipt.kept) return;
    try {
      current(scope);
      await forgetCopy(scope,receipt);
      changed(scope);
    } catch { if (owns()) report("移除未完成，请刷新后核对。"); }
  }
  return {entries:scope ? entries : [],returns:scope ? returns : [],remove,problem,send,finish,retry,adjust,check:()=>{if (owns()) poll.current();},
    lastScan,lastReceiptCheck,checking,notices,inspect};
}
