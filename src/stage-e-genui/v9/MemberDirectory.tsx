import { useEffect, useId, useRef, useState } from "react";
import { MemberProfile } from "./MemberProfile";
import { MemberConversations } from "./MemberConversations";
import type { MuseV9Model } from "./shellModel";
import { filterDirectory, type Directory, type MembersClient, type Member } from "./membersClient";
import "./styles/members.css";

const labels: Record<string, string> = {
  candidate: "候选 · 暂无常设任命", active: "已启用", paused: "已暂停", dormant: "休眠", retired: "已退役",
};

type Props = {
  client: MembersClient;
  desk?:MuseV9Model;
  message?: (id:string) => void;
  bots?: Member[];
  initialId?: string;
  lastRead?: number | null;
  open: (gid: string) => void;
  back: () => void;
};

export function MemberDirectory({ client, initialId, lastRead, back, open, message, bots, desk }: Props) {
  const [directory, setDirectory] = useState<Directory | null>(desk?.org.directory);
  const [selected, setSelected] = useState<string>(initialId);
  const [revision, reload] = useState(0);
  const [botsOpen, setBotsOpen] = useState(true);
  const [query, setQuery] = useState("");
  const [matchesOpen, setMatchesOpen] = useState(true);
  const expanded = query ? matchesOpen : botsOpen;
  const composing = useRef(false);
  const search = useRef<HTMLInputElement>(null);
  const filter = (text: string) => {
    setQuery(text.trim());
    setMatchesOpen(true);
  };
  const rows = directory && filterDirectory(directory, query);
  const count = rows && rows.seats.length + rows.bots.length + rows.operators.length;
  const botsId = useId();
  const list = useRef<HTMLDivElement>(null);
  const jump = useRef<HTMLButtonElement>(null);
  const operators = useRef<HTMLElement>(null);
  const [scrolled, setScrolled] = useState(false);
  const hasReceipts = (p: Member) => (p.receipts ?? 0) > 0;
  const participants = directory?.operators.filter(hasReceipts) ?? [];
  const showWork = !!rows && !rows.development && participants.length > 0;
  const lastFocus = useRef<HTMLButtonElement>(null);
  useEffect(() => {
    if (selected && desk?.org.directory) return;
    let active = true;
    void client.directory().catch(() => null).then(result => {
      if (!active) return;
      setDirectory(result);
      if (!result) {
        composing.current = false;
        setQuery("");
      }
    });
    return () => { active = false; };
  }, [client, selected, revision, lastRead]);
  const showProfile = (button: HTMLButtonElement, id: string) => {
    lastFocus.current = button;
    setSelected(id);
  };
  const entry = (id: string, name: string, status: string) =>
    <button type="button" className="member-line" key={id} aria-label={name} aria-description={status}
      onClick={e => showProfile(e.currentTarget, id)}>
      <span>{name}</span><small>{status}</small><span aria-hidden="true">›</span>
    </button>;
  const entries = (people: Member[]) => people.map(p => entry(p.id, p.name, (labels[p.status] ?? "状态待核") +
    (p.receipts !== undefined ? " · 本项目 " + p.receipts + " 份回执" : "")));
  const section = (title: string, people: Member[]) => people.length > 0 && <section aria-label={title}>
    <h3>{title} · {people.length}</h3>
    {entries(people)}
  </section>;
  const operatorSection = rows && rows.operators.length > 0 && <section ref={operators} tabIndex={-1} aria-label="本地执行成员">
    <h3>本地执行成员 · {rows.operators.length}</h3>
    {showWork ? <>
      {section("本项目交过回执的人", rows.operators.filter(hasReceipts))}
      {section("本项目尚无回执", rows.operators.filter(p => !hasReceipts(p)))}
    </> : entries(rows.operators)}
  </section>;
  return <>
    <div className="drawer-head"><span className="drawer-brand">{selected ? "成员档案" : "成员名册"}</span>
      {desk?.profileReturn && <button type="button" className="org-link" onClick={()=>desk.setMode("ai_book")}>回到对话</button>}
    </div>
    <div ref={list} hidden={Boolean(selected)} className="member-panel" role="region" aria-label="成员与职责"
      onScroll={e => setScrolled(e.currentTarget.scrollTop > 0)}>
      {!rows ? <p role="status">{rows === null ? "未能读取名册，请检查项目授权。" : "正在读取名册…"}</p> : <>
        <input type="search" ref={search} aria-label="按姓名筛选成员" placeholder="输入姓名中的几个字"
          autoComplete="off" onCompositionStart={() => { composing.current = true; }}
          onCompositionEnd={e => { composing.current = false; filter(e.currentTarget.value); }}
          onChange={e => { if (!composing.current) filter(e.currentTarget.value); }} />
        {query ? <p role="status">{count ? `找到 ${count} 条匹配记录` : "没有匹配的成员，换几个字试试。"}</p>
          : <details className="v9-fold"><summary>回执 · {participants.length} 人</summary>{rows.development
          ? <p>选择席位可查看现任成员。任务记录只列实际派工和回执，任职本身不代表已参与。</p>
          : <p>本项目已有 {participants.length} 名本地成员提交回执。{showWork
            ? "点姓名查任务和协作者。回执还需要独立审查。"
            : "开始任务后，可以在这里查到实际分工和回执。"}</p>}</details>}
        {rows.operators.length > 0 && <button type="button" className="member-link" ref={jump} onClick={() => {
          operators.current?.focus({preventScroll:true});
          operators.current?.scrollIntoView({block:"start"});
        }}>
          查看本项目执行成员 ↓
        </button>}
        {showWork && operatorSection}
        {rows.seats.length > 0 && <section aria-label="常设席位">
          <h3>常设席位 · {rows.seats.length}</h3>
          <p>这里看长期职责和任职人选。任命只确定职责，具体任务还要单独授权。</p>
          {rows.seats.map(s => rows.development ? <div key={s.id}>
            {s.available && s.holder
              ? entry(s.holder, s.name, "现任 · " + s.incumbent)
              : s.available || (s.reserved && !s.holder)
                ? <p>{s.name} · {s.reserved ? "暂停任职 " + s.reserved : "现任 " + s.incumbent}</p>
                : entry(s.holder ?? s.founder, s.name, s.reserved ? "暂停任职 · " + s.reserved
                  : s.incumbent ? "任期待核对" : "待任命 · 查看创始成员")}
            {(s.available || s.reserved) && s.holder !== s.founder &&
              <button type="button" className="member-link" onClick={e => showProfile(e.currentTarget, s.founder)}>
                查看创始成员{s.founderName}的档案 →
              </button>}
          </div> : <div key={s.id}>
            {entry(s.holder ?? s.founder, s.name, s.incumbent ? "现任 · " + s.incumbent
              : s.reserved ? "暂停任职 · " + s.reserved : "待任命 · 查看创始成员")}
            {s.holder && s.holder !== s.founder &&
              <button type="button" className="member-link" onClick={e => showProfile(e.currentTarget, s.founder)}>
                查看创始成员{s.founderName}的档案 →
              </button>}
          </div>)}
        </section>}
        <details className="member-rules" hidden={!!query}>
          <summary>组织制度 · {rows.principles.length} 条</summary>
          <ol>{rows.principles.map(rule => <li key={rule}>{rule}</li>)}</ol>
        </details>
        {!query && rows.development && <p>以下为登记身份，具体分工以档案中的任务记录为准。</p>}
        {rows.bots.length > 0 && <section aria-label="常驻 BOT">
          <h3><button type="button" className="member-link" aria-expanded={expanded} aria-controls={botsId}
            onClick={() => query ? setMatchesOpen(!expanded) : setBotsOpen(!expanded)}>
            常驻 BOT · {rows.bots.length}　{expanded ? "收起" : "展开"}
          </button></h3>
          <div id={botsId} hidden={!expanded}>{entries(rows.bots)}</div>
        </section>}
        {!showWork && operatorSection}
      </>}
      <button className="member-link" type="button" onClick={() => reload(n => n + 1)}>刷新名册</button>
    </div>
    {selected && <MemberProfile key={selected} id={selected} client={client} lastRead={lastRead}
      founder={(desk?.org.directory ?? directory)?.seats.find(s => s.founder === selected)?.id} open={open}
      contact={bots?.some(b=>b.id===selected)} chief={bots?.[0]?.id===selected} changed={desk?.org.refreshNow}>
      {desk?.org.enabled && <MemberConversations m={desk} id={selected}/>}
    </MemberProfile>}
    <div className="member-navigation">
      {message && selected && bots?.some(b => b.id === selected && ["candidate","active"].includes(b.status)) &&
        <button type="button" className="btn-primary" onClick={() => message(selected)}>
          {desk?.org.usage?.model&&desk.org.usage.routes?.[selected]?.model!==null&&desk.org.usage.remaining>0?"发消息":
            desk?.org.usage?.available?"打开对话":"记笔记 · 查职责"}</button>}
      {!selected && rows && scrolled && <button className="btn-touch btn-ghost" type="button" onClick={() => {
        list.current?.scrollTo({top: 0});
        (jump.current ?? search.current)?.focus({preventScroll:true});
      }}>回到开头 ↑</button>}
      <button className="btn-touch btn-ghost" type="button" onClick={() => {
        if (!selected) return back();
        setSelected(undefined);
        requestAnimationFrame(() => {
          const from = lastFocus.current;
          (from?.isConnected ? from : search.current)?.focus({preventScroll:true});
        });
      }}>{selected ? "返回成员名册" : "返回工作台菜单"}</button>
    </div>
  </>;
}
