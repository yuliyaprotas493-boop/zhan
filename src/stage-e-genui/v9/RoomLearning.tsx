import { useEffect, useState } from "react";
import { useTopics, type DiscussionClient, type Topic } from "./discussions";
import { plainLine, searchText } from "./plainText";
import { findLines, ideas, readLearning, type Line } from "./learningTimeline";
import "./styles/roomLearning.css";

type Props = {children?:React.ReactNode;client?:DiscussionClient; back:()=>void; open:(id:string)=>void};
type Review = NonNullable<Awaited<ReturnType<typeof readLearning>>>;

function lines(label:string, rows:Line[]) {
  if (!rows.length) return null;
  return <section>
    <h4>{label}</h4>
    <ol>{rows.map(line => <li key={line.revision}>
      <small>原记录第 {line.revision} 条　{new Date(line.at).toLocaleString("zh-CN",{hour12:false})}</small>
      <strong>{line.title}</strong>
      {line.detail && <p>{line.detail}</p>}
      {line.reminder && <small>{line.reminder}</small>}
    </li>)}</ol>
  </section>;
}

function Detail({client,item,back,open}:Required<Omit<Props,"children">> & {item:Topic}) {
  const [review, show] = useState<Review>();
  const [failed, fail] = useState(false);
  const [query, search] = useState("");
  useEffect(() => {
    let live = true;
    void readLearning(client,item).then(value => {
      if (live) value ? show(value) : fail(true);
    }).catch(() => {if (live) fail(true);});
    return () => {live = false;};
  }, [client,item]);
  const observations = findLines(review?.observations ?? [],query);
  const decisions = findLines(review?.decisions ?? [],query);
  return <>
    <div className="rl-scroll">
      {review ? <>
        <h3 onDoubleClick={back}>{review.title}</h3>
        <p className="org-hint">这些是你在原想法中记录的选择和观察，未经独立核实。可回原想法补充结果或调整提醒。</p>
        <input type="search" className="org-field" autoComplete="off" aria-label="查找选择和经验"
          placeholder="搜这条想法的做法、结果或提醒词" value={query} onChange={e => search(e.target.value)}/>
        {lines("我记录的结果",observations)}
        {lines("选择变化",decisions)}
        {!observations.length && !decisions.length && <p className="org-hint">
          {query.trim() ? "没有匹配的记录。" : "这条想法还没有选择和结果。"}</p>}
      </> : <p className="org-hint" role={failed ? "alert" : "status"}>
        {failed ? "暂时无法核对这条记录，请返回刷新。" : "正在核对原记录…"}</p>}
    </div>
    <div className="room-actions">
      <button type="button" onClick={back}>返回列表</button>
      {review && <button type="button" className="btn-primary" onClick={() => open(item.id)}>回到原想法</button>}
    </div>
  </>;
}

function hint(t:Topic) {
  if (t.needsReview) return "选择的依据已变，请回原想法确认。";
  return t.selected ? "上次选了「"+plainLine(t.selected)+"」。" : "查看这条想法的选择变化与观察。";
}

export function RoomLearning({client,back,open,children}:Props) {
  const [query, search] = useState("");
  const [focus, select] = useState<{owner:DiscussionClient;item:Topic}>();
  const [detail, enter] = useState(false);
  const [visible, active] = useState(() => typeof document !== "undefined" && !document.hidden);
  useEffect(() => {
    search(""); select(undefined); enter(false);
    const hide = () => {active(false);select(undefined);enter(false);};
    const check = () => document.hidden ? hide() : active(true);
    window.addEventListener("blur",hide);
    window.addEventListener("focus",check);
    document.addEventListener("visibilitychange",check);
    check();
    return () => {
      window.removeEventListener("blur",hide);
      window.removeEventListener("focus",check);
      document.removeEventListener("visibilitychange",check);
    };
  }, [client]);
  const feed = useTopics(visible ? client : undefined,null,visible,searchText(query));
  const rows = ideas(feed.items,query);
  // The notification for a just-saved observation can arrive after the
  // owner has opened it. Re-fetch on that event. Resume only after the new
  // listing confirms the same owner, visible entry, wording and revision.
  const old=focus?.owner===client ? focus?.item : undefined;
  const chosen=old && rows.find(t=>t.id===old.id && t.revision===old.revision &&
    t.text===old.text && t.selected===old.selected && t.status===old.status &&
    t.updatedAt===old.updatedAt && t.needsReview===old.needsReview);
  const choose=(item:Topic,show:boolean)=>{
    if (client) {select({owner:client,item});enter(show);}
  };
  const groups:[string,Topic[]][] = [
    ["需要再想想", rows.filter(t => t.status === "open" && t.needsReview)],
    ["已有选择", rows.filter(t => t.status === "open" && !t.needsReview && t.selected)],
    ["尚未选择", rows.filter(t => t.status === "open" && !t.needsReview && !t.selected)],
    ["暂时放下", rows.filter(t => t.status === "paused")],
  ];
  return <section className="room-paper room-learning" aria-label="选择与经验">
    {detail && chosen && client ? <Detail client={client} item={chosen} open={open}
      back={() => {enter(false);select(undefined);}}/> : <>
      <div className="rl-scroll">
        <h3>选择与经验</h3>
        {children}
        <input type="search" className="org-field" aria-label="搜索想法和选择" autoComplete="off"
          value={query} placeholder="搜想法或已选做法"
          onChange={e => {search(e.target.value);select(undefined);enter(false);}}/>
        {(!client || feed.error || feed.loading || !rows.length) && <p className="org-hint" role="status">
          {!client ? "暂时无法查看讨论。" : feed.error || (feed.loading ? "正在读取想法…" :
            query.trim() ? "没有匹配的想法。" : "当前空间还没有可回顾的想法。")}</p>}
        {groups.map(([label,items]) => !items.length ? null : <section key={label}>
          <h4>{label}</h4>
          {items.map(item => <div key={item.id}>
            <button type="button" className="rl-row" aria-pressed={chosen===item}
              onClick={e => choose(item,e.detail===0)}
              onDoubleClick={() => choose(item,true)}>{plainLine(item.text) || "未命名想法"}</button>
            {item===chosen && <p className="org-hint">{hint(item)}</p>}
          </div>)}
        </section>)}
      </div>
      <div className="room-actions">
        <button type="button" onClick={back}>返回</button>
        {chosen ? <button type="button" className="btn-primary" onClick={() => enter(true)}>查看记录</button> :
          client && <button type="button" disabled={feed.loading} onClick={feed.load}>刷新</button>}
      </div>
    </>}
  </section>;
}
