import { useCallback, useEffect, useId, useLayoutEffect, useRef, useState, type RefObject } from "react";
import type { Change, Discussion, DiscussionClient, Entry, Impact, PriceSource } from "./discussions";
import { changeSentence, DiscussionError, type Wording } from "./discussions";
import { savedWords, WordFields } from "./WordFields";
import { IdeaOrders, useDiscussionOrders } from "./IdeaOrders";
import type { CommissionSource, ProjectFollowUp, ProjectShelf } from "../projectShelf";
import { FirstTaste } from "./FirstTaste";
import { safeCopyText } from "./storage";
import { yuan } from "../costs";

const results = {confirmed: "符合预期", refuted: "与预期相反", unclear: "暂时看不出"};
const offlineWords = "暂时没有连上，未保存的改词还在本页。请等连接恢复后再核对。";
const stamp = (time: number) => new Date(time).toLocaleString("zh-CN", {hour12: false});
type Revisit = {goalId: string; capsule?: string; open: (months: number) => void};

function priceText(source: PriceSource) {
  return [`最初的愿望　${source.original}`,
    `按使用 ${source.months} 个月比较，总预算 ${yuan(source.budgetFen)}。`,
    ...source.options.map(q => `${q.name}　${yuan(q.totalFen)}　${q.source}`),
    source.best.length ? "当时预算内最低　" + source.best.join("、") : "当时都超预算",
    "来源任务　" + source.goalId, "交付版本　" + source.capsule, "报告 SHA-256　" + source.artifactSha256,
  ].join("\n");
}

function QuoteHistory({source, revisit, busy}: {source: PriceSource; revisit?: Revisit; busy: boolean}) {
  const match = revisit?.goalId === source.goalId && revisit.capsule === source.capsule;
  return <>
    <p className="card-desc">来自已核验的成本报告，总预算 {yuan(source.budgetFen)}。保留当时的报价和计算，未核实商家承诺。</p>
    <details className="wish-event">
      <summary>核对当时的 {source.options.length} 份报价和出处</summary>
      <p>{priceText(source)}</p>
    </details>
    {match && <div className="wish-actions">
      <button type="button" className="btn-ghost" disabled={busy} onClick={() => revisit.open(source.months)}>回到成本报告</button>
    </div>}
  </>;
}

function entryText(e: Entry | Change) {
  switch (e.kind) {
    case "create": return "最初的愿望　" + e.text +
      (e.requestedWork ? "\n最初请求办理时，没有匹配到可办事项。仅保存为讨论，未派工。" : "");
    case "fromCosts": return priceText(e.costSnapshot);
    case "revise": return "换个方向　" + e.text;
    case "visibility": return e.hidePreview ? "隐藏了列表预览和跨讨论提醒" : "恢复了列表预览和原有提醒";
    case "answer": return "当时的问题　" + e.question + "\n我的回答　" + e.text;
    case "option": return "开始比较　" + e.option;
    case "removeOption": return "移出比较　" + e.option;
    case "evidence": return (e.position === "challenge" ? "质疑 " : "支持 ") + "「" + e.option + "」　" + e.text + "（" + (e.source || "出处待补") + "）";
    case "retract": return "撤回了第 " + e.evidenceId.slice(2) + " 条中的材料";
    case "choose": return "这次选择　" + e.option + (e.reason ? "。理由是" + e.reason : "");
    case "outcome": return "我观察到的结果　" + results[e.impact] + "。" + e.text;
    case "remember": return `下次提到「${e.trigger}」时，提醒我第 ${e.outcomeRevision} 条的结果`;
    case "forget": return `已停用第 ${e.outcomeRevision} 条结果的提醒`;
    case "clear": return "取消了之前的选择";
    case "pause": return "暂时放下";
    case "resume": return "继续考虑";
    case "withdraw": return "撤回这次讨论";
  }
}

function historyText(note: Discussion) {
  return ["绽 · 我的讨论记录", note.history[0]?.kind === "fromCosts"
    ? "仅供本人回顾。独审只覆盖当时的交付文件和费用计算。讨论、选择和反馈未经核实，没有授予执行权。"
    : "仅供本人回顾。所有材料、选择和反馈均未经独立核实，没有授予执行权。",
    ...note.history.map(e => [e.revision + "　" + stamp(e.at), entryText(e),
      e.adviceAtChoice ? "选择前的建议　" + e.adviceAtChoice.suggestion + "\n重看条件　" + e.adviceAtChoice.reopen : ""
    ].filter(Boolean).join("\n"))].join("\n\n");
}

function History({ note }: {note: Discussion}) {
  const download = () => {
    const link = document.createElement("a");
    link.href = URL.createObjectURL(new Blob([historyText(note)], {type: "text/plain;charset=utf-8"}));
    link.download = "绽-讨论记录.txt";
    link.click();
    setTimeout(() => URL.revokeObjectURL(link.href), 1000);
  };
  return <details className="card wish-history">
    <summary>回看最初的愿望与 {note.history.length} 条记录</summary>
    <p className="card-desc">仅供本人回看。下载的文本包括已撤回的记录，请妥善保管。</p>
    <button className="btn-ghost" onClick={download}>下载讨论记录</button>
    {[...note.history].reverse().map(e => <div key={e.revision} className="wish-event">
      <small>{e.revision}　{stamp(e.at)}</small>
      <p>{entryText(e)}</p>
      {e.adviceAtChoice && <p className="card-desc">当时的建议　{e.adviceAtChoice.suggestion}</p>}
    </div>)}
  </details>;
}

type Editing = {kind: "option" | "evidence" | "choose" | "outcome" | "revise" | "withdraw"; option?: string; words?: boolean}
  | {kind: "answer"; question: string; option?: never}
  | {kind: "remember"; outcomeRevision: number; option: string};
type Apply = (change: Change) => Promise<void>;

// Run on attachment only. Later edits and refreshes must not move the caret.
function continueAtEnd(field: HTMLTextAreaElement | null) {
  if (!field) return;
  field.focus();
  field.setSelectionRange(field.value.length, field.value.length);
}

function discard(draft: Change | null) {
  return !draft || window.confirm(draft.kind === "answer" ? "回答还没保存。确定放弃这段话吗？"
    : draft.kind === "evidence" ? "这份材料还没保存。确定放弃填写的内容吗？"
    : "内容还没保存。确定放弃填写的内容吗？");
}

function Editor({note, edit, apply, close, busy, draft, personalSpace}: {
  personalSpace?: boolean;
  draft: RefObject<Change | null>;
  note: Discussion; edit: Editing; apply: Apply; close: () => void; busy: boolean;
}) {
  const {kind} = edit;
  const initialOption = edit.option ?? note.options[0] ?? "";
  const [option, setOption] = useState(initialOption);
  const initialText = kind === "revise" ? note.text : edit.kind === "remember" ? edit.option : "";
  const [text, setText] = useState(initialText);
  const [source, setSource] = useState("");
  const [position, setPosition] = useState<"support" | "challenge">("support");
  const [impact, setImpact] = useState<Impact>("unclear");
  const label = {option: "加入比较", answer: "保存回答", evidence: "保存材料", choose: "记下这次选择",
    outcome: "保存结果", remember: "保存提醒", revise: "按新方向考虑", withdraw: "确认撤回讨论"}[kind];
  const change = (): Change => {
    if (kind === "withdraw") return {kind};
    if (kind === "answer") return {kind, question: edit.question, text};
    if (kind === "option") return {kind, option: text};
    if (kind === "choose") return {kind, option, ...(text.trim() ? {reason: text} : {})};
    if (kind === "evidence") return {kind, option, position, source, text};
    if (kind === "outcome") return {kind, text, impact};
    if (kind === "remember") return {kind, outcomeRevision: edit.outcomeRevision, trigger: text};
    return {kind, text};
  };
  // Keep an in-memory snapshot only. A background pause can unmount this form.
  useLayoutEffect(() => {
    draft.current = text !== initialText || source || option !== initialOption || position !== "support" ||
      impact !== "unclear" ? change() : null;
    return () => { draft.current = null; };
  });
  const commit = () => {
    const command = change();
    if (command.kind === "option") command.option = command.option.trim();
    if (command.kind === "evidence") command.source = command.source.trim();
    if (command.kind === "remember") command.trigger = command.trigger.trim();
    return apply(command);
  };
  const placeholder = {option: "写一个值得比较的做法", answer: "说说你的想法，没想清楚也可以", evidence: "这份材料具体说明了什么？", choose: "为什么这样选？（可留空）",
    outcome: "实际发生了什么？", remember: "下次提到什么时提醒你？", revise: "我现在想做的是…", withdraw: ""}[kind];
  const duplicate = kind === "option" && note.options.includes(text.trim());
  const hint = duplicate ? "这个做法已加入比较，请换个做法。"
    : kind === "option" && text && !text.trim() ? "不能只填空格，请写下具体做法。" : "";
  const hintId = useId();
  const form = useRef<HTMLFormElement>(null);
  useEffect(() => {
    if (hint) form.current?.scrollIntoView({block: "nearest"});
  }, [hint]);
  const blocked = (!["choose", "withdraw"].includes(kind) && !text.trim()) ||
    (kind === "revise" && text === note.text) ||
    (kind === "remember" && ([...text.trim()].length > 48 || [...text.trim()].length < 2 ||
      /[\p{Cc}\p{Cf}\p{Cs}\p{Zl}\p{Zp}]/u.test(text) || (text.normalize("NFKC").match(/[\p{L}\p{N}]/gu)?.length ?? 0) < 2)) ||
    duplicate;
  return <form ref={form} autoComplete="off" className="card wish-editor" onSubmit={e => {e.preventDefault(); if (!busy && !blocked) void commit();}}
    onDoubleClick={e => e.stopPropagation()}>
    <h3 className="card-title">{label}</h3>
    {edit.kind === "answer" && <p>{edit.question}</p>}
    {kind === "withdraw" && <p>撤回后只能回看，不能继续修改。早先的想法和材料保留在历史记录里。</p>}
    {kind === "revise" && <p>新方向将重新比较。已有选择、材料和结果保留在历史记录里。</p>}
    {(kind === "withdraw" || kind === "revise") && !!note.pins?.length && <p>这次讨论设置的提醒会一并停用。</p>}
    {edit.kind === "remember" && <>
      <p>写一个你下次还会说的词，比如「读书计划」。在{personalSpace ? "个人空间" : "这个项目"}里，新想法提到它，或新做法和它同名时，就会提醒你上次的选择和结果。</p>
      <p className="card-desc">如果换成「看书安排」这样的说法，就不会触发「读书计划」的提醒。</p>
      <p className="card-desc">第 {edit.outcomeRevision} 条　{note.outcomes.find(o => o.revision === edit.outcomeRevision)?.text}</p>
      <label>下次提到什么时提醒你？
        <input readOnly={busy} value={text} maxLength={96} onChange={e => setText(e.target.value)} autoComplete="off" />
      </label>
      <p className="card-desc">写 2 至 48 个字，至少两个文字或数字。可随时停用。不会代你做决定或派工。</p>
    </>}
    {kind === "choose" && <p>这次倾向于「{option}」。不会据此开始工作或形成长期偏好。</p>}
    {kind === "outcome" && <>
      <p>这次选了「{note.selected}」。以下仅记录你的观察。</p>
      <select disabled={busy} aria-label="与预期相比" value={impact} onChange={e => setImpact(e.target.value as Impact)}>
        {Object.entries(results).map(([v, s]) => <option key={v} value={v}>{s}</option>)}
      </select></>}
    {kind === "evidence" && <>
      <select disabled={busy} aria-label="对应做法" value={option} onChange={e => setOption(e.target.value)}>
        {note.options.map(v => <option value={v} key={v}>{v}</option>)}</select>
      <select disabled={busy} aria-label="这份材料的作用" value={position} onChange={e => setPosition(e.target.value as typeof position)}>
        <option value="support">支持这个做法</option><option value="challenge">需要警惕的问题</option>
      </select>
      <input readOnly={busy} aria-label="材料出处" autoComplete="off" placeholder="出处，如访谈记录或观察日期" maxLength={180}
        value={source} onChange={e => setSource(e.target.value)} />
    </>}
    {kind !== "withdraw" && kind !== "remember" && <textarea readOnly={busy} rows={kind === "option" ? 2 : 3} aria-label={placeholder}
      ref={kind === "revise" || kind === "answer" ? continueAtEnd : undefined}
      aria-describedby={hint ? hintId : undefined} aria-invalid={hint ? true : undefined}
      placeholder={placeholder} value={text} maxLength={kind === "option" ? 80 : 1024}
      onChange={e => setText(kind === "option" ? e.target.value.replace(/[\n\r\t]/g, " ") : e.target.value)} />}
    {kind === "option" && <div role="status" id={hintId}>{hint && <p className="wish-question">{hint}</p>}</div>}
    <div className="wish-actions">
      <button className="btn-ghost" type="button" disabled={busy} onClick={close}>取消</button>
      <button className="btn-primary" type="submit" disabled={busy || blocked}>{busy ? "保存中…" : label}</button>
    </div>
  </form>;
}

type LocalOrders = {
  scope: string; label: string; open: () => void;
  duplicates?: string; count?: number; noSigner?: boolean;
  load: (goal: string) => Promise<boolean>; show: (goal: string) => void;
};

type DiscussionProps = {
  client: DiscussionClient; id: string; close: () => void; revisit?: Revisit;
  orders?: LocalOrders;
  personalSpace?: boolean;
  openShelf?: () => void;
  followUps?: Extract<ProjectShelf, {mode:"personal"}>["followUps"];
  commission?: (source: CommissionSource) => void;
  delegate?: (source: CommissionSource) => void;
  inspectOrder?: (item: ProjectFollowUp) => void;
};

export function DiscussionSheet({ id, close, ...props }: DiscussionProps) {
  const [source, setSource] = useState<string | null>(null);
  return <DiscussionPage key={source ?? id} id={source ?? id} {...props}
    viewSource={source ? undefined : setSource} close={source ? () => setSource(null) : close} />;
}

function CopyWish({text, disabled}: {text: string; disabled: boolean}) {
  const [result, setResult] = useState("");
  useEffect(() => {
    if (!result) return;
    const reset = window.setTimeout(() => setResult(""), 3000);
    return () => window.clearTimeout(reset);
  }, [result]);
  return <>
    <button type="button" className="btn-ghost" disabled={disabled}
      onClick={() => void safeCopyText(text).then(ok => setResult(ok ? "已复制你的想法" : "复制失败，请选中原文手动复制"))}>
      复制我的想法
    </button>
    {result && <small role="status">{result}</small>}
  </>;
}

function DiscussionPage({ client, id, close, viewSource, revisit, orders, personalSpace, openShelf, followUps, inspectOrder, commission, delegate }: DiscussionProps & {
  viewSource?: (id: string) => void;
}) {
  const [note, setNote] = useState<Discussion | null>(null);
  const [checked, setChecked] = useState<DiscussionClient>();
  const [discussMore, setDiscussMore] = useState(false);
  const [error, setError] = useState("");
  const [unsaved, setUnsaved] = useState<Change | null>(null);
  const draft = useRef<Change | null>(null);
  const composing = useRef(false);
  const [editing, setEditing] = useState<Editing | null>(null);
  const [busy, setBusy] = useState(false);
  const seq = useRef(0);
  const sending = useRef(false);
  const refreshAfterSend = useRef(false);
  const editingRef = useRef(editing);
  editingRef.current = editing;
  const editor = useRef<HTMLDivElement>(null);
  const root = useRef<HTMLDivElement>(null);
  const jump = () => root.current?.scrollIntoView({block: "start"});
  const read = useCallback(async (conflict = false, background = false) => {
    const request = ++seq.current;
    setChecked(undefined);
    try {
      const fresh = await client.read(id);
      if (request !== seq.current) return;
      if (background && editingRef.current && fresh.status === "open") {
        setError(old => old === offlineWords ? "" : old);
        // Pin the draft to its original question and revision. A reminder comes
        // from another discussion and must disappear when its source is hidden.
        setNote(old => old && old.id === fresh.id ? {...old,
          reminderMatches: old.revision === fresh.revision ? fresh.reminderMatches : [],
        } : old);
        return;
      }
      if (fresh.status !== "open") {
        setEditing(null);
        if (fresh.status !== "paused") setUnsaved(null);
        else if (draft.current) {
          setUnsaved(draft.current);
          jump();
        }
      }
      setNote(fresh);
      setChecked(client);
      if (conflict) {
        setEditing(null);
        setError("有新变动或相同内容。已取回最新记录，请核对。");
        jump();
      } else setError("");
      return fresh;
    } catch (e) {
      if (request !== seq.current) return;
      const edit = editingRef.current;
      if ((background || conflict) && edit?.kind === "revise" && edit.words &&
          e instanceof DiscussionError && (e.status === null || e.status >= 500)) {
        setError(offlineWords);
        return;
      }
      setNote(null);
      setUnsaved(null);
      setEditing(null);
      setError((e as Error).message);
    }
  }, [client, id]);
  useEffect(() => {
    void read();
    const check = () => {
      setNote(old => old?.reminderMatches?.length ? {...old, reminderMatches: []} : old);
      if (sending.current) refreshAfterSend.current = true;
      else void read(false, true);
    };
    const unsubscribe = client.subscribe(check);
    window.addEventListener("focus", check);
    return () => { ++seq.current; unsubscribe(); window.removeEventListener("focus", check); };
  }, [client, read]);
  useEffect(() => {
    if (editing) editor.current?.scrollIntoView({block: "nearest"});
  }, [editing]);
  const apply = async (change: Change, pair?: Wording) => {
    if (!note || sending.current) return;
    if (pair && (!commission || editing?.kind !== "revise" || !editing.words)) return;
    sending.current = true;
    setBusy(true);
    const request = ++seq.current;
    try {
      const updated = pair ? await client.saveWording(pair, note) : await client.change(note, change);
      if (request !== seq.current) return;
      setNote(updated);
      setChecked(client);
      if (change.kind !== "resume" || updated.status !== "open") setUnsaved(null);
      setEditing(null);
      setError("");
      jump();
      if (pair) {
        const source = savedWords(updated, pair, note);
        if (source) commission?.(source);
        else setError("想法已变化，请先核对。没有交办。");
      }
    } catch (e) {
      if (request !== seq.current) return;
      if (e instanceof DiscussionError && e.status === 409) {
        if (change.kind !== "resume") setUnsaved(draft.current ?? change);
        await read(true);
      } else {
        if (e instanceof DiscussionError && [401, 403, 404].includes(e.status ?? 0)) { setNote(null); setUnsaved(null); setEditing(null); }
        setError((e as Error).message);
        jump();
      }
    } finally {
      sending.current = false;
      setBusy(false);
      if (refreshAfterSend.current) {
        refreshAfterSend.current = false;
        void read(false, true);
      }
    }
  };
  const cancel = useCallback(() => {
    if (sending.current || !discard(draft.current ?? unsaved)) return;
    setEditing(null);
    if (unsaved) { setUnsaved(null); setError(""); }
    void read(false, true);
  }, [unsaved, read]);
  useEffect(() => {
    if (!editing) composing.current = false;
    const escape = (e: KeyboardEvent) => {
      if (e.key !== "Escape" || e.defaultPrevented) return;
      if (!editing && !unsaved && !sending.current && !e.repeat) return;
      if (e.isComposing || e.keyCode === 229 || composing.current) {
        e.stopPropagation();
        return;
      }
      e.preventDefault();
      if (!e.repeat) cancel();
    };
    const leaving = (e: BeforeUnloadEvent) => {
      if (!draft.current && !unsaved) return;
      e.preventDefault();
      e.returnValue = true;
    };
    window.addEventListener("keydown", escape, true);
    if (editing || unsaved) window.addEventListener("beforeunload", leaving);
    return () => {
      window.removeEventListener("keydown", escape, true);
      window.removeEventListener("beforeunload", leaving);
    };
  }, [editing, unsaved, cancel]);
  const editingKind = editing?.kind;
  const button = (label: string, onClick: () => void, primary = false, allowDraft = false) =>
    <button type="button" className={primary ? "btn-primary" : "btn-ghost"} disabled={busy || !!editing || (!!unsaved && !allowDraft)}
      onClick={onClick}>{label}</button>;
  const visible = personalSpace && viewSource && note?.id === id && note.status === "open" &&
    !note.hidePreview && !note.costSnapshot && note.history[0]?.kind !== "fromCosts";
  const current = visible && checked === client && !busy && !editing && !unsaved;
  const track = current && followUps && inspectOrder;
  const linked = useDiscussionOrders(followUps, track ? note : undefined);
  if (!note) return <article className="card">
    <p role="status">{error || "正在打开这次讨论…"}</p>
    {error && <div className="wish-actions">{button("再试一次", () => void read())}{button("返回", close)}</div>}
  </article>;
  const open = note.status === "open";
  const first = note.history[0];
  const unmatched = first?.kind === "create" && first.requestedWork;
  const offer = open && unmatched && orders && !note.hidePreview && note.localOrder &&
    note.localOrder.objective === orders.duplicates && note.localOrder.files === orders.count &&
    Number.isSafeInteger(orders.count) && orders.count > 0 ? note.localOrder : undefined;
  const ready = visible && note.textRevisionReady === true;
  const hasOrder = !!linked?.byTopic.get(id)?.some(row => !row.changed);
  const fillingWords = editing?.kind === "revise" && editing.words;
  const focusOnProject = ready || !!linked?.byTopic.get(id)?.length;
  const focusOnOrder = !discussMore && (focusOnProject || (!!offer && note.revision === 1));
  const openOrder = async () => {
    if (!orders || !offer || sending.current || editing || unsaved) return;
    const request = ++seq.current;
    sending.current = true;
    setBusy(true);
    setError("");
    try {
      const gid = offer.goalId ?? await client.order(note);
      if (request !== seq.current) return;
      if (!/^g-[a-f0-9]{10}$/.test(gid) || !await orders.load(gid)) throw new Error();
      if (request === seq.current) orders.show(gid);
    } catch {
      if (request !== seq.current) return;
      // A lost response may already have produced a durable claim. Read back
      // the exact source before offering anything further. Never auto-submit.
      setNote(null);
      refreshAfterSend.current = false;
      const fresh = await read();
      if (!fresh) return;
      const linked = fresh.localOrder;
      if (linked?.goalId && linked.files === offer.files && linked.objective === offer.objective) {
        if (!offer.goalId && !linked.existing && fresh.id === note.id && fresh.revision === note.revision &&
            fresh.status === "open" && !fresh.hidePreview && /^g-[a-f0-9]{10}$/.test(linked.goalId)) {
          const recovered = seq.current;
          if (await orders.load(linked.goalId).catch(() => false) && recovered === seq.current) {
            orders.show(linked.goalId);
            return;
          }
        }
        setError("已找到查重任务，暂时打不开详情。可以重试查看进度。");
      } else {
        setError("暂时无法确认办理进度。请核对下面的最新记录，或到任务里查看。");
      }
    } finally {
      sending.current = false;
      setBusy(false);
      refreshAfterSend.current = false;
    }
  };
  const advice = note.advice;
  const choice = [...note.history].reverse().find(e => e.kind === "choose");
  const latest = note.outcomes.filter(o => choice && o.revision > choice.revision && o.option === note.selected).at(-1);
  const after = [...note.history].reverse().find(e => e.kind === "revise")?.revision ?? 0;
  const outcomes = note.outcomes.filter(o => o.revision > after);
  const matches = note.reminderMatches ?? [];
  const quotes = new Map(note.costSnapshot?.options.map(q => [q.name, q]));
  return <div className="discussion" ref={root} data-protect-draft={editing || busy || unsaved ? "" : undefined}
    onCompositionStart={() => { composing.current = true; }} onCompositionEnd={() => { composing.current = false; }}>
    {!viewSource && <div className="wish-actions">{button("回到刚才的想法", close)}</div>}
    {error && <p className="wish-error" role="alert">{error}</p>}
    {unsaved && <article className="card"><h3 className="card-title">未写入的内容</h3><p style={{whiteSpace: "pre-wrap", userSelect: "text"}}>{entryText(unsaved)}</p>
      <p role="status" className="card-desc">原稿只留在本页。请先选中复制，核对最新记录后再填写。关闭原稿会丢失这段内容。</p>
      {unsaved.kind === "option" && <p role="status" className="wish-question">请核对已有做法。只改大小写、全角半角或多余空格，也可能算重复。</p>}
      {button("关闭原稿", cancel, false, true)}</article>}
    <article className="card">
      <h3 className="card-title">{note.text}</h3>
      {(!focusOnProject || discussMore) && advice && advice.constraints.length > 0 && <p className="card-desc">你特别提到　{advice.constraints.join("，")}</p>}
      {(!focusOnProject || discussMore) && !!advice?.priorConstraints?.length && <p className="card-desc">之前也提过　{advice.priorConstraints.join("，")}</p>}
      {open && personalSpace ? <>
        <p className="card-desc">在个人空间保存或改写想法不会执行任务。曾经交办过的内容，请到对应的工程查看原单。</p>
        {track && <IdeaOrders result={linked} topic={note} inspect={inspectOrder} />}
        {current && !ready && commission && !hasOrder && note.revision === 1 && first?.kind === "create" &&
          <div className="wish-actions">
            {button("本机改词", () => setEditing({kind:"revise", words:true}))}
            <small>如果只想在文档里统一替换文字，请填原词和新词。</small>
          </div>}
        {fillingWords && <div ref={editor}>
          <WordFields original={note.text} draft={draft} busy={busy} error=""
            save={pair => void apply({kind:"revise", text:changeSentence(pair)}, pair)}
            cancel={cancel} />
        </div>}
        {ready && current && commission && <div className="wish-actions">
          {button("交给工程", () => commission({topicId:id, revision:note.revision, text:note.text}), !hasOrder)}
          <small>选择文本文件或已有的本机文字工程，核对要改的地方后再交办。</small>
        </div>}
        {current && first?.kind === "create" && delegate && <div className="wish-actions">
          {button("交给受托工程", () => delegate({target:"engineering", topicId:id, revision:note.revision, text:note.text}),
            !hasOrder && !(ready && commission))}
          <small>修改源码，由工程作者交回，独审员另行审查。不会自动调用模型。</small>
        </div>}
        {!note.costSnapshot && <details className="wish-more">
          <summary>想改软件，怎样另开工程项目？</summary>
          {openShelf && <p className="card-desc">若要给文档批量改词，可以选「本机文字修订」。例如，把“原词”改成“新词”。程序只改副本，会逐字复核，不判断含义。</p>}
          <p className="card-desc">普通受托工程请先准备一份只含允许修改的源码副本，保留原件。向工程作者和独审员分别索取并核对公开身份。</p>
          {openShelf ? <>
            <p className="card-desc">在「工程项目」里新建或打开已有工程。新建时由你设定工单额度，单独授权。也可从个人首页或右下角菜单进入。</p>
            <p className="card-desc">打开工程不会转交讨论。在工程的「＋」里点「从个人空间选择」，再选这句话核对后交办。</p>
          </> : <>
            <p className="card-desc">按安装包内 README.md 的「独立开设命令行工程」在本机终端另开工程目录。由你本人设定工单额度，单独授权。</p>
            <p className="card-desc">想带入这句话，先停止个人空间，再按「选择一条个人想法」连接工程。在工程的「＋」里选择原话，核对后交办。</p>
          </>}
          <p className="card-desc">也可点「复制我的想法」，再到工程工作台粘贴并提交。这里的讨论不会自动转交。</p>
        </details>}
      </> : offer && orders ? <>
        {offer.goalId ? <p className="card-desc" role="status">{offer.existing
          ? "这个项目已有一单查重，可以直接查看。这次讨论没有派工。"
          : "最初的要求中只交办了查重。不会删除或发送文件。"}</p> :
          <><p className="card-desc">这批 {offer.files} 份文件可以按内容查重。删除超出授权，尚未派工。</p>
            <p className="card-desc">只把查重交给成员，不发送讨论内容。{orders.noSigner ?
              "这次演练没有独审员，会停在待审。" : "通过独审后才会交付报告。"}</p></>}
        <div className="wish-actions">
          {button(busy ? "正在核对…" : offer.goalId ? "查看查重进度" : "只查重，不删除", () => void openOrder(), true)}
        </div>
      </> : open && unmatched && !advice?.samples?.length ? <>
        <p role="status" className="card-desc">{note.revision > 1
          ? "这次讨论有了补充，不能直接按原话派工。讨论中的回答不会自动开工，也不会取消已经交办的任务。"
          : "没能从最初的要求里匹配到本项目能办的事。只保存了讨论，没有派给成员，也不会自动开工。"}</p>
        {orders && <div className="wish-actions">
          {button(orders.label, orders.open)}<small>{orders.scope}</small>
        </div>}
      </> : <p className="card-desc">{open ? note.costSnapshot ? "仅在本项目讨论，不会购买或签收。" : "仅在本项目讨论，未开始执行。" :
        note.status === "paused" ? "已暂停讨论。" : "已撤回，仅保留记录。"}</p>}
      {note.costSnapshot && <QuoteHistory source={note.costSnapshot} revisit={revisit} busy={busy || !!editing || !!unsaved} />}
      {note.hidePreview && <p className="card-desc">已隐藏预览，列表和菜单只显示占位和更新时间。打开详情仍能看到原文。此处的提醒不会出现在其他讨论里。</p>}
      {open && <div className="wish-actions">
        {button("修改想法", () => setEditing({kind: "revise"}))}
        {personalSpace && openShelf && viewSource && !note.costSnapshot && !note.hidePreview && button("工程项目", openShelf)}
        {!note.costSnapshot && <CopyWish key={note.revision} text={note.text}
          disabled={busy || !!editing || !!unsaved} />}
        {button(note.hidePreview ? "恢复列表预览" : "隐藏列表预览", () => {
          if (note.hidePreview && !window.confirm("恢复后，首页和搜索会再次显示原话与当前做法，原有提醒也会恢复。确定恢复预览吗？")) return;
          void apply({kind: "visibility", hidePreview: !note.hidePreview});
        })}
      </div>}
    </article>
    {open && matches.length > 0 && <article className="card wish-recalled">
      <h3 className="card-title">你给自己留过提醒</h3>
      <p className="card-desc">来自{personalSpace ? "个人空间" : "本项目"}里你记录的实际结果，未经独立核实。先看看这次的条件是否相同。</p>
      {matches.map(item => <div key={item.topicId + item.outcomeRevision} className="wish-event">
        <small>提到「{item.trigger}」时提醒　{stamp(item.at)}</small>
        <p>上次选了「{item.option}」，{results[item.impact]}。</p>
        <p>{item.text}</p>
        {viewSource && <div className="wish-actions">{button("回看原讨论", () => viewSource(item.topicId))}
          <small>打开后可以接着讨论。</small></div>}
      </div>)}
    </article>}
    {note.status !== "withdrawn" && outcomes.length > 0 && note.pins && <article className="card wish-pins">
      <h3 className="card-title">{note.pins?.length ? note.hidePreview ? "观察与暂不显示的提醒" : "观察与已启用的提醒" : "我记录的结果"}</h3>
      {note.status === "paused" && <p className="card-desc">讨论暂停期间不会提醒。</p>}
      {[...outcomes].reverse().map(outcome => {
        const pin = note.pins?.find(p => p.outcomeRevision === outcome.revision);
        return <div key={outcome.revision} className="wish-event">
          <small>第 {outcome.revision} 条 · {outcome.option} · {results[outcome.impact]}</small>
          <p>{outcome.text}</p>
          {pin && <p>提到「{pin.trigger}」时提醒</p>}
          <div className="wish-actions">
            {pin ? button("停用提醒", () => void apply({kind: "forget", outcomeRevision: outcome.revision}))
              : open && !note.hidePreview && button("下次提醒我", () => setEditing({
                kind: "remember", outcomeRevision: outcome.revision, option: outcome.option
              }))}
          </div>
        </div>;
      })}
    </article>}
    {focusOnOrder && (!focusOnProject || advice) && <div className="wish-actions">
      {button(focusOnProject ? "展开讨论" : "继续讨论其他做法", () => setDiscussMore(true))}
    </div>}
    {open && advice && !focusOnOrder && <>
      {!!advice.samples?.length && !note.options.length && !note.costSnapshot && !note.needsReview && !note.evidence.length &&
        <FirstTaste key={note.id + ":" + note.revision} kinds={advice.samples}
          blocked={busy || !!editing || !!unsaved}
          keep={option => void apply({kind:"option", option})} />}
      <article className="card">
        <h3 className="card-title">{note.needsReview ? "值得重新考虑" : advice.samples?.length ? "想接着聊吗？" : "先想清楚这一点"}</h3>
        {note.needsReview && <p className="wish-caution">上次选择「{note.selected}」后，依据有变化。请重新比较。</p>}
        {advice.reply && <div className="wish-event">
          <small>上次问到　{advice.reply.question}</small>
          <p>我的回答　{advice.reply.text}</p>
        </div>}
        <p>{advice.suggestion}</p><p className="wish-question">{advice.question}</p>
        <div className="wish-actions">{button("回答这个问题", () => setEditing({kind:"answer", question: advice.question}),
          !note.options.length && !advice.proposals?.length)}</div>
        <p className="card-desc">{advice.reopen}</p>
        <p className="card-desc">本机按你的原话和材料梳理，未做外部调查。</p>
      </article>
      {note.selected && <article className="card">
        <h3 className="card-title">{note.needsReview ? "上次的选择" : "这次的选择"}</h3>
        <p>{note.selected}</p>
        {note.reason && <p className="card-desc">当时的考虑　{note.reason}</p>}
        {latest && !note.pins && <p>上次反馈「{latest.option}」{results[latest.impact]}。{latest.text}</p>}
        <div className="wish-actions">
          {!note.needsReview && button("记录实际结果", () => setEditing({kind:"outcome"}), true)}
          {button("取消选择", () => void apply({kind:"clear"}))}
        </div>
      </article>}
      <article className="card">
        <h3 className="card-title">{note.options.length ? "放在一起比较" : "有哪些做法？"}</h3>
        {!!advice.experiments?.length && <p className="card-desc">本机想到的例子。点一下只加入比较，不会开始执行。</p>}
        {[...advice.proposals ?? [], ...advice.experiments ?? []].map(name => <div key={name} className="wish-actions">
          {button("加入「" + name + "」", () => void apply({kind:"option", option: name}))}
        </div>)}
        {!note.options.length && <p className="card-desc">可以先写一个可能的方向，也可以把维持现状放进来比较。</p>}
        {advice.candidates.map(c => <div className="wish-candidate" key={c.name}>
          <strong><bdi>{c.name}</bdi></strong>
          {note.costSnapshot && <p className="card-desc">{quotes.has(c.name)
            ? <>{yuan(quotes.get(c.name)!.totalFen)}　<bdi>{quotes.get(c.name)!.source}</bdi>
                {quotes.get(c.name)!.totalFen > note.costSnapshot.budgetFen && " · 超出当时预算"}</>
            : "没有对应的已核算报价"}</p>}
          <p className={c.conflict ? "wish-caution" : "card-desc"}>
            {c.conflict && "说法有分歧。"}支持的出处 {c.support} 个，质疑的出处 {c.challenge} 个。
          </p>
          <div className="wish-actions">
            {note.evidence.length < 64 && button("补材料", () => setEditing({kind:"evidence", option:c.name}))}
            {note.selected !== c.name ? button("考虑这个", () => setEditing({kind:"choose", option:c.name}))
              : note.needsReview && button("维持选择", () => void apply({kind:"choose", option:c.name,
                ...(note.reason ? {reason:note.reason} : {})}))}
          </div>
          <details>
            <summary>材料与调整</summary>
            {note.evidence.filter(e => e.option === c.name).map(e => <div key={e.id} className="wish-event">
              <p>{e.position === "support" ? "支持" : "质疑"}　{e.text}</p>
              <p className="card-desc">{e.source || "未注明出处，未计入数量"}</p>
              {button("撤回这份材料", () => void apply({kind:"retract", evidenceId:e.id}))}
            </div>)}
            <p className="card-desc">移出后，相关材料只留在历史中。</p>
            {button("移出比较", () => void apply({kind:"removeOption", option:c.name}))}
          </details>
        </div>)}
        {note.options.length < 8
          ? <div className="wish-actions">{button("添加做法", () => setEditing({kind:"option"}), !note.options.length)}</div>
          : <p className="wish-question">最多同时比较 8 个做法。要添加新的，请先在“材料与调整”里移出一个。</p>}
        {note.options.length > 0 && <p className="card-desc">同一做法同一侧的同名出处只计一次。条数不代表可信度。</p>}
      </article>
    </>}
    {editing && !fillingWords && <div ref={editor}><Editor key={editingKind} note={note} edit={editing} apply={apply}
      busy={busy} draft={draft} close={cancel} personalSpace={personalSpace} /></div>}
    <History note={note} />
    <div className="wish-actions">
      {open && button("暂时放下", () => void apply({kind:"pause"}))}
      {note.status === "paused" && button("继续考虑", () => void apply({kind:"resume"}), true, true)}
      {note.status !== "withdrawn" && button("撤回讨论", () => setEditing({kind:"withdraw"}))}
      {button("返回", close)}
    </div>
  </div>;
}
