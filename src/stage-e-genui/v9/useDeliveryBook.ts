import {useEffect,useLayoutEffect,useRef,useState} from "react";
import {ConversationError,type Post,type conversationClient} from "./conversationClient";
import {Changed,Waiting,mayDispatch,isPending,phaseNote,pruneExpired,records,readJournal,forgetCopy,releaseTicket,transition,writeTicket,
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
  const ref=useRef(handlers);
  ref.current=handlers;
  const owner=useRef<DeliveryScope>(undefined);
  const active=useRef(false);
  const update=useRef<BroadcastChannel>(undefined);
  const epoch=useRef(0);
  const poll=useRef<()=>void>(()=>{});

  function current(grant:DeliveryScope) {
    if (grant!==owner.current) throw new ConversationError("原空间已切换，本次结果请回原话题核对。",false,true);
  }

  async function scan(grant:DeliveryScope) {
    const n=++epoch.current;
    const {active:items,returned}=await readJournal(grant);
    current(grant);
    if (epoch.current===n) {
      show(items);receipts(returned);
      report("");
      for (const t of items) if (isPending(t)) ref.current.pending(t.post);
    }
    return items;
  }
  function changed(grant:DeliveryScope) {
    if (grant!==owner.current) return;
    update.current?.postMessage("refresh");
    void scan(grant).catch(()=>{if (grant===owner.current) report("发件箱暂时无法读取。");});
  }
  async function advance(grant:DeliveryScope,t:Ticket,phase:Ticket["phase"]) {
    current(grant);
    const result=await writeTicket(grant,transition(t,phase),t);
    current(grant);
    changed(grant);
    return result;
  }

  async function dispatch(grant:DeliveryScope,t:Ticket,initial=false) {
    if (!api || t.phase!=="queued") throw conflict();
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
      ref.current.complete(post);
      return;
    }
    const leased=await advance(grant,t,"sending");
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
    if (!initial) ref.current.complete(post);
    return result;
  }

  // One draining loop per tab. A strict storage transaction chooses the sole
  // sender for each request. Other windows can only reread a stale lease.
  useLayoutEffect(()=>{
    owner.current=scope;
    show([]);receipts([]);report("");
    return ()=>{owner.current=undefined;epoch.current++;};
  },[scope]);
  useEffect(()=>{
    if (!scope || !api) return;
    let live=true,timer=0,again=false;
    let channel:BroadcastChannel|undefined;
    const schedule=(delay:number)=>{
      if (!live) return;
      clearTimeout(timer);
      timer=window.setTimeout(drain,delay);
    };
    const drain=async()=>{
      if (!live || document.hidden) return;
      if (active.current) {schedule(900);return;}
      active.current=true;
      let delay=45000;
      try {
        const rows=await scan(scope);
        if (!live) return;
        let blocked=false;
        for (let t of rows) {
          if (!live || !navigator.onLine || t.phase==="delivered" || t.phase==="dead") continue;
          if (t.phase==="queued" && blocked) continue;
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
            let registered=false;
            try { registered=await api.registered(t.post); }
            catch(e) {
              // An unavailable old receipt is not a new POST or a send lease.
              // Keep checking it periodically without starving unrelated rooms.
              if (e instanceof ConversationError && e.denied) throw e;
              report("有旧回执暂时无法核对。稍后只查原消息，不会重发。");
              continue;
            }
            if (registered) {
              await advance(scope,t,"delivered");
              ref.current.complete(t.post);
            }
          } else {
            await dispatch(scope,t);
          }
        }
      } catch(e) {
        if (live) {
          if (e instanceof ConversationError && e.denied) ref.current.issue(e);
          else if (!(e instanceof Changed || e instanceof Waiting || e instanceof ConversationError)) report("发件箱暂时无法读取，请重新核对。");
        }
        const rows=live ? await records(scope).catch(()=>[]) : [];
        if (rows.some(t=>t.phase==="queued")) delay=2000;
      } finally {
        active.current=false;
        schedule(again ? 250 : delay);
        again=false;
      }
    };
    const wake=()=>{if (active.current) again=true; else schedule(100);};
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
      live=false;clearTimeout(timer);
      document.removeEventListener("visibilitychange",wake);
      window.removeEventListener("online",wake);
      channel?.close();update.current=undefined;poll.current=()=>{};
    };
  },[scope,api]);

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
      if (!result) throw conflict();
      return result;
    } catch(e) {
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
    else {await releaseTicket(scope,t);changed(scope);}
  }
  async function retry(t:Ticket) {
    if (!scope || t.phase!=="dead") return;
    try {await advance(scope,t,"queued");poll.current();}
    catch {ref.current.issue(conflict());}
  }
  async function remove(receipt:Returned) {
    if (!scope || !receipt.kept) return;
    try {
      current(scope);
      await forgetCopy(scope,receipt);
      changed(scope);
    } catch { if (scope===owner.current) report("移除未完成，请刷新后核对。"); }
  }
  return {entries:scope ? entries : [],returns:scope ? returns : [],remove,problem,send,finish,retry,check:()=>poll.current()};
}
