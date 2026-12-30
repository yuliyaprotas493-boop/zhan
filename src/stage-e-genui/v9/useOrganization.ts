import { useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState } from "react";
import { active, asTopic, ConversationError, newTopic, titleOf, type Post, type Quote, type ReplyMode,
  type LabelUpdate, type MessageMark, type RoomTool, type Room, type Summary, type Topic, type Turn, type Usage } from "./conversationClient";
import type { Department, Directory, MembersClient } from "./membersClient";
import type { DocumentRef } from "./seatDocuments";
import type { LessonReference } from "./memberLessons";
import { phaseNote } from "./deliveryJournal";
import { clearBookDraft, useBookDraft } from "./useWishDraft";
import { observeLine, readLine } from "../workbenchEvents";
import {useDeliveryBook} from "./useDeliveryBook";
import { readTranscript } from "./roomTranscript";

export type Lane = "最近" | "BOT" | "蜂群";
export type BoardTab = "members"|"todos"|"memory"|"handoff";
export type Panel = "new" | "group" | "regroup" | "swarm" | "history" | "outgoing" | "water" | "usage" | "departments" | "overview" | BoardTab;
type BoardWriting = {text:string;version:number;token:string};
type TodoWriting = BoardWriting & {person:string|null;key?:string;issueId?:string;source?:Pick<Quote,"turn"|"actor">};
type Editor = {submission?:{id:string;edited?:boolean}; text?:string; quote?:Quote; page?:string; to?:string; mode?:ReplyMode; titles?:string[];
  connection?:string|null; named?:string[];origin?:Post["origin"];lead?:string;
  expanded?:boolean; follow?:boolean; todo?:TodoWriting; memory?:BoardWriting};
type FeishuDraft={group:string;actor:string;text:string};
type Assembly = {title?:string; goal?:string; choice?:string[]; submitted?:string};
type Invitation = {id:string; title:string; choice:string[]; source?:Topic};
export type WritingTool = {room:string; name:"compare"|"files"|"templates"|"activity"|"learning"|"device"|"image"|"skills"|"marks"|"transfers"|"browser"|"pair";
  section?:"audit"|"replay"|"funding"|"search"|"health"|"snapshots";
  initial?:string; files?:File[]; actor?:string};
export const traceTool = (name?:WritingTool["name"]) => name === "activity" || name === "learning" || name === "device" || name==="marks" || name==="pair" || name==="browser";
type Notebook = {topic:Topic; draft:Editor};
export const hasWriting=(d:Editor)=>!!(d.text || d.origin || d.page || d.quote || d.titles?.length || d.todo || d.memory);
export const onlyDocument=(d:Editor)=>!!(d.page && !(d.text || d.titles?.length || d.quote || d.todo || d.memory));
type Books = Record<string, Notebook>;
type Log = {room:string; turns:Turn[]};
export const pendingSwarm = (p:Post) => !p.revision && p.kind==="swarm";

function combine(prior:Log|undefined, next:Log):Log {
  if (!prior || prior.room !== next.room) return {room:next.room, turns:next.turns};
  const all = new Map(prior.turns.map(t => [t.id, t]));
  for (const t of next.turns) all.set(t.id,t);
  return {room:next.room,turns:[...all.values()].sort((a,b) => a.turn-b.turn)};
}

export function useOrganization(client:MembersClient|undefined, allowed:boolean, visible:boolean,personal=false, recheck?:()=>void,discussionView?:string) {
  const [lane, setLane] = useState<Lane>("最近");
  const [core, setCore] = useState(false);
  const [panel, setPanel] = useState<Panel>();
  const [todoPerson,setTodoPerson] = useState("");
  const [todoTarget,locateTodo]=useState<{room:string;key:string;person:string}>();
  useEffect(()=>{ if (!panel) locateTodo(undefined); },[panel]);
  const openTodos = (actor="") => {setTodoPerson(actor);setPanel("overview");};
  const [query, setQuery] = useState("");
  const [roster, setRoster] = useState<{source:MembersClient;data:Directory|null}>();
  const directory=roster && roster.source===client ? roster.data : undefined;
  const [summary, setSummary] = useState<Summary>();
  const [attention,setAttention] = useState<{
    context:number; incidents:number; channels:number; approvals?:number|null; linked:boolean; partial:boolean;
  }>();
  const [focus, setFocus] = useState<Topic>();
  const [log, setLog] = useState<Log>();
  const [target, locate] = useState<{room:string;turn:number}>();
  const [windowLog, showWindow] = useState<Log>();
  const [books, setBooks] = useState<Books>({});
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [outbox, setOutbox] = useState<Record<string,Post>>({});
  const [assembly, setAssembly] = useState<Assembly>({});
  const assemble:typeof setAssembly=patch=>setAssembly(old=>{
    const next=typeof patch==="function" ? patch(old) : patch;
    return next===old || !next.submitted ? next : {...next,submitted:undefined};
  });
  const [feishuDraft,setFeishuDraft]=useState<FeishuDraft>();
  const [invitations,setInvitations] = useState<Record<string,Invitation>>({});
  const [tool, setTool] = useState<WritingTool>();
  const [reference, attach] = useState<{room:string;ref:DocumentRef|LessonReference}>();
  const restore = useCallback((raw:string) => {
    const snapshot = JSON.parse(raw);
    if (snapshot.version !== 1) return;
    setBooks(snapshot.books);
    setOutbox(snapshot.outbox);
    setAssembly(snapshot.assembly);
    setInvitations(snapshot.invitations ?? {});
    const draft=snapshot.feishuDraft;
    if (draft && typeof draft.group==="string" && draft.group.length<=160 &&
        typeof draft.actor==="string" && draft.actor.length<=128 &&
        typeof draft.text==="string" && draft.text.length<=4000)
      setFeishuDraft({group:draft.group,actor:draft.actor,text:draft.text});
    if (snapshot.active) setFocus(old => old ?? snapshot.active);
  },[]);
  const [refresh, bump] = useState(0);
  const checkWorkspace=useRef(recheck);
  checkWorkspace.current=recheck;
  const refreshNow = () => {
    if (personal && !api) checkWorkspace.current?.();
    bump(n => n+1);
  };
  const api = allowed ? client?.rooms : undefined;
  const seq = useRef(0);
  const saving = useRef(false);
  const epoch = useRef(0);
  const confirmed = !!api && !!summary;
  const rooms = confirmed ? summary.rooms : [];
  const bots = useMemo(() => !client || !directory ? [] : [
    ...directory.bots, ...directory.seats.map(s => ({
      id:s.founder,name:s.founderName,status:s.status,purpose:s.purpose,
    })),
  ],[client,directory]);
  const saved = rooms.find(r => r.id === focus?.id);
  const current = confirmed ? saved ?? focus : undefined;
  const pending = current && outbox[current.id];
  const pin = target && current?.id === target.room ? target : undefined;
  const feed = pin ? windowLog : log;
  const turns = current && current.id === feed?.room ? feed.turns : [];
  const draft:Editor = (current && books[current.id]?.draft) || {};
  const material=reference && reference.room===current?.id ? reference.ref : undefined;
  const put = useCallback((topic:Topic, patch:Partial<Editor>, sent?:Post) => {
    setBooks(old => {
      const next = {...old}, id = topic.id;
      if (sent) {
        // Reconciliation may finish after the user has edited or quoted a new message.
        const at = old[id]?.draft;
        if (at?.submission?.id!==sent.requestId) return old;
        const content = [at.titles?.map(t=>"「"+t+"」").join(" "),at.text].filter(Boolean).join("\n");
        if (at.submission.edited || content !== sent.text || at.quote?.turn !== sent.quote?.turn ||
            at.quote?.actor !== sent.quote?.actor || at.origin?.room !== sent.origin?.room ||
            at.origin?.turn !== sent.origin?.turn || at.origin?.actor !== sent.origin?.actor) {
          // This is new writing in a branch whose first turn is now confirmed.
          // Keep it intact, but never send the one-time origin on the next turn.
          const origin=sent.origin && at.origin?.room===sent.origin.room &&
            at.origin.turn===sent.origin.turn && at.origin.actor===sent.origin.actor ? undefined : at.origin;
          return {...old,[id]:{...old[id],draft:{...at,submission:undefined,origin}}};
        }
      }
      const value = {...old[id]?.draft, ...patch};
      if (sent) delete value.submission;
      else if (value.submission && !patch.submission &&
               ["text","titles","quote","origin","to","named","mode","connection","lead","follow"].some(field=>field in patch))
        value.submission={...value.submission,edited:true};
      if (!value.quote) {
        delete value.follow;
        // A return path is exclusive to the specific quoted reply.
        if(value.mode==="roundtrip"){delete value.mode;delete value.to}
      }
      // Clearing the field to rewrite a passage doesn't change which room it
      // belongs to. Only confirmation or the explicit unlink control ends it.
      if (sent) { delete value.expanded; delete value.origin; }
      if (!value.text && !value.quote && !value.titles?.length) delete value.lead;
      if (hasWriting(value) || value.mode || value.to || value.expanded)
        next[id] = {topic:asTopic(topic), draft:value};
      else delete next[id];
      return next;
    });
  },[]);
  const edit = (patch:Partial<Editor>) => {
    if (!current) return;
    if (material && (("to" in patch && patch.to!==material.actor) || (patch.mode && patch.mode!=="ask") || patch.follow))
      attach(undefined);
    // A draft started as a local note stays local across another tab's
    // connection or budget change. Bind new writing to the visible grant.
    if ((patch.text || patch.quote || patch.titles?.length) && !draft.text && !draft.quote && !draft.titles?.length)
      patch = {lead:saved?.lead, connection:summary?.usage.model ? summary.usage.revision : null,...patch};
    put(current,patch);
  };
  const firstDraft = Object.values(books).find(({draft:d}) => hasWriting(d));
  const unsettled = Object.values(outbox);
  // The receipt being checked may belong to a different room from the first
  // unsent draft. Bind the label and the action to the very same object.
  const nextItem:Post|Notebook|undefined = unsettled.at(0) ?? firstDraft;
  const itemLabel = (item:Post|Notebook) => {
    const pending = "room" in item;
    const topic = pending ? {...item,id:item.room} : item.topic;
    const linked = pending ? item.origin : item.draft.origin;
    const room = rooms.find(r=>r.id===topic.id);
    const alias = topic.kind==="direct" && room?.alias;
    const name = titleOf(alias ? topic : room ?? topic,bots);
    return (linked || room?.branch ? "另聊 · " : "")+name+(alias ? " · "+alias : "");
  };
  const invitationKey = panel === "regroup" && current ? current.id : "new";
  const invitation = confirmed ? invitations[invitationKey] : undefined;
  const invite = (value?:Invitation) => setInvitations(old=>{
    const next = {...old};
    if (value) next[invitationKey] = value;
    else delete next[invitationKey];
    return next;
  });
  const preparing = Object.values(invitations)[0];
  const hasDraft = !!(nextItem || assembly.title || assembly.goal || assembly.choice || preparing);
  // A confirmed @-selection can leave an empty editor. Keep the room's
  // routing on reload without advertising an empty message as unfinished.
  const hasRoute = Object.values(books).some(({draft:d})=>d.mode || d.to);
  const {saved:encrypted,recovery,retry,scope,warning:draftWarning,acknowledge:checkDraft} = useBookDraft(confirmed,hasDraft || hasRoute || feishuDraft ?
    JSON.stringify({version:1, books, outbox, assembly, invitations, feishuDraft, active:current && asTopic(current)}) : "",restore,discussionView);
  const enabled=confirmed && recovery==="ready";
  const settle = (room:string,requestId:string) => setOutbox(old => {
    if (old[room]?.requestId!==requestId) return old;
    const copy = {...old};
    delete copy[room];
    return copy;
  });
  const reload = useCallback((cause:unknown) => {
    if (cause instanceof ConversationError && cause.denied) {
      // A dialogue request can observe withdrawal before the shell's event
      // stream does. A fast regrant must not bring back private local edits.
      clearBookDraft();
      checkWorkspace.current?.();
      attach(undefined);
      setBooks({});
      setOutbox({});
      assemble({});
      setInvitations({});
      setFeishuDraft(undefined);
      setFocus(undefined);
      setTodoPerson("");
      seq.current++;
      epoch.current++;
      saving.current = false;
      setBusy(false);
      setSummary(undefined);
      setLog(undefined);
      setPanel(undefined);
      setTool(undefined);
      showWindow(undefined);
      locate(undefined);
      setQuery("");
    }
    setError(cause instanceof ConversationError ? cause.message : "暂时无法读取对话，请重试。");
  },[]);
  const complete=(post:Post)=>{
    const previous=books[post.room];
    if (post.mode!=="lookup" && previous)
      put(previous.topic,{text:"",quote:undefined,titles:undefined},post);
    const bound=post.document ?? post.lesson;
    if (bound && previous?.draft.submission?.id===post.requestId) attach(old=>old?.room===post.room && old.ref.seal===bound.seal ? undefined : old);
    if (post.room===current?.id) setError(prev=>Object.values(phaseNote).includes(prev) ? "" : prev);
    if (pendingSwarm(post))
      setAssembly(old=>old.submitted===post.requestId && old.goal===post.text && (!old.title || old.title.trim()===post.title) &&
        (!old.choice || old.choice.join()===post.people.join()) ? {} : old);
    settle(post.room,post.requestId);
    refreshNow();
  };
  const delivery=useDeliveryBook(personal,enabled ? scope : undefined,api,{
    pending:post=>setOutbox(old=>old[post.room] ? old : {...old,[post.room]:post}),
    complete,issue:reload,
  });
  const ticket=delivery.entries.find(t=>t.post.requestId===pending?.requestId);
  useEffect(()=>{
    if (!api || !scope || !enabled || saving.current) return;
    let live=true;
    // A sibling may replace a delivered ticket with a later one while this tab sleeps.
    // Keep the original id locked until its exact receipt (or return) is proven.
    // A later revision in the same room is never itself evidence of delivery.
    for (const item of delivery.entries) {
      const staged=outbox[item.post.room];
      if (!staged) continue;
      if (staged.requestId===item.post.requestId) {
        if (item.phase==="delivered") complete(staged);
      } else if (navigator.onLine && !delivery.returns.some(r=>r.requestId===staged.requestId && r.room===staged.room)) {
        void api.registered(staged).then(registered=>{
          if (live && registered) {complete(staged);delivery.check();}
        }).catch(e=>{if (live && e instanceof ConversationError && e.denied) reload(e);});
      }
    }
    // A missing row is ambiguous. Only a receipt for this exact request may
    // unlock the other window. Never touch a different request or its editor.
    for (const item of delivery.returns) {
      if (outbox[item.room]?.requestId!==item.requestId) continue;
      settle(item.room,item.requestId);
      delivery.check();
      if (current?.id===item.room) setError(item.kept ?
        "已在另一窗口取回。原文可在历史的发件箱中查看。" : "原请求已停止，未继续投递。");
    }
    return ()=>{live=false;};
  },[delivery.entries,delivery.returns,outbox,busy,enabled,scope,api]);
  useLayoutEffect(() => {
    seq.current++;
    epoch.current++;
    saving.current = false;
    setSummary(undefined);
    setLog(undefined);
    setTool(undefined);
    attach(undefined);
    showWindow(undefined);
    locate(undefined);
    // A temporary SSE gap hides private projections. The shell is keyed by the
    // authorized workspace and unmounts on logout, revocation or workspace change.
    setPanel(undefined);
    setBusy(false);
    setError("");
    return () => { epoch.current++; seq.current++; };
  },[api]);
  useEffect(() => {
    if (!client) {setRoster(undefined);return;}
    // An offline send refreshes the journal. Do not turn every known recipient
    // into “成员” while offline. Never carry the directory to another client.
    let revision=0;
    const read=()=>{
      if (!navigator.onLine) return;
      const mine=++revision;
      void client.directory().then(data=>{
        if (mine===revision && (data!==null || navigator.onLine)) setRoster({source:client,data});
      }).catch(()=>{
        if (mine===revision && navigator.onLine) setRoster({source:client,data:null});
      });
    };
    read();
    window.addEventListener("online",read);
    return () => { revision++;window.removeEventListener("online",read); };
  }, [client, refresh]);
  useEffect(() => {
    if (!api) return;
    let alive = true;
    let timer = 0, requesting = false, dirty = false;
    const refreshList = async () => {
      if (!alive || document.hidden) return;
      if (requesting) { dirty=true; return; }
      if (saving.current) { timer = window.setTimeout(refreshList,2500); return; }
      requesting = true;
      const ticket = ++seq.current;
      let delay = readLine().state==="retrying" ? 20000 : 30000;
      try {
        const data = visible && focus ? await api.view(focus.id) : await api.list();
        if (!alive || ticket !== seq.current) return;
        setSummary({rooms:data.rooms, usage:data.usage});
        if (data.rooms.some(r => r.jobs.some(active))) delay =
          readLine().state==="streaming" && readLine().synced>0 ? 20000 : 2350;
        if ("turns" in data && "room" in data && Array.isArray(data.turns) && data.room === focus?.id)
          setLog(old => combine(old, data as Log));
      } catch (e) { if (alive && ticket === seq.current) reload(e); }
      finally {
        requesting = false;
        if (alive && !document.hidden) timer = window.setTimeout(refreshList, dirty ? 80 : delay);
        dirty=false;
      }
    };
    void refreshList();
    const wake = () => { if (!document.hidden) { clearTimeout(timer); void refreshList(); } };
    const leave=observeLine(signal=>{
      if (signal.startsWith("dialogue") && !document.hidden) {
        clearTimeout(timer);
        if (requesting) dirty=true;
        else timer=window.setTimeout(refreshList,80);
      }
    });
    document.addEventListener("visibilitychange",wake);
    return () => { alive = false; leave(); clearTimeout(timer); document.removeEventListener("visibilitychange",wake); };
  },[api, focus?.id, visible, refresh, reload]);
  const select = (item:Topic) => {
    if (item.id !== current?.id) attach(undefined);
    if (item.id !== current?.id) setTool(undefined);
    locate(undefined);
    setFocus(asTopic(item));
    setError("");
  };
  const selectPending = (post:Post) => {
    if (pendingSwarm(post)) {
      setAssembly(old=>old.goal ? old : {goal:post.text,choice:post.people,title:post.title,submitted:post.requestId});
      setPanel("swarm");
    }
    else { select({...post,id:post.room}); setPanel(undefined); }
  };
  const resumeDraft = () => {
    if (!confirmed) return 1;
    if (nextItem) {
      if ("room" in nextItem) { selectPending(nextItem); return 1; }
      select(nextItem.topic);
      setTool(undefined);
      const d=nextItem.draft;
      if (d.todo || d.memory) setPanel(d.todo ? "todos" : "memory");
      return onlyDocument(d) ? 0 : 1;
    } else if (preparing) {
      if (preparing.source) select(preparing.source);
      setPanel(preparing.source ? "regroup" : "group");
    } else if (assembly.title || assembly.goal || assembly.choice) setPanel("swarm");
    return 1;
  };
  // Keep a historical window separate from the live tail. Never glue two
  // non-contiguous pages into what would look like a complete transcript.
  const jump = (room:string,turn:number) => {
    const item = rooms.find(r => r.id === room);
    if (!item || !Number.isSafeInteger(turn) || turn < 1) {
      setError("请重新读取对应话题。");
      refreshNow();
      return false;
    }
    select(item);
    setPanel(undefined);
    setTool(undefined);
    showWindow(undefined);
    locate({room,turn});
    return true;
  };
  useEffect(() => {
    if (!api || !target) return;
    let present = true;
    void api.open(target.room,target.turn + 21).then(data => {
      if (!present) return;
      if (data.turns.some(t => t.turn === target.turn)) showWindow(data);
      else { locate(undefined); setError("未找到这条消息，已回到最近的记录。"); }
    }).catch(e => {if (present) {locate(undefined);reload(e);}});
    return () => {present = false;};
  },[api,target,reload]);
  const directTopic = (id:string) => {
    const direct = (r:Topic) => r.kind === "direct" && r.people[0] === id &&
      !books[r.id]?.draft.origin && !rooms.some(x => x.id === r.id && (x.goal || x.archived || x.branch));
    return Object.values(books).find(b => direct(b.topic) && !b.topic.revision && hasWriting(b.draft))?.topic
      ?? rooms.find(direct) ?? (focus && direct(focus) ? focus : undefined);
  };
  const find = (id:string) => directTopic(id) ?? newTopic([id]);
  const open = (id:string, fresh=false) => {
    const item = fresh ? newTopic([id]) : find(id);
    select(item);
    return item;
  };
  useEffect(() => {
    if (!focus && enabled && summary && bots[0]) {
      const muse = bots[0].id;
      setFocus(asTopic(summary.rooms.find(r => !r.goal && !r.branch && !r.archived && r.kind === "direct" && r.people[0] === muse) ?? newTopic([muse])));
    }
  }, [focus, enabled, summary, bots]);
  const older = async () => {
    if (!api || !current || !turns.length) return;
    const token = epoch.current;
    try {
      const result = await api.open(current.id, turns[0].turn);
      if (token === epoch.current) (pin ? showWindow : setLog)(old =>
        old?.room === current.id && old.turns[0]?.turn === turns[0].turn ? combine(old,result) : old);
    } catch(e) { if (token === epoch.current) reload(e); }
  };
  const reserveRoom = async (item:Topic|Department|LabelUpdate|{goal:string;actor:string}) => {
    if (!api || saving.current) return;
    const token = epoch.current;
    saving.current = true;
    setBusy(true);
    ++seq.current;
    try {
      setError("");
      const result = "goal" in item ? await api.work(item.goal,item.actor) :
        "labelVersion" in item ? await api.organize(item) : await api.group(item);
      if (token !== epoch.current) return;
      setSummary({rooms:result.rooms,usage:result.usage});
      return "goal" in item ? result.rooms.find(r => r.goal === item.goal && r.people[0] === item.actor)
        : "groupKey" in item ? result.rooms.find(r=>r.groupKey===item.groupKey && r.kind==="group" &&
            r.people.join()===item.people.join())
        : result.rooms.find(r => r.id === ("room" in item ? item.room : item.id));
    } catch(e) {
      if (token === epoch.current) reload(e);
    } finally {
      if (token === epoch.current) {
        saving.current = false;
        setBusy(false);
        refreshNow();
      }
    }
  };
  const submit = async (topic:Topic, mode:ReplyMode, text:string, to?:string|string[], quote?:Quote, planOnly?:true) => {
    if (!api || saving.current || !text.trim() || outbox[topic.id]) return false;
    if (mode==="ask" && quote && material && "source" in material && material.source) {
      setError("先移除本次做法，或取消引用。");
      return false;
    }
    const token = epoch.current;
    saving.current = true;
    ++seq.current;
    locate(undefined);
    setBusy(true);
    setError("");
    const {id, ...base} = asTopic(topic);
    const leader = rooms.find(r=>r.id===id)?.lead ?? topic.people[0];
    const post:Post = {...base, room:id, requestId:crypto.randomUUID(), mode, text,
      ...(mode==="ask" && material && material.actor===(to ?? leader) && reference?.room===id ?
        ("document" in material ? {document:material} : {lesson:material}) : {}),
      lead:["brief","each","relay"].includes(mode) || (mode==="ask" && topic.people.length>1 && !to) ? leader : undefined,
      origin:books[id]?.draft.origin,planOnly,
      connection:mode === "note" || mode === "lookup" ? undefined : summary?.usage.revision,
      to: mode === "ask" ? to ?? leader : (mode==="roundtrip" || mode === "named" || (mode==="brief" && topic.kind==="group")) ? to ?? null : null,
      quote: quote ? {turn:quote.turn, actor:quote.actor} : null};
    // A receipt confirms this editor's submission only. Sibling tabs may
    // coincidentally have the same text addressed to a different person.
    if (pendingSwarm(post)) setAssembly(old=>({...old,submitted:post.requestId}));
    else if (mode!=="lookup") put(topic,{submission:{id:post.requestId}});
    setOutbox(old => ({...old,[id]:post}));
    try {
      const result = await delivery.send(post);
      if (token !== epoch.current) return false;
      setSummary({rooms:result.rooms, usage:result.usage});
      setLog(old => combine(old,result));
      settle(id,post.requestId);
      if (post.document || post.lesson) attach(undefined);
      if (pendingSwarm(post)) setAssembly(old=>old.submitted===post.requestId ? {} : old);
      if (mode !== "lookup") put(topic,{text:"",quote:undefined,titles:undefined},post);
      return true;
    } catch(e) {
      if (token !== epoch.current) return false;
      if (!(e instanceof ConversationError && e.uncertain)) settle(id,post.requestId);
      // Unconfirmed first swarm turns live in the existing assembly draft.
      // A second, revision-zero chat draft could not be posted as a normal note.
      reload(e);
      return false;
    } finally {
      if (token === epoch.current) {
        setBusy(false);
        saving.current = false;
        refreshNow();
      }
    }
  };
  const reconcile = async (post=pending) => {
    if (!api || !post || saving.current) return;
    const token = epoch.current;
    saving.current = true;
    setBusy(true);
    ++seq.current;
    try {
      const found = await api.resolve(post);
      if (token !== epoch.current) return;
      await delivery.finish(post,found);
      if (token !== epoch.current) return;
      const previous = books[post.room];
      if (!found && !pendingSwarm(post) && post.mode!=="lookup" && !post.quote && !post.document && !post.lesson) {
        // Preserve in-flight edits, including a new quote/recipient in an otherwise
        // blank composer. An encrypted return receipt keeps the unmodified original.
        setBooks(old=>{
          const item=old[post.room],at=item?.draft;
          if (at && (at.text || at.quote || at.origin || at.titles?.length || at.to || at.named?.length || at.mode)) return old;
          const restored={...at,text:post.text,mode:post.mode==="note"?undefined:post.mode,
            to:typeof post.to==="string"?post.to:undefined,named:Array.isArray(post.to)?post.to:undefined,
            connection:null,origin:post.origin,lead:post.lead};
          return {...old,[post.room]:{topic:item?.topic ?? asTopic({...post,id:post.room}),draft:restored}};
        });
      }
      if (found && post.mode !== "lookup" && previous)
        put(previous.topic,{text:"",quote:undefined,titles:undefined},post);
      if (found && previous?.draft.submission?.id===post.requestId && (post.document || post.lesson))
        attach(old=>old?.room===post.room && old.ref.seal===(post.document ?? post.lesson)?.seal ? undefined : old);
      if (pendingSwarm(post) && found) {
        setAssembly(old => old.submitted===post.requestId && old.goal === post.text && (!old.title || old.title.trim() === post.title) &&
          (!old.choice || old.choice.join() === post.people.join()) ? {} : old);
        select({...post,id:post.room});
        setPanel(undefined);
      }
      settle(post.room,post.requestId);
      setError(found ? "已找到原消息，没有重复发送。" : personal && ticket ?
        "未送达，已阻止迟到的请求。原文保存在历史的发件箱中，当前草稿不受影响。" :
        "未送达，已阻止迟到的请求。可以检查草稿后再发。");
    } catch(e) { if (token === epoch.current) reload(e); }
    finally {
      if (token === epoch.current) {
        saving.current = false;
        setBusy(false);
        refreshNow();
      }
    }
  };
  const stop = async (item:Room) => {
    if (!api) return;
    const token = epoch.current;
    try {
      const result = await api.stop(item.latest);
      if (token !== epoch.current) return;
      setSummary(result);
      refreshNow();
    } catch(e) { if (token === epoch.current) reload(e); }
  };
  const transcript = async (item:Room,visible:()=>boolean) => {
    if (!api || item.id!==current?.id) throw new ConversationError("请重新打开话题。",true);
    const token=epoch.current;
    try {
      return await readTranscript(api,item,()=>token===epoch.current && visible());
    } catch(e) {
      if (token===epoch.current && e instanceof ConversationError && e.denied) reload(e);
      throw e;
    }
  };
  useEffect(()=>{
    if (!personal || !api || !summary) {setAttention(undefined);return;}
    let alive=true;
    let timer:number|undefined;
    const update=()=>void api.readTool("attention").then(row=>{
      if (!alive) return;
      const {context,incidents,channels,linked,partial}=row;
      const approvals=row.approvals===undefined ? undefined : typeof row.approvals==="number" ? row.approvals : null;
      if (row.version!==1 || (approvals===null && row.approvals!==null) || typeof partial!=="boolean" || typeof linked!=="boolean" ||
          typeof context!=="number" || typeof incidents!=="number" || typeof channels!=="number" ||
          ![context,incidents,channels,approvals??0].every(n=>Number.isSafeInteger(n) && n>=0))
        throw new Error("未能核对待办。");
      setAttention({context,incidents,channels,linked,partial,approvals});
      // Only the opt-in local plug-in inbox has independent producers.
      if (approvals!==undefined) timer=window.setTimeout(update,15000);
    }).catch(e=>{
      if (!alive) return;
      if (e instanceof ConversationError && e.denied) reload(e);
      else {
        setAttention(last=>({context:0,incidents:0,channels:0,linked:false,partial:true,
          approvals:last?.approvals!==undefined ? null : undefined}));
        timer=window.setTimeout(update,30000);
      }
    });
    update();
    return ()=>{alive=false;window.clearTimeout(timer)};
  },[personal,api,summary,reload]);
  const requestTool = (name:RoomTool) => async (body?:unknown) => {
    if (!api) throw new ConversationError("请重新连接。",true);
    const token = epoch.current;
    try {
      const result = await api.readTool(name,body);
      if (token !== epoch.current) throw new ConversationError("空间已切换。",true);
      return result;
    } catch(e) {
      if (token === epoch.current && e instanceof ConversationError && e.denied) reload(e);
      throw e;
    }
  };
  const board = async (body:{room:string;before?:number;probe?:string;change?:unknown;requestId?:string;boardVersion?:number;revision?:number}) => {
    const token=epoch.current;
    const write=!!body.change;
    if (write) {
      if (saving.current) throw new ConversationError("请等待上一项保存完成。");
      saving.current=true;
      setBusy(true);
      ++seq.current;
    }
    try {
      const result=await requestTool("board")(body);
      if (result.room!==body.room || typeof result.boardVersion!=="number" || !Number.isSafeInteger(result.boardVersion) ||
          !Array.isArray(result.history))
        throw new ConversationError("请重新读取本话题。");
      if (Array.isArray(result.tasks) && typeof result.lead==="string") {
        const {lead,boardVersion}=result;
        const todoCount=result.tasks.length;
        setSummary(old=>old && {...old,rooms:old.rooms.map(r=>r.id!==body.room || r.boardVersion>boardVersion ? r :
          {...r,lead,boardVersion,todoCount})});
      }
      return result;
    } finally {
      if (write && token===epoch.current) {
        saving.current=false;
        setBusy(false);
        refreshNow();
      }
    }
  };
  const markMessage = async (turn:string,actor:string,entry:MessageMark) => {
    if (!current || saving.current) return;
    const token=epoch.current;
    saving.current=true;
    ++seq.current;
    setBusy(true);
    setError("");
    try {
      const result = await requestTool("marks")({room:current.id,turn,actor,...entry}) as {mark:MessageMark};
      if (token!==epoch.current) return;
      const mark=result.mark;
      if (typeof mark?.saved!=="boolean" || !Number.isSafeInteger(mark.version) || !["","check","useful"].includes(mark.rating))
        throw Error();
      const apply = (old?:Log) => old?.room === current.id ? {...old,turns:old.turns.map(t=>
        t.id!==turn || (t.marks?.[actor]?.version ?? 0)>mark.version ? t : {...t,marks:{...t.marks,[actor]:mark}})} : old;
      setLog(apply);
      showWindow(apply);
      return true;
    } catch(e) {
      if (token===epoch.current) {
        reload(e);
        if (!(e instanceof ConversationError && e.denied)) {
          const at = turns.find(t=>t.id===turn);
          if (at && (pin || current.revision-at.turn>=40))
            locate(old=>old===pin ? {room:current.id,turn:at.turn} : old);
        }
      }
    } finally {
      if (token===epoch.current) {
        saving.current=false;
        setBusy(false);
        refreshNow();
      }
    }
  };
  const seen = async (room:string,jobs:number[]) => {
    const token=epoch.current;
    const result=await requestTool("seen")({room,jobs});
    if (token!==epoch.current || result.room!==room || !Array.isArray(result.jobs)) return;
    const read=new Set(result.jobs);
    const apply=(old?:Log)=>old?.room!==room ? old : {...old,turns:old.turns.map(t=>({...t,
      replies:t.replies.map(r=>read.has(r.job) ? {...r,unread:false} : r)}))};
    setLog(apply);
    showWindow(apply);
    refreshNow();
  };
  const connect = async (usage:Usage,limit:number) => {
    if (!api || saving.current) return false;
    const start = epoch.current;
    ++seq.current;
    saving.current = true;
    setBusy(true);
    try {
      const next = await api.connect(usage,limit);
      if (start !== epoch.current) return false;
      setSummary(old => old && {...old,usage:next});
      setError("");
      return true;
    } catch(e) {
      if (start === epoch.current) reload(e);
      return false;
    } finally {
      if (start === epoch.current) {
        saving.current = false;
        setBusy(false);
        refreshNow();
      }
    }
  };
  return {lane, setLane, core, setCore, panel, setPanel, query:confirmed ? query : "", setQuery, directory, bots,
    rooms:enabled ? rooms : [], current:enabled ? current : undefined, saved:enabled ? saved : undefined, turns,
    recovery:confirmed ? recovery : "ready",retryRecovery:retry,
    books:confirmed ? books : {} as Books, draft, encrypted, draftWarning, checkDraft, itemLabel,
    resumeItem:enabled && nextItem ? {pending:"room" in nextItem,label:itemLabel(nextItem)} : undefined,
    unsettled:confirmed ? unsettled : [], assembly:confirmed ? assembly : {} as Assembly, assemble, connect, setTool, jump, pin,
    templates:requestTool("templates"), activity:requestTool("activity"), device:requestTool("device"), skills:requestTool("skills"),
    feishu:requestTool("feishu"), issues:requestTool("issues"),
    transfers:requestTool("transfers"), funding:requestTool("funding"), context:requestTool("context"), sources:requestTool("sources"),
    snapshots:requestTool("snapshots"), approvals:requestTool("approvals"), incidents:requestTool("incidents"), attention:personal && confirmed ? attention : undefined,
    evidence:requestTool("evidence"),
    audit:requestTool("audit"), replay:requestTool("replay"), lessons:requestTool("lessons"),
    goals:requestTool("goals"), documents:requestTool("documents"), handoffs:requestTool("handoffs"), jobs:requestTool("jobs"), material, attach,
    marks:requestTool("marks"),markMessage,board,seen,transcript,
    overview:requestTool("board"),openTodos,todoPerson,locateTodo,todoTarget,
    todoCount:enabled ? rooms.reduce((n,r)=>n+r.todoCount,0) : 0,
    latest:() => locate(undefined), search:confirmed ? api.search : undefined, reload, reserveRoom,
    tool: current && tool?.room === current.id ? tool : undefined,
    feishuDraft:personal && enabled ? feishuDraft : undefined, setFeishuDraft,
    hasDraft, resumeDraft, selectPending, invitation, invite, edit, put, select, find, directTopic, open, submit, stop, older, busy, error, setError, refreshNow, pending, reconcile,delivery,ticket,
    usage: enabled ? summary.usage : undefined, enabled};
}
