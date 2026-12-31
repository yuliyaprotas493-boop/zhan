import { useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState, useSyncExternalStore } from "react";
import type { CommissionSource, ProjectFollowUp, VersionRef } from "../projectShelf";
import { acceptedVersion, sameVersion } from "./ProjectVersion";
import { useTopics } from "./discussions";
import { useWishDraft } from "./useWishDraft";
import { matchedChoice, searchText, topicTitle } from "./plainText";
import { adaptFactsToV9, defaultChatThreads } from "./adapters";
import { useMuseV9Actions } from "./useMuseV9Actions";
import {
  formatNowTime,
  loadV9ChatThreads,
  loadV9Prefs,
  parseQuickInput,
  safeCopyText,
  saveV9ChatThreads,
  saveV9Prefs,
} from "./storage";
import type {
  V9ChatMessage,
  V9ChatThread,
  V9Decision,
  V9Mode,
  V9Prefs,
  V9QuoteAttachment,
  V9QuoteKind,
  V9ReturnOrigin,
  V9SheetTarget,
  V9Space,
} from "./types";
import type { MuseV9ShellProps } from "./shellProps";
import { useOrganization } from "./useOrganization";

const splitScreen = typeof window === "undefined" ? undefined : window.matchMedia("(min-width: 880px)");
const watchWidth = (fn:() => void) => {
  splitScreen?.addEventListener("change",fn);
  return () => splitScreen?.removeEventListener("change",fn);
};

export function useMuseV9State(props: MuseV9ShellProps) {
  const { facts, personalSpace, members, discussions } = props;
  // A personal space cannot inherit execution callbacks or offers from a project.
  const { view, onIntent, approved, duplicateObjective, handoverObjective, reviewObjective, reviewQuestions,
    trialNoSigner, costScope, remainingObjectives, development, inventorySize } = personalSpace ? {} : props;
  const adapted = useMemo(() => adaptFactsToV9(facts, view, development?.commissioned), [facts, view, development?.commissioned]);

  const [mode, setMode] = useState<V9Mode>("idle");
  const personalIntake = development?.commissioned && adapted.isLiveBackend && onIntent
    ? props.personalIntake : undefined;
  const [picker, setPicker] = useState<{ client: NonNullable<MuseV9ShellProps["personalIntake"]>; fromComposer: boolean }>();
  const intakePicker = mode === "input" && picker?.client === personalIntake ? picker : undefined;
  useLayoutEffect(() => {
    // A closed composer or a new grant must never restore an old personal preview.
    if (picker && !intakePicker) setPicker(undefined);
  }, [picker, intakePicker]);
  const choosePersonal = () => {
    if (!personalIntake || picker) return;
    setPicker({ client: personalIntake, fromComposer: mode === "input" });
    setMode("input");
  };
  const closePersonal = () => {
    setPicker(undefined);
    if (!intakePicker?.fromComposer) setMode("idle");
  };
  const [space, setSpace] = useState<V9Space>("decisions");
  // Auxiliary surfaces belong to the new directory, never to a wheel node.
  const [surface,setSurface] = useState<"home"|"organization"|"dispatch"|"routine"|"external"|"records"|"evidence"|"inbox">("home");
  const organization = space==="global" && surface==="organization";
  useEffect(() => {
    if (surface==="organization" && space!=="global" || (surface==="dispatch" || surface==="routine" || surface==="external") && space!=="tasks" ||
        (surface==="records" || surface==="evidence") && space!=="deliverables" || surface==="inbox" && space!=="decisions") setSurface("home");
  }, [surface,space]);
  const [taskMode,setTaskMode]=useState<"清单"|"队列"|"谁等谁">("清单");
  useEffect(()=>{if (space!=="tasks") setTaskMode("清单");},[space]);
  const wide = useSyncExternalStore(watchWidth, () => !!splitScreen?.matches, () => false);
  const split = organization && wide && !!members && !!discussions && adapted.isLiveBackend;
  const [crewSlot,setCrewSlot] = useState<HTMLDivElement|null>(null);
  const org = useOrganization(adapted.isLiveBackend ? members : undefined, !!discussions,
    mode === "ai_book" || (split && mode === "idle"),!!personalSpace,props.recheckPersonal,props.discussionView);
  useEffect(() => {
    if (personalSpace) { setSpace("decisions"); setSurface("home"); }
  },[personalSpace]);
  const [savedPrefs, setPrefs] = useState<V9Prefs>(loadV9Prefs);
  const theme = useSyncExternalStore(
    savedPrefs.theme ? skipSystemTheme : subscribeSystemTheme,
    () => savedPrefs.theme ?? (darkMode?.matches ? "dark" : "light"),
    () => savedPrefs.theme ?? "light",
  );
  const prefs = { ...savedPrefs, theme, followsSystem: savedPrefs.theme === undefined };
  const [decisions, setDecisions] = useState<V9Decision[]>(adapted.decisions);
  const [tasks, setTasks] = useState(adapted.tasks);
  const [deliverables, setDeliverables] = useState(adapted.deliverables);

  useEffect(() => {
    if (approved || development) { setSpace("tasks"); setMode("idle"); }
  }, [approved, Boolean(development)]);

  // Sync live backend updates when connected
  useEffect(() => {
    setDecisions(adapted.decisions);
    setTasks(adapted.tasks);
    setDeliverables(adapted.deliverables);
  }, [adapted]);

  useEffect(() => {
    // System changes and density edits must never pin an automatic theme.
    saveV9Prefs(savedPrefs);
  }, [savedPrefs]);

  // 3-Stage Dynamic Island state: default Stage 1 collapsed (null)
  const [expandedId, setExpandedId] = useState<string | null>(null);
  const [bloomId, setBloomId] = useState<string | null>(null);
  const [deckFrontId, setDeckFrontId] = useState<string | null>(decisions[0]?.id ?? null);
  const [sheetTarget, setSheetTarget] = useState<V9SheetTarget | null>(null);
  const [returnOrigin, setReturnOrigin] = useState<V9ReturnOrigin>({ space: "decisions", scrollTop: 0 });

  // Drawer & quick input
  const [memberFocus, setMemberFocus] = useState<string | null>(null);
  const [fromBook, setFromBook] = useState(false);
  const profileReturn = mode==="drawer" && memberFocus!==null && fromBook && org.enabled;
  useEffect(()=>{
    if (mode!=="drawer" || memberFocus===null) setFromBook(false);
  },[mode,memberFocus]);
  const menuButton = useRef<HTMLButtonElement>(null);
  const menuSession = useRef<{ space: V9Space; returnFocus: boolean } | null>(null);
  const openDockMenu = () => {
    menuSession.current = { space, returnFocus: false };
    setMemberFocus(null);
    setMode("drawer");
  };

  const projectShelf = adapted.isLiveBackend && (personalSpace
    ? props.projectShelf?.mode === "personal"
    : development?.commissioned && props.projectShelf?.mode === "project") ? props.projectShelf : undefined;
  // WorkbenchApp reads the selected order. Consume this initial target once,
  // and never take over a page the owner has already navigated away from.
  const focusGoal = projectShelf?.mode === "project" ? projectShelf.focusGoal : undefined;
  const focused = useRef(false);
  useEffect(() => {
    if (!focusGoal || focused.current) return;
    if (mode !== "idle" || sheetTarget || (view && view.id !== focusGoal)) {
      focused.current = true;
      return;
    }
    if (view?.id !== focusGoal || !tasks.some(t => t.remoteId === focusGoal)) return;
    focused.current = true;
    setSpace("tasks");
    setSheetTarget({kind:"task", id:"live-ws-" + focusGoal});
    setMode("sheet");
  }, [focusGoal, mode, sheetTarget, view, tasks]);

  const accepted = view && adapted.tasks.some(t => t.remoteId === view.id)
    ? acceptedVersion(projectShelf, development, view) : undefined;
  const shelfButton = useRef<HTMLButtonElement>(null);
  const [shelf, setShelf] = useState<{
    client: NonNullable<typeof projectShelf>; fromMenu: boolean; fromDetail?: V9SheetTarget;
    order?: ProjectFollowUp; version?: VersionRef; commission?: CommissionSource; owner?: typeof discussions;
  }>();
  const activeShelf = mode === "sheet" && !sheetTarget && shelf?.client === projectShelf &&
    (!shelf?.commission || (discussions && shelf.owner === discussions && projectShelf?.mode === "personal" &&
      (shelf.commission.target === "engineering" ? projectShelf.delegate : projectShelf.commission))) &&
    (!shelf?.order || discussions) && (!shelf?.version || sameVersion(shelf.version, accepted)) ? projectShelf : undefined;
  const beginShelf = (options: Pick<NonNullable<typeof shelf>, "order" | "version" | "commission"> = {},
                      fromDetail?: V9SheetTarget) => {
    if (!projectShelf) return;
    setShelf({client: projectShelf, ...options, owner: discussions, fromMenu: mode === "drawer",
      fromDetail: fromDetail ?? (mode === "sheet" && (options.version || sheetTarget?.kind === "discussion") ? sheetTarget : undefined)});
    setSheetTarget(null);
    setMode("sheet");
  };
  const openShelf = () => beginShelf();
  const inspectOrder = (row: ProjectFollowUp) => {
    if (projectShelf?.mode === "personal" && projectShelf.followUps && discussions &&
        mode === "sheet" && sheetTarget?.kind === "discussion" && sheetTarget.id === row.topicId)
      beginShelf({order:row});
  };
  const closeShelf = () => {
    if (shelf?.fromDetail && shelf.client === projectShelf) setSheetTarget(shelf.fromDetail);
    else if (shelf?.fromMenu) openDockMenu();
    else setMode("idle");
  };
  useLayoutEffect(() => {
    if (!shelf || activeShelf) return;
    setShelf(undefined);
    if (mode === "sheet" && !sheetTarget) setMode("idle");
    if (mode === "drawer" || mode === "idle") (shelfButton.current ?? menuButton.current)?.focus({preventScroll:true});
  }, [activeShelf, shelf, mode, sheetTarget]);

  // The dock unmounts while the drawer is open. Resolve the new button only
  // after commit, and discard the request on navigation or any other exit.
  useLayoutEffect(() => {
    const origin = menuSession.current;
    if (mode === "drawer" && origin?.space === space) return;
    menuSession.current = null;
    if (mode === "idle" && origin?.returnFocus && origin.space === space) {
      menuButton.current?.focus({ preventScroll: true });
    }
  }, [mode, space]);

  const [drawerQuery, setDrawerQuery] = useState("");
  const [quickText, setQuickText] = useState("");
  const [submittedOrder,setSubmittedOrder]=useState<string>();
  const [orderIntent,setOrderIntent]=useState(false);
  const openOrder=()=>{setOrderIntent(true);setMode("input")};
  const [orderTarget,setOrderTarget]=useState<import("./localGoals").OrderTarget>();
  const [orderMethod,setOrderMethod]=useState<import("./localGoals").PrivateMethod>();
  const [hidePreview, setHidePreview] = useState(false);
  useEffect(()=>{if(mode!=="input"||hidePreview){setOrderIntent(false);setOrderMethod(undefined);setOrderTarget(undefined)}},[mode,hidePreview]);
  const draftSaved = useWishDraft(!!discussions, hidePreview, quickText, setQuickText);
  const normQuery = searchText(drawerQuery);
  const search = mode === "drawer" && memberFocus === null && adapted.isLiveBackend ? normQuery : "";
  const topics = useTopics(discussions, facts?.readAt,
    !!search || (mode === "idle" && (space === "decisions" || space === "tasks" || space === "global")), search);
  useEffect(() => { setDrawerQuery(""); }, [discussions, mode]);

  // AI Book (Page 0 创作 / Page 1 对话 / Page 2 脉络)
  const [bookPage, setBookPage] = useState(1);
  const bookPagerRef = useRef<HTMLDivElement | null>(null);
  const bookUserSwipedRef = useRef(false);
  const scrollRef = useRef<HTMLDivElement | null>(null);

  // Dot Chat state (persisted in localStorage)
  const registeredBook = useRef(false);
  if (members) registeredBook.current = true;
  const [threads, setThreads] = useState<V9ChatThread[]>(() => members ? defaultChatThreads() : loadV9ChatThreads(defaultChatThreads()));
  const [activeThreadId, setActiveThreadId] = useState<string>(() => threads[0]?.id ?? "th-main");
  const [chatInput, setChatInput] = useState("");
  const unsavedText = !!(chatInput || quickText || org.hasDraft);
  useEffect(() => {
    if (!unsavedText) return;
    // A same-session reload can recover ordinary wishes, leaving the page may lose them.
    const warn = (event: BeforeUnloadEvent) => {
      event.preventDefault();
      event.returnValue = true;
    };
    window.addEventListener("beforeunload", warn);
    return () => window.removeEventListener("beforeunload", warn);
  }, [unsavedText]);
  const [pendingQuotes, setPendingQuotes] = useState<V9QuoteAttachment[]>([]);
  const [replyTarget, setReplyTarget] = useState<V9ChatMessage | null>(null);
  const [showTimestamps, setShowTimestamps] = useState(false);

  useEffect(() => {
    if (!registeredBook.current && threads.some(t => t.messages.length)) saveV9ChatThreads(threads);
  }, [threads]);

  // Long-press context menus (cards + chat messages)
  const [cardCtx, setCardCtx] = useState<{ kind: V9QuoteKind; id: string; title: string; sub: string; inSheet: boolean } | null>(null);
  const [msgCtx, setMsgCtx] = useState<V9ChatMessage | null>(null);
  const pressTimerRef = useRef<number | null>(null);
  const pressStartRef = useRef<{ x: number; y: number } | null>(null);
  const pendingTapRef = useRef<{ id: string; time: number; timer: number | null } | null>(null);
  const modeSeqRef = useRef(0);

  // Toast with optional undo callback
  const [toast, setToast] = useState<{ text: string; undo?: () => void } | null>(null);
  const toastTimerRef = useRef<number | null>(null);
  const showToast = useCallback((text: string, undo?: () => void) => {
    if (toastTimerRef.current) window.clearTimeout(toastTimerRef.current);
    setToast({ text, undo });
    toastTimerRef.current = window.setTimeout(() => setToast(null), 3200);
  }, []);

  const activeThread = useMemo(
    () => threads.find((t) => t.id === activeThreadId) ?? threads[0],
    [threads, activeThreadId],
  );

  // Deterministic book pager landing (bypasses CSS smooth & snap race)
  const forceBookPage = useCallback((target: number) => {
    const pager = bookPagerRef.current;
    setBookPage(target);
    if (!pager) return;
    void pager.offsetWidth;
    const w = pager.clientWidth;
    if (w <= 0) return;
    const prevSnap = pager.style.scrollSnapType;
    pager.style.scrollSnapType = "none";
    // scrollLeft follows inherited smooth scrolling. A quick tap could hit
    // the outgoing page while focus and inert already belonged to the next.
    pager.scrollTo({left:target*w,behavior:"instant"});
    void pager.offsetWidth;
    pager.style.scrollSnapType = prevSnap;
  }, []);

  const enterAiBook = useCallback(
    (sourceSpace: V9Space, page=1) => {
      modeSeqRef.current += 1;
      const seq = modeSeqRef.current;
      bookUserSwipedRef.current = false;
      setReturnOrigin({ space: sourceSpace, scrollTop: scrollRef.current?.scrollTop ?? 0 });
      setMode("ai_book");
      if (personalSpace && !org.enabled) return;
      requestAnimationFrame(() => {
        if (modeSeqRef.current !== seq) return;
        forceBookPage(page);
        requestAnimationFrame(() => {
          if (modeSeqRef.current !== seq || bookUserSwipedRef.current) return;
          forceBookPage(page);
        });
      });
    },
    [forceBookPage, personalSpace, org.enabled],
  );

  const quoteIntoChat = useCallback(
    (kind: V9QuoteKind, title: string) => {
      const clean = title.trim();
      const short = clean.length > 16 ? clean.slice(0, 16) + "…" : clean;
      if (org.enabled) {
        if (!org.current) { showToast("请等对话加载完成。"); return; }
        if (org.busy || org.pending) { showToast("请先核对上一条消息，再添加引用。"); return; }
        const titles = org.draft.titles ?? [];
        if (!titles.includes(clean)) org.edit({titles:[...titles,clean]});
      } else if (registeredBook.current) {
        showToast("暂时无法核对对话权限，请恢复连接后再引用。");
        return;
      } else {
        setPendingQuotes(prev => prev.some(q => q.title === short) ? prev : [...prev,{kind,title:short}]);
      }
      setCardCtx(null);
      setSheetTarget(null);
      enterAiBook(space);
    },
    [enterAiBook, space, org, showToast],
  );

  // Bind before the drawer can receive its first Escape.
  useLayoutEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      // A just-submitted dialog can disable or replace the focused control.
      // Even if Escape lands on the body, leave cancellation to the dialog.
      if (e.key !== "Escape" || e.defaultPrevented || e.isComposing || activeShelf || org.panel) return;
      if (cardCtx) {
        setCardCtx(null);
        return;
      }
      if (msgCtx) {
        setMsgCtx(null);
        return;
      }
      if (replyTarget) {
        setReplyTarget(null);
        return;
      }
      if (mode === "sheet" && document.querySelector(".mv9-app .focus-sheet [data-protect-draft]")) return;
      if (profileReturn) {
        setMode("ai_book");
        return;
      }
      if (mode !== "idle") {
        if (mode === "drawer" && menuSession.current) menuSession.current.returnFocus = true;
        setMode("idle");
        setSheetTarget(null);
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [cardCtx, msgCtx, replyTarget, mode, activeShelf, profileReturn, org.panel]);

  // Long-press helpers (cancels cleanly on >10px scroll/swipe)
  const cancelPress = useCallback(() => {
    if (pressTimerRef.current) {
      window.clearTimeout(pressTimerRef.current);
      pressTimerRef.current = null;
    }
    pressStartRef.current = null;
  }, []);

  const startCardLongPress = useCallback(
    (e: React.TouchEvent, item: { kind: V9QuoteKind; id: string; title: string; sub: string; inSheet: boolean }) => {
      if (e.touches.length !== 1) return;
      cancelPress();
      const t = e.touches[0];
      pressStartRef.current = { x: t.clientX, y: t.clientY };
      pressTimerRef.current = window.setTimeout(() => {
        pressTimerRef.current = null;
        if (navigator.vibrate) {
          try { navigator.vibrate(10); } catch { /* ignore */ }
        }
        setCardCtx(item);
      }, 400);
    },
    [cancelPress],
  );

  const moveCardLongPress = useCallback(
    (e: React.TouchEvent) => {
      if (!pressStartRef.current || !pressTimerRef.current || e.touches.length !== 1) return;
      const t = e.touches[0];
      if (Math.hypot(t.clientX - pressStartRef.current.x, t.clientY - pressStartRef.current.y) > 10) {
        cancelPress();
      }
    },
    [cancelPress],
  );

  // Keep the first tap pending for the entire double-tap interval.
  const handleCardTap = useCallback((kind: V9SheetTarget["kind"], id: string) => {
    const now = performance.now();
    const pending = pendingTapRef.current;
    if (pending && pending.id === id && now - pending.time <= 280) {
      if (pending.timer) window.clearTimeout(pending.timer);
      pendingTapRef.current = null;
      setSheetTarget({ kind, id });
      setMode("sheet");
      return;
    }
    if (pending?.timer) window.clearTimeout(pending.timer);
    const timer = window.setTimeout(() => {
      pendingTapRef.current = null;
      setExpandedId((curr) => {
        const next = curr === id ? null : id;
        if (next) {
          setBloomId(next);
          window.setTimeout(() => setBloomId((b) => (b === next ? null : b)), 380);
        }
        return next;
      });
    }, 280);
    pendingTapRef.current = { id, time: now, timer };
  }, []);

  const { toggleClause, commitDecision, holdDecision, submitQuickInput, openGoal, runTaskAction } = useMuseV9Actions({
    onIntent,
    adaptedLive: adapted.isLiveBackend,
    quickText,
    setQuickText,
    setMode,
    setSpace,
    setDecisions,
    setTasks,
    showToast,
  });

  // Dot Chat send + streaming
  const sendChatMessage = useCallback(() => {
    const text = chatInput.trim();
    if (!text && pendingQuotes.length === 0) return;
    const finalText = text || "请结合引用内容给建议";
    const quotes = pendingQuotes.slice();
    const replyQuote = replyTarget ? replyTarget.text.slice(0, 24) : null;
    const userMsg: V9ChatMessage = {
      id: `m-u-${Date.now().toString(36)}`,
      role: "user",
      text: finalText,
      time: formatNowTime(),
      attachments: quotes.length > 0 ? quotes : undefined,
      quote: replyQuote,
      reactions: [],
    };
    // 不模拟 Muse 回复：只保留用户自己发出的内容。
    setThreads((prev) =>
      prev.map((t) =>
        t.id === activeThread.id
          ? { ...t, updatedAt: Date.now(), messages: [...t.messages, userMsg] }
          : t,
      ),
    );
    setChatInput("");
    setPendingQuotes([]);
    setReplyTarget(null);
  }, [activeThread.id, chatInput, pendingQuotes, replyTarget]);

  const toggleReaction = useCallback((msgId: string, emoji: string) => {
    setThreads((prev) =>
      prev.map((t) =>
        t.id !== activeThread.id
          ? t
          : {
              ...t,
              messages: t.messages.map((m) => {
                if (m.id !== msgId) return m;
                const list = m.reactions ?? [];
                return { ...m, reactions: list.includes(emoji) ? list.filter((x) => x !== emoji) : [...list, emoji] };
              }),
            },
      ),
    );
    setMsgCtx(null);
  }, [activeThread.id]);

  // Deck ordering for 裁决
  const orderedDecisions = useMemo(() => {
    if (decisions.length <= 1) return decisions;
    const idx = Math.max(0, decisions.findIndex((d) => d.id === deckFrontId));
    return [...decisions.slice(idx), ...decisions.slice(0, idx)];
  }, [decisions, deckFrontId]);

  const frontIdx = Math.max(0, decisions.findIndex((d) => d.id === deckFrontId));
  const waitingForOwner = org.attention ? org.attention.context + org.attention.incidents + org.attention.channels + (org.attention.approvals??0) : 0;
  const ideasPending=topics.items.filter(item => item.status === "open" && !item.hidePreview && (!item.selected || item.needsReview)).length;
  const pendingCount = waitingForOwner + decisions.filter((d) => !d.committed).length + ideasPending;

  // Drawer search (whitespace-insensitive)
  const searchMatches = useMemo(() => {
    if (!normQuery) return [];
    const pool = [
      ...(search && discussions ? topics.items.filter(t => t.status === "open" || t.status === "paused") : []).map(t => ({
        kind: "discussion" as const, id: t.id, title: topicTitle(t), space: "decisions" as const,
        matchedChoice: matchedChoice(t, normQuery),
      })),
      ...decisions.map((d) => ({ kind: "decision" as const, id: d.id, title: d.title, space: "decisions" as const })),
      ...tasks.map((t) => ({ kind: "task" as const, id: t.id, title: t.title, space: "tasks" as const })),
      ...deliverables.map((d) => ({ kind: "deliverable" as const, id: d.id, title: d.title, space: "deliverables" as const })),
    ];
    return pool.filter(item => (item.kind === "discussion" && item.matchedChoice)
      || searchText(item.title).includes(normQuery));
  }, [normQuery, search, discussions, topics.items, decisions, tasks, deliverables]);

  const activeSheetDecision = sheetTarget?.kind === "decision" ? decisions.find((d) => d.id === sheetTarget.id) : null;
  const activeSheetTask = sheetTarget?.kind === "task" ? tasks.find((t) => t.id === sheetTarget.id) : null;
  const activeSheetDel = sheetTarget?.kind === "deliverable" ? deliverables.find((d) => d.id === sheetTarget.id) : null;


  const hasDraft = Boolean(quickText || chatInput || pendingQuotes.length || replyTarget || org.hasDraft ||
    org.busy || org.usage?.running || org.usage?.reserved);
  const chooseForWording = mode === "input" && !hasDraft && !hidePreview && discussions &&
    projectShelf?.mode === "personal" && projectShelf.commission?.prepare && !projectShelf.unavailable
    ? (source: CommissionSource) => {
        if (!source.target) beginShelf({commission: source}, {kind: "discussion", id: source.topicId});
      } : undefined;
  const giveIdea = projectShelf?.mode === "personal" && discussions &&
    mode === "sheet" && sheetTarget?.kind === "discussion" && !hasDraft
    ? (source: CommissionSource) => {
        if (sheetTarget.id === source.topicId && (source.target === "engineering" ? projectShelf.delegate : projectShelf.commission))
          beginShelf({commission:source});
      } : undefined;
  const startVersion = accepted && (activeSheetTask?.remoteId === accepted.goal ||
    activeSheetDel?.id === "live-del-" + accepted.goal) ? () => beginShelf({version:accepted}) : undefined;
  return {
    org, split, crewSlot, setCrewSlot, registeredBook:registeredBook.current, projectShelf, shelfButton, activeShelf, openShelf, closeShelf, inspectOrder, shelfOrder:shelf?.order,
    hasDraft, chooseForWording, commission: projectShelf?.mode === "personal" && projectShelf.commission ? giveIdea : undefined,
    delegate: projectShelf?.mode === "personal" && projectShelf.delegate ? giveIdea : undefined,
    shelfCommission:shelf?.commission, startVersion, gitVersion:startVersion ? accepted : undefined, shelfVersion:shelf?.version,
    personalSpace, personalIntake, intakePicker, choosePersonal, closePersonal,
    menuButton, openDockMenu, hidePreview, setHidePreview, draftSaved,
    setFromBook, profileReturn,organization,surface,setSurface,taskMode,setTaskMode,orderIntent,openOrder,orderMethod,setOrderMethod,orderTarget,setOrderTarget,submittedOrder,setSubmittedOrder,
    discussions, topics, waitingForOwner, ideasPending, memberFocus, setMemberFocus, members, lastRead: facts?.readAt, connectionNote: facts?.connection.note, view, onIntent, approved, duplicateObjective, handoverObjective, reviewObjective, reviewQuestions, trialNoSigner, costScope, remainingObjectives, development, inventorySize, adapted, mode, setMode, space, setSpace, prefs, setPrefs, decisions, setDecisions, tasks, setTasks, deliverables, setDeliverables, expandedId, setExpandedId, bloomId, setBloomId, deckFrontId, setDeckFrontId, sheetTarget, setSheetTarget, returnOrigin, setReturnOrigin, drawerQuery, setDrawerQuery, quickText, setQuickText, bookPage, setBookPage, bookPagerRef, bookUserSwipedRef, scrollRef, threads, setThreads, activeThreadId, setActiveThreadId, chatInput, setChatInput, pendingQuotes, setPendingQuotes, replyTarget, setReplyTarget, showTimestamps, setShowTimestamps, cardCtx, setCardCtx, msgCtx, setMsgCtx, pressTimerRef, pressStartRef, pendingTapRef, modeSeqRef, toast, setToast, toastTimerRef, showToast, activeThread, forceBookPage, enterAiBook, quoteIntoChat, cancelPress, startCardLongPress, moveCardLongPress, handleCardTap, toggleClause, commitDecision, holdDecision, submitQuickInput, openGoal, runTaskAction, sendChatMessage, toggleReaction, orderedDecisions, frontIdx, pendingCount, normQuery, searchMatches, activeSheetDecision, activeSheetTask, activeSheetDel,
  };
}

const darkMode = typeof window !== "undefined" ? window.matchMedia?.("(prefers-color-scheme: dark)") : undefined;

function subscribeSystemTheme(update: () => void) {
  darkMode?.addEventListener("change", update);
  return () => darkMode?.removeEventListener("change", update);
}

const skipSystemTheme = () => () => {};

export type MuseV9State = ReturnType<typeof useMuseV9State>;
