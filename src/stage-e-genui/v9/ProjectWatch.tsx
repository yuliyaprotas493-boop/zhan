import { useEffect, useRef, useState } from "react";
import type {
  ContinuationOffer, Continuations, ContinuedProject, ProjectShelf, ProjectWatch, ShelfItems,
} from "../projectShelf";

type Work = NonNullable<Extract<ProjectShelf, { mode:"project" }>["continueWork"]>;

export function ReturnWithWork({work, handoff}: {
  work: Work; handoff: (operation: () => Promise<void>) => void;
}) {
  const [result, setResult] = useState<{work: Work; value: ContinuationOffer | null | "failed"}>();
  const offer = result?.work === work ? result.value : undefined;
  useEffect(() => {
    let closed = false;
    queueMicrotask(async () => {
      if (closed) return;
      try {
        const current = await work.offer();
        if (!closed) setResult({work, value:current});
      } catch {
        if (!closed) setResult({work, value:"failed"});
      }
    });
    return () => { closed = true; };
  }, [work]);

  if (offer === undefined) return <p className="card-desc" role="status">正在核对可续办的工单…</p>;
  if (offer === null) return <p className="card-desc">当前没有未完成的工单。</p>;
  if (offer === "failed") return <p role="alert">暂时无法核对续办范围。仍可停止工程并返回个人空间。</p>;
  return <article className="card project-continue">
    <h3 className="card-title">{offer.relay ? "只接收本批工单的回件" : "让本机文字修订继续"}</h3>
    <p>已交办 {offer.orders} 张工单，还有 {offer.unfinished} 张未收尾。只续办这一批，不新增工单，不替你签收。</p>
    {offer.relay && <>
      <p>工程作者和独审方仍须各自交回。仅在本机应用运行、原授权有效时，应用才会自动接收回件，按原单核对。作者交回后，应用会为独审生成试件。</p>
      <p className="card-desc">独审要求修订时沿用原单。接收回件不调用模型，不代替独审。</p>
    </>}
    <p className="card-desc">退出应用会停。下次启动同一版本时会按本次许可继续。可在个人空间的「工程项目」里停止续办。</p>
    <button type="button" className="btn-ghost is-active"
      onClick={() => handoff(() => work.giveBack(offer))}>
      {offer.relay ? "返回并接收回件" : "返回并继续办理"}
    </button>
  </article>;
}

const phase = {
  queued:"待处理", working:"办理中", attention:"需进工程查看",
  waiting:"已允许续办，等待工程作者或独审方交回（含补件）",
  returned:"有回件，请打开工程核对", stopped:"已停止续办",
};

function sameProgress(a: Continuations, b: Continuations) {
  return a.blocked === b.blocked && a.items.length === b.items.length && a.items.every((row, i) => {
    const other = b.items[i];
    return row.id === other.id && row.title === other.title && row.revision === other.revision &&
      row.phase === other.phase && row.orders === other.orders && row.returned === other.returned;
  });
}

type State = { data?: Continuations; stopping?: string; error?: "read" | "stop" };

export function ProjectRows({items, watch, inspect}: {
  items: ShelfItems["items"]; watch?: ProjectWatch; inspect: (id: string) => void;
}) {
  const [state, setState] = useState<State>({});
  const writing = useRef(false);
  const latest = useRef<{displayed: Continuations; items: ContinuedProject[]} | undefined>(undefined);
  const {data, stopping, error} = state;
  useEffect(() => {
    if (!watch || stopping || error) return;
    const delay = data?.items.some(row => row.phase === "queued" || row.phase === "working") ? 5000
      : data?.items.some(row => row.phase === "waiting") ? 30000 : 0;
    if (data && !delay) return;
    let closed = false, reading = false;
    let timer: number | undefined;
    const read = async () => {
      if (closed || reading || writing.current || document.hidden) return;
      reading = true;
      try {
        const result = await watch.read();
        // A stop begun while reading supersedes this snapshot, even if the read finishes last.
        if (closed || writing.current) return;
        if (data && sameProgress(data, result)) {
          // Keep the newest stop handles without re-rendering an unchanged list.
          latest.current = {displayed:data, items:result.items};
          reading = false;
          timer = window.setTimeout(read, delay);
        } else {
          latest.current = undefined;
          setState(previous => previous === state ? {data:result} : previous);
        }
      } catch {
        if (!closed) setState(previous => previous === state ? {error:"read"} : previous);
      }
    };
    const visibility = () => {
      window.clearTimeout(timer);
      if (!document.hidden) void read();
    };
    document.addEventListener("visibilitychange", visibility);
    if (data) timer = window.setTimeout(read, delay);
    else queueMicrotask(read);
    return () => {
      closed = true;
      window.clearTimeout(timer);
      document.removeEventListener("visibilitychange", visibility);
    };
  }, [watch, state]);

  const stop = async (row: ContinuedProject) => {
    const index = data?.items.indexOf(row) ?? -1;
    if (!watch || writing.current || !data || index < 0) return;
    const current = latest.current?.displayed === data ? latest.current.items[index] : row;
    latest.current = undefined;
    writing.current = true;
    setState({data, stopping:row.id});
    try {
      setState({data:await watch.stop(current)});
    } catch {
      setState({error:"stop"});
    } finally {
      writing.current = false;
    }
  };
  const rows = data?.items ?? [];
  const available = new Map(items.map(item => [item.id, item.title]));
  const listed = new Set(rows.map(row => row.id));
  return <>
    {watch && !data && !error && <p role="status" className="card-desc">正在查看续办进展…</p>}
    {error && <div className="card">
      <p role="alert">{error === "stop" ? "未能确认是否已停止续办。请先查看最新进展，避免重复操作。" : "暂时无法查看续办进展。"}</p>
      <button type="button" className="btn-ghost" onClick={() => setState({})}>重新查看进展</button>
    </div>}
    {!!data?.blocked && <p role="alert">有 {data.blocked} 条续办记录暂时无法核对。</p>}
    {rows.map(row => <article className="card project-watch" key={row.id} aria-label={row.title}>
      {available.get(row.id) === row.title
        ? <button type="button" className="project-watch-open" aria-label={row.title} disabled={!!stopping}
            onClick={() => inspect(row.id)}><bdi>{row.title}</bdi><span>查看工程</span></button>
        : <h3 className="card-title"><bdi>{row.title}</bdi>（暂时无法打开）</h3>}
      <p role="status">{stopping === row.id ? "正在停止续办…" : phase[row.phase]}</p>
      <p className="card-desc">已交办 {row.orders} 张，已有 {row.returned} 张回件。</p>
      {row.phase !== "returned" && row.phase !== "stopped" && <>
        <p className="card-desc">只停止后台续办，正在进行的步骤会安全收尾。原工单保留，主动打开工程时可能继续。</p>
        <button type="button" className="btn-ghost" disabled={!!stopping} onClick={() => void stop(row)}>停止续办</button>
      </>}
    </article>)}
    {items.filter(item => !listed.has(item.id)).map(item =>
      <button key={item.id} type="button" className="card wish-row is-collapsed" disabled={!!stopping}
        onClick={() => inspect(item.id)}>
        <span className="card-compact-row"><bdi className="card-compact-title">{item.title}</bdi></span>
      </button>)}
  </>;
}
