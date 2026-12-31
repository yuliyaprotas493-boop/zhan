import { useEffect, useRef, useState, type ReactNode } from "react";
import { BotMark } from "./BotMark";
import type { Action, Activity, MembersClient, Office, Profile } from "./membersClient";

const verbs: Record<Action, string> = { appoint: "任命", move: "调岗", pause: "暂停任职", resume: "恢复任职", release: "解除任命", rename: "改名" };
const status: Record<string, string> = { candidate: "候选 · 暂无常设任命", paused: "已暂停", dormant: "休眠", retired: "已退役" };
const stamp = (iso: string) => new Date(iso).toLocaleString("zh-CN", {hour12:false});
const cost = (n: number | null) => n === null ? "消耗待核对" : "已结算 " + n + " 步";

function Mandate({ office, founder, submit, busy, roles }: {
  office: Office; founder: string; roles?: string[]; busy: boolean; submit: (action: Action, seat?: string, name?: string) => void;
}) {
  const [action, choose] = useState<Action>();
  const [seat, select] = useState(office.choices.find(s => s.id === founder)?.id ?? "");
  const [name, setName] = useState("");
  const designated = action === "appoint" || action === "move";
  const options = office.choices;
  const current = roles?.join("、") || office.current?.name;
  return <section aria-label="任职管理">
    <h3>任职管理</h3>
    <strong>{current ? (office.status === "paused" ? "暂停任职，保留" : "现任") + current : "暂无常设任命"}</strong>
    <p>仅管理本组织的只读职责。不会启动模型、授予施工权或代替独审签字。</p>
    {!action ? <div className="member-actions">
      {office.actions.map(a => <button type="button" key={a} disabled={busy} onClick={() => choose(a)}>{verbs[a]}</button>)}
    </div> : <form onSubmit={e => { e.preventDefault(); if (!busy) submit(action, designated ? seat : undefined, action === "rename" ? name.trim() : undefined); }}>
      {action === "rename" && <input aria-label="新名字" placeholder="输入新名字" maxLength={24}
        value={name} onChange={e => setName(e.target.value)} disabled={busy} required />}
      {designated && <select aria-label="任职席位" value={seat} disabled={busy} onChange={e => select(e.target.value)}>
        <option value="">选择空缺席位</option>
        {options.map(s => <option key={s.id} value={s.id}>{s.name}</option>)}
      </select>}
      <p>{{rename: "对本组织可见，保留原身份和全部履历。", appoint: "任命后留存任期记录。", move: "新任期生效时结束原任期。", pause: "暂停期间保留席位。",
          resume: current ? "恢复原席位的只读职责。" : "恢复可任命状态。", release: "结束当前任期，保留成员及原履历。"}[action]}</p>
      <div className="member-actions">
        <button type="submit" disabled={busy || (designated && !seat) || (action === "rename" && !name.trim())}>{busy ? "正在核对…" : "确认" + verbs[action]}</button>
        <button type="button" disabled={busy} onClick={() => choose(undefined)}>取消</button>
      </div>
    </form>}
    {office.history.length > 0 && <>
      <h3>最近任期记录</h3>
      {office.history.map((r,i) => <div className="member-event" key={r.at+i}>
        {verbs[r.action]} {r.action === "move" && r.previous ? r.previous.name + " → " : ""}{r.seat?.name}
        <small>{stamp(r.at)}</small>
      </div>)}
    </>}
  </section>;
}

type Handoff = {goalId: string; role: "engineering" | "knowledge"; status: "candidate" | "confirmed"};

function Handoffs({profile, open}: {profile: Profile & {handoffs?: Handoff[]}; open: (gid: string) => void}) {
  const rows = profile.handoffs;
  if (!profile.development || !Array.isArray(rows) || !rows.length) return null;
  const seen = new Set<string>();
  for (const row of rows) {
    if (!row || typeof row.goalId !== "string" || !/^g-[a-f0-9]{10}$/.test(row.goalId) || seen.has(row.goalId) ||
        !["engineering","knowledge"].includes(row.role) || !["candidate","confirmed"].includes(row.status) ||
        (row.role === "knowledge" && row.status !== "candidate")) return <p>交接记录需核对。</p>;
    seen.add(row.goalId);
  }
  return <section aria-label="签收后的交接">
    <h3>签收后的交接</h3>
    <p>这里记录成员保管的材料。施工与审核回执由实际经办人负责。</p>
    {rows.map((row,i) => <article key={row.goalId}>
      <strong>{row.role === "engineering" ? "工程交回材料" : "独审与试用记录"}</strong>
      <p>{row.status === "confirmed" ? "已由独审确认哪些文件曾一起改动。" : "候选经验，尚未确认。"}</p>
      <button type="button" className="member-link" onClick={() => open(row.goalId)}>
        {rows.length > 1 ? "查看第 " + (i+1) + " 项交接的原任务" : "查看交接的原任务"} →
      </button>
    </article>)}
  </section>;
}

function Tasks({title, rows, open}: {title: string; rows: Activity[]; open: (gid: string) => void}) {
  if (!rows.length) return null;
  return <section><h3>{title}</h3>{rows.map(t => <article key={t.goalId + t.role}>
    <strong>{t.title}</strong>
    <p>{t.role}。{t.reason}。</p>
    {t.proposal ? <>
      <p>{t.state}。已核账 {t.receipts} 次，其中 {t.errors} 次调用失败。
        {t.proposal.unsettled > 0 && <>另有 {t.proposal.unsettled} 次派工待核对。</>}</p>
      {t.proposal.model && <p>本机模型 {t.proposal.model} · 已核账 {t.proposal.tokens?.toLocaleString("zh-CN")} 个词元，
        用时 {t.proposal.durationMs?.toLocaleString("zh-CN")} 毫秒。</p>}
      <small>调用回执只记录提案工作，采纳和交付情况请查看任务。</small>
    </> : <p>{t.state}。{t.receipts} 份回执，{t.errors} 项失败，{cost(t.steps)}。</p>}
    {t.collaborators.length > 0 && <p>共同参与的成员有{t.collaborators.join("、")}。</p>}
    {t.lastReceiptAt && <small>最近回执 {stamp(t.lastReceiptAt)}</small>}
    <button type="button" className="member-link" onClick={() => open(t.goalId)}>打开这项任务 →</button>
  </article>)}</section>;
}

export function MemberProfile({ client, id, founder, lastRead, open, children, changed, chief, contact }: {
  client: MembersClient; id: string; founder?: string; lastRead?: number | null; open: (gid: string) => void;
  children?: ReactNode; changed?:()=>void; chief?:boolean; contact?:boolean;
}) {
  const [profile, setProfile] = useState<Profile | null>();
  const [retry, reload] = useState(0);
  const [notice, tell] = useState("");
  const [busy, setBusy] = useState(false);
  const panel = useRef<HTMLDivElement>(null);
  useEffect(() => { panel.current?.focus(); }, []);
  useEffect(() => {
    let active = true;
    void client.profile(id).catch(() => null).then(result => { if (active) setProfile(result); });
    return () => {active = false;};
  }, [client, id, lastRead, retry]);
  const office = profile?.office;
  const submit = async (action: Action, seatId?: string, name?: string) => {
    if (busy || !office) return;
    setBusy(true);
    tell("");
    const message = await client.change(id, office.version, action, seatId, name).catch(() => "变更结果待核对。");
    setProfile(undefined);
    tell(message);
    changed?.();
    reload(n => n+1);
    setBusy(false);
  };
  const state = profile && (office?.status ?? profile.status);
  return <div ref={panel} className="member-panel" tabIndex={-1} role="region" aria-label="成员档案">
    {notice && <p role="status">{notice}</p>}
    {!profile ? <p role="status">{profile === null ? "无法读取成员档案，请检查授权。" : "正在读取档案…"}</p> : <>
      <div className="member-identity">
        {contact && <BotMark person={profile} chief={chief} size={52}/>}
        <div>
          <h2>{profile.name}</h2>
          <small>{state === "active" ? (founder && !profile.development ? "已建档" : "已启用") : status[state ?? ""] ?? "状态待核"}</small>
        </div>
      </div>
      {profile.development ? <>
        <p>登记身份 · {profile.identity} · {profile.purpose}</p>
        {!office && profile.roles?.length > 0 && <p>现任{profile.roles.join("、")}</p>}
      </> : <p>{founder && "专业方向 · "}{profile.purpose}</p>}
      {children}
      {office && (founder || profile.development) && <Mandate key={office.version} office={office}
        founder={founder ?? ""} roles={profile.roles} busy={busy} submit={submit}/>}
      <details className="v9-fold"><summary>{profile.development ? "本项目派工与回执" : "本项目贡献"}</summary>
      {profile.current.length || profile.history.length ?
        <p>{cost(profile.steps)}。执行步数按账本结算，不代表费用。</p> :
        <p>尚无本项目的执行记录。</p>}
      <p>该成员积累的候选经验 {profile.experiences.candidate} 条，已确认 {profile.experiences.confirmed} 条。</p>
      </details>
      <Handoffs profile={profile} open={open}/>
      {!!profile.experienceReviews?.length && <section aria-label="本项目经验复核">
        <h3>本项目经验复核</h3>
        <p>这里只列你允许复用、当前还能核实的经验。复核经验和审核交付分别记录。</p>
        {profile.experienceReviews.map((review, i) => <article key={review.goalId}>
          <p>为其他成员复核并确认 {review.count} 条经验</p>
          <button type="button" className="member-link"
            aria-label={profile.experienceReviews!.length > 1 ? "查看第 " + (i + 1) + " 项复核的原任务" : undefined}
            onClick={() => open(review.goalId)}>查看原任务 →</button>
        </article>)}
      </section>}
      <Tasks title="当前参与" rows={profile.current} open={open}/>
      <Tasks title="过往任务" rows={profile.history} open={open}/>
    </>}
    <button className="member-link" type="button" disabled={busy} onClick={() => {tell(""); reload(n=>n+1);}}>刷新档案</button>
  </div>;
}
