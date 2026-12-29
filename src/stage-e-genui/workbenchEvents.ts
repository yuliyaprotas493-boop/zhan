import { stageEEventsUrl } from "./stageEClient";

// HTTP/1.1 browsers typically reserve only six connections per origin. One tab
// owns the stream. Peers receive fixed invalidation hints, never IDs or payloads.
// All reads, permissions and state transitions still go through each tab's API.
const watched = ["hello", "change", "notes", "discussions", "authorization", "retired",
  "dialogue", "dialogue-sync", "dialogue-resume", "pulse"] as const;
type Signal = typeof watched[number] | "offline" | "closed";
type Notify = (signal: Signal) => void;
const allowed = new Set<string>([...watched, "offline", "closed"]);
const scope = "zhan.stage-e.events.v1";

const readers = new Set<Notify>();
export function observeLine(notify:Notify) {
  readers.add(notify);
  return () => { readers.delete(notify); };
}
const initial = () => ({state:"waiting" as "waiting"|"streaming"|"retrying"|"stopped",
  last:0, interruptions:0, resumed:0, synced:0, changed:0});
let line = initial();
export const readLine = () => line;

function stream(emit: Notify, personal:boolean) {
  let source: EventSource;
  let timer:number;
  let ended=false;
  let measured=personal;
  const stop = () => {
    ended=true;
    window.clearTimeout(timer);
    source?.close();
  };
  const connect = () => {
    if (ended) return;
    const next = source = new EventSource(stageEEventsUrl());
    const stale = () => {
      if (ended || next!==source) return;
      next.close();
      emit("offline");
      connect();
    };
    // Also cover a first connection that hangs before sending any bytes.
    // A project without readable heartbeats stops the timer on hello.
    timer=window.setTimeout(stale,48000);
    for (const name of watched) next.addEventListener(name, () => {
      if (ended || next!==source) return;
      window.clearTimeout(timer);
      if (name === "authorization" || name === "retired") stop();
      // Only the personal host sends readable heartbeats. Keep browser-native
      // Last-Event-ID retry for ordinary disconnects. A silent socket needs a new read.
      if (name==="pulse" || name.startsWith("dialogue")) measured=true;
      if (measured && !ended) timer=window.setTimeout(stale,48000);
      emit(name);
    });
    next.onerror = () => {
      if (ended || next!==source) return;
      window.clearTimeout(timer);
      if (next.readyState === EventSource.CLOSED) {
        emit("closed");
        timer=window.setTimeout(connect,20000);
      } else {
        emit("offline");
        timer=window.setTimeout(stale,48000);
      }
    };
  };
  connect();
  return stop;
}

function join(notify: Notify,personal:boolean) {
  if (!navigator.locks || typeof BroadcastChannel === "undefined") return stream(notify,personal);
  let channel: BroadcastChannel;
  try { channel = new BroadcastChannel(scope); } catch { return stream(notify,personal); }
  const abort = new AbortController();
  let state: Signal | undefined;
  let seen = false;
  channel.onmessage = ({data}) => {
    if (abort.signal.aborted) return;
    if (data === "query" && state) {
      channel.postMessage(state === "hello" ? "ready" : state);
    } else if (data === "ready" && !seen) {
      seen = true;
      notify("hello");
    } else if (allowed.has(data)) {
      seen = true;
      notify(data);
    }
  };
  channel.postMessage("query");
  let release: (() => void) | undefined;
  void navigator.locks.request(scope, {signal: abort.signal}, () => {
    if (abort.signal.aborted) return;
    return new Promise<void>(resolve => {
      const close = stream(name => {
        if (abort.signal.aborted) return;
        if (["hello","authorization","retired","closed","offline"].includes(name)) state = name;
        seen = true;
        channel.postMessage(name);
        notify(name);
      },personal);
      release = () => { close(); resolve(); };
    });
  }).catch(() => {
    if (!abort.signal.aborted) {
      channel.close();
      release = stream(notify,personal);
    }
  });
  return () => { abort.abort(); release?.(); channel.close(); };
}

export function onWorkbenchEvent(handle: Notify,personal=false) {
  line=initial();
  let stopped=false;
  const notify:Notify = signal => {
    if (stopped) return;
    if (signal==="retired" || signal==="authorization") {
      stopped=true;
      line={...initial(),state:"stopped"};
    }
    else if (signal==="closed" || signal==="offline") {
      line={...line,state:"retrying",interruptions:line.interruptions+Number(line.state!=="retrying")};
    } else {
      line={...line,state:"streaming",last:Date.now(),
        resumed:line.resumed+Number(signal==="dialogue-resume"),
        synced:line.synced+Number(signal==="dialogue-sync"),
        changed:line.changed+Number(signal==="dialogue")};
    }
    for (const listener of readers) listener(signal);
    if (signal!=="pulse" && !signal.startsWith("dialogue")) handle(signal);
  };
  // A frozen tab cannot forward heartbeats or hold the shared stream for
  // active tabs. A bfcache restore can emit both resume and pageshow.
  let leave:(()=>void)|undefined = join(notify,personal);
  let hidden=false, frozen=false;
  const pause=()=>{leave?.(); leave=undefined;};
  const rejoin=()=>{
    if (!leave && !stopped && !hidden && !frozen) leave=join(notify,personal);
  };
  const hide = () => {hidden=true;pause();};
  const show = (event: PageTransitionEvent) => {
    if (event.persisted) {hidden=false;rejoin();}
  };
  const freeze=()=>{frozen=true;pause();};
  const resume=()=>{frozen=false;rejoin();};
  document.addEventListener("freeze",freeze);
  document.addEventListener("resume",resume);
  window.addEventListener("pagehide", hide);
  window.addEventListener("pageshow", show);
  return () => {
    stopped=true;
    pause();
    document.removeEventListener("freeze",freeze);
    document.removeEventListener("resume",resume);
    window.removeEventListener("pagehide", hide);
    window.removeEventListener("pageshow", show);
  };
}
