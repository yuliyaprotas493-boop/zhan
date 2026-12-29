import { stageEEventsUrl } from "./stageEClient";

// HTTP/1.1 browsers typically reserve only six connections per origin. One tab
// owns the stream. Peers receive fixed invalidation hints, never IDs or payloads.
// All reads, permissions and state transitions still go through each tab's API.
const watched = ["hello", "change", "notes", "discussions", "authorization", "retired"] as const;
type Signal = typeof watched[number] | "offline" | "closed";
type Notify = (signal: Signal) => void;
const allowed = new Set<string>([...watched, "offline", "closed"]);
const scope = "zhan.stage-e.events.v1";

function stream(emit: Notify) {
  const source = new EventSource(stageEEventsUrl());
  for (const name of watched) source.addEventListener(name, () => {
    if (name === "authorization" || name === "retired") source.close();
    emit(name);
  });
  source.onerror = () => emit(source.readyState === EventSource.CLOSED ? "closed" : "offline");
  return () => source.close();
}

function join(notify: Notify) {
  if (!navigator.locks || typeof BroadcastChannel === "undefined") return stream(notify);
  let channel: BroadcastChannel;
  try { channel = new BroadcastChannel(scope); } catch { return stream(notify); }
  const abort = new AbortController();
  let state: Signal | undefined;
  let seen = false;
  channel.onmessage = ({data}) => {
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
        if (name !== "change" && name !== "notes" && name !== "discussions") state = name;
        seen = true;
        channel.postMessage(name);
        notify(name);
      });
      release = () => { close(); resolve(); };
    });
  }).catch(() => {
    if (!abort.signal.aborted) {
      channel.close();
      release = stream(notify);
    }
  });
  return () => { abort.abort(); release?.(); channel.close(); };
}

export function onWorkbenchEvent(notify: Notify) {
  let leave = join(notify);
  const hide = () => leave();
  const show = (event: PageTransitionEvent) => {
    if (event.persisted) {
      leave();
      leave = join(notify);
    }
  };
  window.addEventListener("pagehide", hide);
  window.addEventListener("pageshow", show);
  return () => {
    leave();
    window.removeEventListener("pagehide", hide);
    window.removeEventListener("pageshow", show);
  };
}
