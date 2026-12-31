import { Fragment, useEffect, useLayoutEffect, useMemo, useRef, useState } from "react";
import type { MuseV9Model } from "./shellModel";
import { incompleteOrders, OrderSummary, useIdeaOrders } from "./IdeaOrders";
import type { DiscussionClient, Topic, Wording } from "./discussions";
import { matchedChoice, searchText, topicTitle } from "./plainText";
import { commissionedCost, textCost, textInstruction } from "../development";
import { QuotePreview } from "./QuotePreview";
import { PersonalIntakeSheet } from "./PersonalIntakeSheet";
import { claimedGoal, localOffer, openClaimedTask } from "./linkedTask";
import { savedWords, WordFields } from "./WordFields";
import { Commission } from "./LocalGoals";
import { newTopic } from "./conversationClient";

type Props = { m: MuseV9Model };

const wishLimit = 1024;
function personalScope(m: MuseV9Model) {
  if (m.org.usage?.alternate && m.personalSpace && !m.hidePreview)
    return "选「仅讨论」只保存想法。需要文稿、计划、预算或风险分析时，可交给成员办理。";
  if(m.orderIntent && m.personalSpace && !m.hidePreview)
    return "可以先写下要求，按「仅讨论」保存。正式交办需要两个本机模型，当前不会启动任务。";
  if (m.projectShelf?.mode !== "personal") {
    return "这里只讨论，不会执行任务。要改软件，需要为工程准备源码，并指定作者、独审员和工单额度。";
  }
  if (m.mode === "input" && m.hidePreview) {
    return "隐藏预览时，这条想法只供讨论，不会派工。";
  }
  if (m.projectShelf.watch) {
    return "记录想法只供讨论，不会派工。先前授权续办的工单可在「工程项目」中查看。";
  }
  if (m.discussions && m.projectShelf.commission?.prepare && !m.projectShelf.unavailable) {
    return "记录想法不会派工。给文档改词，可以写「把“旧词”改成“新词”」。点「仅讨论」保存，再点「交给工程」选文件。";
  }
  return "记录想法只供讨论，不会派工。要修改文件，请先打开工程项目，选择文件和工单额度。";
}

export function WishComposer({ m }: Props) {
  const [busy, setBusy] = useState(false);
  const [pricing, setPricing] = useState(false);
  const sending = useRef(false);
  const composing = useRef(false);
  const [error, setError] = useState("");
  const [cleared, setCleared] = useState("");
  const muse = m.personalSpace && m.org.enabled && !m.hidePreview && m.org.bots[0];
  const canAsk = muse && m.org.usage?.model && m.org.usage.remaining>0 && m.org.usage.routes?.[muse.id]?.model!==null;
  const askMuse = () => {
    if (!muse || busy || !ready || sending.current || composing.current || m.org.busy) return;
    const topic = newTopic([muse.id]);
    sending.current = true;
    // Transfer ownership before the network request. Escape or a delayed response
    // must not leave a second sendable copy in the quick composer.
    m.org.put(topic,{text:m.quickText});
    m.org.select(topic);
    m.setQuickText("");
    m.enterAiBook(m.space);
    if (canAsk) void m.org.submit(topic,"ask",m.quickText);
  };
  const [words, setWords] = useState<DiscussionClient>();
  const wordSheet = useRef<HTMLDivElement>(null);
  const input = useRef<HTMLTextAreaElement>(null);
  const brief = m.quickText.trim();
  const remaining = wishLimit - [...m.quickText].length;
  const ready = brief && remaining >= 0 && !busy;
  const handover = brief === m.handoverObjective;
  const authorized = !m.development && !!brief && (!m.reviewObjective || brief === m.reviewObjective) && (brief === m.approved || brief === m.duplicateObjective || handover);
  const {available: canUse, used, scope} = localOffer(m);
  const claimed = authorized && !canUse(brief);
  const discussionOnly = m.personalSpace || m.hidePreview;
  const localText = m.development?.commissioned && m.development.localText;
  const browse = (claimed || used) && !discussionOnly;
  const target = claimed && claimedGoal(m, brief);
  const choose = m.approved && !m.development && !used && !authorized;
  const submit = async (onlyDiscuss: boolean) => {
    if (busy || sending.current || (!ready && (onlyDiscuss || !browse))) return;
    if (discussionOnly) {
      if (!m.discussions) return;
      onlyDiscuss = true;
    }
    if (browse && !onlyDiscuss) {
      if (claimed) m.setQuickText("");
      if (target && openClaimedTask(m, brief)) return;
      m.setSpace("tasks");
      m.setMode("idle");
      return;
    }
    sending.current = true;
    setBusy(true);
    setError("");
    try {
      if (!onlyDiscuss) {
        const result = (await m.onIntent?.("goal.submit", m.quickText)) || undefined;
        if (result?.status === "confirmed") {
          m.setQuickText("");
          m.setSpace("tasks");
          m.setMode("idle");
          m.showToast("已交给工作台");
          return;
        }
        if (!result?.canDiscuss || !m.discussions) {
          setError(result?.message || "当前不能提交，原话还在这里。");
          return;
        }
      }
      if (!m.discussions) return;
      const note = await m.discussions.create(m.quickText, m.hidePreview, !onlyDiscuss);
      if (!input.current) return;
      m.setHidePreview(false);
      m.setQuickText("");
      m.setSpace("decisions");
      m.setSheetTarget({ kind: "discussion", id: note.id });
      m.setMode("sheet");
    } catch (e) {
      setError((e as Error).message);
    } finally {
      sending.current = false;
      setBusy(false);
    }
  };
  const fill = (text?: string) => {
    if (!text || (m.quickText.trim() && !authorized)) return;
    setCleared("");
    m.setQuickText(text);
    input.current?.focus();
  };
  const selectOverflow = () => {
    const box = input.current;
    if (!box || busy || composing.current || remaining >= 0) return;
    // The counter uses Unicode code points, but text controls index UTF-16 units.
    const start = [...box.value].slice(0, wishLimit).join("").length;
    box.focus();
    box.setSelectionRange(start, box.value.length);
    box.scrollTop = box.scrollHeight;
  };
  const resetDraft = () => {
    if (busy || sending.current) return;
    setError("");
    setCleared(m.quickText);
    m.setQuickText(m.quickText ? "" : cleared);
    input.current?.focus();
  };
  const wordClient = m.personalSpace && m.chooseForWording && !cleared ? m.discussions : undefined;
  const saveWords = async (pair: Wording) => {
    if (!wordClient || words !== wordClient || !m.chooseForWording || sending.current) return;
    const sheet = wordSheet.current;
    sending.current = true;
    setBusy(true);
    setError("");
    try {
      const note = await wordClient.saveWording(pair);
      if (!sheet || sheet !== wordSheet.current) return;
      m.setSpace("decisions");
      const source = savedWords(note, pair);
      if (source) m.chooseForWording(source);
      else {
        m.setSheetTarget({kind: "discussion", id:note.id});
        m.setMode("sheet");
        m.showToast("这条想法已变化，请先核对。没有交办。");
      }
    } catch (e) {
      setError((e as Error).message);
    } finally {
      sending.current = false;
      setBusy(false);
    }
  };
  if (m.intakePicker) {
    return <PersonalIntakeSheet m={m} client={m.intakePicker.client} />;
  }
  if (pricing && m.discussions) {
    return <QuotePreview calculate={m.discussions.previewCosts} close={() => setPricing(false)} />;
  }
  if (words && words === wordClient) {
    const cancel = () => { if (!sending.current) { setWords(undefined); setError(""); } };
    return <>
      <div className="scrim" />
      <div className={"input-sheet wish-form"+(m.personalSpace ? " personal-note" : "")} ref={wordSheet}>
        <WordFields busy={busy} error={error} save={saveWords} cancel={cancel} />
      </div>
    </>;
  }
  return <>
    <div className="scrim" onClick={() => !busy && m.setMode("idle")} />
    <form className={"input-sheet wish-form"+(m.personalSpace ? " personal-note" : "")} onSubmit={e => { e.preventDefault(); void submit(false); }}>
      <div className="wish-heading" hidden={!!m.personalSpace && !m.quickText && !cleared}>
        <label className="card-title" htmlFor="wish">{m.personalSpace && !m.org.usage?.alternate && !m.orderIntent ? "想记下什么？" : "你想办成什么？"}</label>
        {(m.quickText || cleared) && <button type="button" className="wish-reset"
          disabled={busy} onClick={resetDraft}>{m.quickText ? "清空" : "撤销清空"}</button>}
        <output id="wish-count" htmlFor="wish" aria-live="polite" aria-atomic="true">
          {remaining < 0 ? <button type="button" disabled={busy} onClick={selectOverflow}
            title="选中超出的文字" aria-controls="wish">超出 {-remaining} 字</button> : `还剩 ${remaining} 字`}
        </output>
      </div>
      <textarea id="wish" aria-describedby={m.personalSpace ? "wish-scope wish-count" : "wish-count"} aria-invalid={remaining < 0} ref={input} rows={m.personalSpace && !brief ? 1 : 3} autoFocus disabled={busy} value={m.quickText}
        placeholder={localText && !discussionOnly ? "把“原词”改成“新词”" : m.development ? "现在用起来哪里不方便？你希望它怎样做？" : m.personalSpace || m.discussions ? "例如：明天下午 复核合同" : m.costScope ? "例如，帮我比较这几种方案的总成本。" : "请告诉我你希望怎样核对文件。"}
        onCompositionStart={() => { composing.current = true; }}
        onCompositionEnd={() => { composing.current = false; }}
        onBlur={() => { composing.current = false; }}
        onKeyDown={e => {
          if (!m.discussions || e.defaultPrevented || e.key !== "Enter" || e.altKey || e.shiftKey ||
              e.ctrlKey === e.metaKey || composing.current || e.nativeEvent.isComposing || e.keyCode === 229) return;
          e.preventDefault();
          if (!e.repeat) void submit(true);
        }}
        onChange={e => { setError(""); setCleared(""); m.setQuickText(e.currentTarget.value); }} />
      {m.personalIntake && <div className="wish-actions">
        <button type="button" className="btn-ghost" disabled={busy} onClick={m.choosePersonal}>从个人空间选择</button>
      </div>}
      <details className="note-context" open={!m.personalSpace || !!m.orderIntent || !!m.orderTarget || !!m.orderMethod || !m.discussions || (!!brief && !!m.org.usage?.alternate) || undefined}>
        <summary>办理方式与选项</summary>
      {m.personalSpace && m.discussions && !brief &&
        <button type="button" className="btn-ghost" disabled={busy} onClick={() => setPricing(true)}>用表格试算费用</button>}
      {m.personalSpace && <p className="card-desc" id="wish-scope">
        {m.discussions ? personalScope(m) : "暂时无法保存讨论，请检查连接。"}
      </p>}
      {m.personalSpace && m.org.enabled && m.org.usage && !m.org.usage.alternate && !m.hidePreview &&
        <details className="lg-setup" open={m.orderIntent||undefined}>
          <summary>怎样交给成员办理？</summary>
          <p>核算预算、写文稿、排计划或查风险，需要一位成员起草，再由门下复核。{m.org.usage.available?"当前只接入了一个本机模型。":"当前还没有接入本机模型。"}</p>
          <p>先保存想法。按安装包说明准备两个本机模型，重启时同时指定两个目录。</p>
          <code>python3 -IB start.py start --browser --chat-engine /绝对路径/审查模型 --chat-alternate /绝对路径/起草模型</code>
          <p>回到这里写下要求，点「交给成员办理」才会开始。每件最多用 4 次本机推理。</p>
        </details>}
      {m.personalSpace && m.org.enabled && m.org.usage?.alternate && !m.hidePreview && (!!brief || !!m.orderMethod || !!m.orderTarget) &&
        <Commission m={m} ready={!!ready} setBusy={setBusy} lock={sending} composing={composing}/>}
      {wordClient && <div className="wish-actions">
        <button type="button" className="btn-ghost" disabled={busy}
          onClick={() => { setWords(wordClient); setError(""); }}>本机改词</button>
        <small>填原词和新词，选文件后核对</small>
      </div>}
      </details>
      {m.discussions && (!!brief || m.hidePreview) && <label className="wish-privacy">
        <input type="checkbox" checked={m.hidePreview} disabled={busy}
          onChange={e => m.setHidePreview(e.currentTarget.checked)} />
        {m.personalSpace ? "隐藏列表预览" : "仅讨论，隐藏列表预览"}
      </label>}
      {m.discussions && brief && <small className="wish-save">
        {m.hidePreview ? "已隐藏，刷新后不保留草稿" : m.draftSaved ? "同一连接下，刷新本页可续写 · 未提交" : ""}
      </small>}
      {m.hidePreview && <p className="card-desc">首页和搜索只显示「已隐藏的想法」及更新时间。打开详情仍能看全文，别处不会引用这条提醒。</p>}
      {!m.development && !discussionOnly && !used && (!m.quickText.trim() || authorized) && <div className="wish-actions">
        {canUse(m.handoverObjective) && <button type="button" className="btn-ghost" disabled={busy}
          onClick={() => fill(m.handoverObjective)}>核对交接资料</button>}
        {canUse(m.duplicateObjective) && <button type="button" className="btn-ghost" disabled={busy}
          onClick={() => fill(m.duplicateObjective)}>找重复文件</button>}
        {canUse(m.approved) && <button type="button" className="btn-ghost" disabled={busy} onClick={() => fill(m.approved)}>
          {m.approved === "生成项目文件校验清单" ? "留一份校验清单" : m.approved}
        </button>}
      </div>}
      {!discussionOnly && <p className="card-desc">{m.development?.commissioned
        ? localText
          ? `${textInstruction}共 ${m.development.sources} 份原件，每版最多改 ${m.development.files} 份副本、4096 处。项目上限 ${m.development.orders} 张工单。${textCost}`
          : `本项目授权上限为 ${m.development.orders} 张工单。共有 ${m.development.sources} 份源码，受托工程作者每版最多改 ${m.development.files} 份副本，原件不变。${commissionedCost}`
        : m.development ? `可在本机查看 ${m.development.sources} 份源码，一次最多修改 ${m.development.files} 份副本。原件不会改变，提交后可关闭页面。`
        : used ? scope
        : claimed ? "此项已安排，或已包含在其他任务中。" + scope
        : choose ? scope
        : m.costScope ? "按总预算比较一次性费用、月费和退出费，交给独立审查员复算。不购买，不外发。"
        : handover ? `只读核对 ${m.inventorySize} 份文件，查重和校验清单一起交独审。不删除，也不外发。`
        : authorized ? `将在本机只读核对这 ${m.inventorySize} 份文件，交给独立审查员复核。`
        : canUse(m.handoverObjective) ? "准备交接时，会一起查重并生成校验清单。也可以只办一项。不会发送文件。"
        : `已授权的文件${m.duplicateObjective ? "查重和" : ""}核对会直接办理。`}
        {!m.development && !authorized && m.discussions && (used ? "现在仍可选择仅讨论。" : "其他想法只在本项目保存和讨论，不会执行。")}</p>}
      {!discussionOnly && m.trialNoSigner && !used && !claimed && <p className="trial-note">本次演练没有独立签署人。核对后会停在待审。</p>}
      {m.discussions && (!m.personalSpace || !!brief) && (!brief || m.costScope || /报价|[总月]费|花费|预算|每月|开销|成本|费用|车费|更省|划算|价钱|便宜|比较|省钱/.test(brief)) &&
        <div className="wish-actions">
          <button type="button" className="btn-ghost" disabled={busy} onClick={() => setPricing(true)}>用表格试算费用</button>
          <small>不派工，不保存报价</small>
        </div>}
      {error && <p role="alert">{error}</p>}
      <div className="wish-actions">
        <button type="button" className="btn-ghost" disabled={busy} onClick={() => m.setMode("idle")}>取消</button>
        {muse && !!brief && <button type="button" className="btn-ghost" disabled={!ready || m.org.busy}
          onClick={() => void askMuse()}>{canAsk ? "问 Muse" : "写给 Muse"}</button>}
        {m.discussions && !discussionOnly && <button type="button" className="btn-ghost" disabled={!ready}
          aria-keyshortcuts="Control+Enter Meta+Enter" title="仅讨论（Ctrl + Enter 或 ⌘ + Enter）" onClick={() => void submit(true)}>仅讨论</button>}
        <button type="submit" className={m.personalSpace&&m.org.usage?.alternate&&(brief||m.orderTarget||m.orderIntent)?"btn-ghost":"btn-primary"} disabled={busy || (!browse && !ready) || (discussionOnly && !m.discussions)}
          aria-keyshortcuts={m.personalSpace ? "Control+Enter Meta+Enter" : undefined}>
          {busy ? (m.personalSpace ? "保存中…" : "核对中…") : discussionOnly ? "仅讨论" : browse ? (target ? "查看任务" : "返回全部任务") : authorized ? "开始办理" : "交给绽"}
        </button>
      </div>
    </form>
  </>;
}

function hint(item: Topic, choiceShown: boolean) {
  if (item.hidePreview) return "打开详情可查看原话和做法。";
  if (item.status === "withdrawn") return "双击可回看记录，已撤回的讨论不能修改。";
  if (item.status === "paused") return "双击可打开这次讨论，随时能继续。";
  if (item.needsReview) return "选择的依据有变化，双击看看发生了什么。";
  if (item.selected) return choiceShown ? "双击可继续讨论。" : "上次考虑了「" + item.selected + "」，双击可继续讨论。";
  return "双击查看原话和后续记录。";
}

export function WishList({ m, recent = false }: Props & { recent?: boolean }) {
  const {items: all, error, load} = m.topics;
  const [filter, setFilter] = useState("");
  const search = useRef<HTMLInputElement>(null);
  const [focused, setFocused] = useState(false);
  const returnFocus = useRef<HTMLButtonElement | null>(null);
  useLayoutEffect(() => {
    if (m.mode !== "idle") return;
    returnFocus.current?.focus({preventScroll: true});
    returnFocus.current = null;
  }, [m.mode]);
  const openDiscussion = (id: string, button: HTMLButtonElement) => {
    if (m.isMainInert) return;
    returnFocus.current = button;
    m.setSheetTarget({kind: "discussion", id});
    m.setMode("sheet");
  };
  useEffect(() => { setFilter(""); setFocused(false); }, [m.discussions, recent]);
  const term = recent ? "" : searchText(filter);
  const {items, choices} = useMemo(() => {
    const choices = new Map<string, string>();
    const items = recent ? all.filter(t => t.status === "open").slice(0, 3) : all.filter(t => {
      const choice = term ? matchedChoice(t, term)
        : !t.hidePreview && t.status === "open" && t.needsReview === false ? t.selected : null;
      if (choice) choices.set(t.id, choice);
      return !term || choice || searchText(topicTitle(t)).includes(term);
    });
    return {items, choices};
  }, [all, recent, term]);
  const shown = useMemo(() => items.filter(t => t.status === "open" && !t.hidePreview), [items]);
  const followUps = m.projectShelf?.mode === "personal" ? m.projectShelf.followUps : undefined;
  const reader = m.discussions && !m.isMainInert && m.mode === "idle" && !error && shown.length ? followUps : undefined;
  const orders = useIdeaOrders(reader, shown, !!term);
  if (!m.discussions) return null;
  if (error) return <div className="section-meta" role="alert">{error}<button onClick={load}>重新查看</button></div>;
  // While a fresh request is pending, keep only the user's search control.
  // The invalidated results must disappear immediately, including their counts.
  const refreshing = m.topics.loading && (focused || !!filter);
  const assigned = shown.filter(t => orders?.byTopic.has(t.id));
  const other = shown.filter(t => !orders?.byTopic.has(t.id));
  const uncertain = followUps && (!orders || orders.incomplete);
  const open = uncertain ? [] : other;
  const groups: [string, Topic[]][] = recent
    ? [["最近的想法", items]]
    : [["已交办", assigned], ["交办记录待核对", uncertain ? other : []],
      ["需要再想想", open.filter(t => t.needsReview)], ["还在考虑", open.filter(t => !t.needsReview && !t.selected)],
      ["有了选择", open.filter(t => !t.needsReview && t.selected)], ["已隐藏预览", items.filter(t => t.hidePreview && t.status === "open")],
      ["暂时放下", items.filter(t => t.status === "paused")],
      ["已撤回", items.filter(t => t.status === "withdrawn")]];
  return <>
    {!recent && (all.length > 0 || refreshing) && <div className="wish-filter" role="search" aria-label="想法">
      <input ref={search} type="search" placeholder="搜标题或已选做法" autoComplete="off"
        onFocus={() => setFocused(true)} onBlur={() => setFocused(false)}
        aria-label="搜索想法标题或已选做法" value={filter} onChange={e => setFilter(e.currentTarget.value)} />
      {filter && <button type="button" className="btn-ghost" onClick={() => {
        setFilter("");
        search.current?.focus();
      }}>清除搜索</button>}
      <span role="status">{refreshing ? "正在更新想法…" :
        term && (items.length ? "找到 " + items.length + " 条想法" : "没有匹配的想法，换几个字试试。")}</span>
    </div>}
    {m.projectShelf?.mode === "personal" && (m.projectShelf.watch || m.projectShelf.unavailable) && !recent && m.mode === "idle" && <div className="wish-actions">
      <button type="button" className="btn-ghost" ref={m.shelfButton} aria-haspopup="dialog" onClick={m.openShelf}>工程项目</button>
      {m.projectShelf.unavailable
        ? <small role="alert">上次没能打开工程。若刚交办过，请先从原话查工单，再到「工程项目」重开原工程。请勿重复新建或交办。</small>
        : !m.projectShelf.watch && <small>修订文字或委托维护源码</small>}
      {m.projectShelf.watch && <small>有续办记录，打开查看进展</small>}
    </div>}
    {!m.personalSpace && !recent && m.mode === "idle" && !all.length && !m.topics.loading && <article className="card">
      <h3 className="card-title">还没想好，也可以先说说。</h3>
      <p className="card-desc">可以先聊想法，再比较不同做法。选择只在这次讨论里有效。</p>
      <button type="button" className="btn-ghost" onClick={() => m.setMode("input")}>写下想法</button>
    </article>}
    {shown.length > 0 && reader && !orders && <p className="card-desc" role="status">正在核对交办记录…</p>}
    {shown.length > 0 && orders?.incomplete && <p role="alert" className="card-desc">{incompleteOrders}</p>}
    {groups.map(([label, rows]) => !rows.length ? null : <section className="mv9-task-section" key={label}>
      <h2 className="mv9-section-label">{label}{!recent && <span>（{rows.length}）</span>}</h2>
      <div className="view-panel is-active">{rows.map(t => <Fragment key={t.id}>
        <button type="button"
          className={"card wish-row" + (m.expandedId === t.id ? "" : " is-collapsed")}
          aria-expanded={m.expandedId === t.id} aria-haspopup="dialog"
          onClick={e => {
            if (e.detail === 0) openDiscussion(t.id, e.currentTarget);
            else m.handleCardTap("discussion", t.id);
          }}>
          <span className="card-compact-row"><span className="card-compact-title">{topicTitle(t)}</span></span>
          {m.expandedId === t.id && orders?.byTopic.get(t.id)?.map(item => <OrderSummary key={item.id} item={item} />)}
          {m.expandedId === t.id && choices.has(t.id) && <span className="card-compact-row">
            <span className="card-desc">已选「<bdi>{choices.get(t.id)}</bdi>」</span>
          </span>}
          {m.expandedId === t.id && <span className="card-desc">{hint(t, choices.has(t.id))}</span>}
        </button>
        {m.expandedId === t.id && <button type="button" className="btn-ghost wish-open"
          aria-haspopup="dialog" disabled={m.isMainInert}
          onClick={e => openDiscussion(t.id, e.currentTarget)}>查看讨论</button>}
      </Fragment>)}</div>
    </section>)}
    {recent && all.length > 0 && <button type="button" className="btn-ghost" onClick={() => {
      m.setSpace("decisions"); m.setExpandedId(null);
    }}>查看全部想法</button>}
  </>;
}
