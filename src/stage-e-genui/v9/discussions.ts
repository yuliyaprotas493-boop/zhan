import { useCallback, useEffect, useRef, useState } from "react";
import { PendingGoals } from "../pendingGoals";
import { stageERequest } from "../stageEClient";
import type { Comparison } from "../costs";
import { evaluate, fromReport } from "../whatIf";

type Phase = "open" | "paused" | "withdrawn";
export type Impact = "confirmed" | "refuted" | "unclear";
export type Fact = { id: string; option: string; position: "support" | "challenge"; source: string; text: string };
export type Advice = {
  focus: string; constraints: string[]; suggestion: string; question: string; reopen: string; proposals?: string[];
  reply?: {question: string; text: string}; experiments?: string[];
  priorConstraints?: string[]; samples?: string[];
  candidates: { name: string; challenge: number; support: number; conflict: boolean }[];
};
export type Topic = {
  id: string; revision: number; text: string; status: Phase; updatedAt: number;
  needsReview: boolean; selected: string | null; hidePreview?: boolean;
};
export type Wording = { before: string; after: string };
export const changeSentence = ({before, after}: Wording) => `把“${before}”改成“${after}”`;
export type Change = { kind: "revise"; text: string } | { kind: "option" | "removeOption"; option: string }
  | {kind: "visibility"; hidePreview: boolean}
  | {kind: "answer"; question: string; text: string}
  | ({kind: "evidence"} & Omit<Fact, "id">) | {kind: "retract"; evidenceId: string}
  | {kind: "choose"; option: string; reason?: string} | {kind: "outcome"; text: string; impact: Impact}
  | {kind: "remember"; outcomeRevision: number; trigger: string} | {kind: "forget"; outcomeRevision: number}
  | {kind: "clear" | "pause" | "resume" | "withdraw"};
export type PriceSource = {
  goalId: string; capsule: string; artifactSha256: string; original: string; months: number;
  budgetFen: number; best: string[]; options: {name: string; totalFen: number; source: string}[];
};
export type Entry = (Change | {kind: "create"; text: string; requestedWork?: true} | {kind: "fromCosts"; costSnapshot: PriceSource})
  & {at: number; revision: number; adviceAtChoice?: Advice};
export type Discussion = Topic & {
  textRevisionReady?: boolean;
  actionAllowed: false; original: string; options: string[]; reason: string | null; evidence: Fact[];
  localOrder?: {objective: string; files: number} & (
    {confirmation: string; goalId?: never; existing?: never} |
    {confirmation?: never; goalId: string; existing?: true}
  );
  costSnapshot?: PriceSource;
  advice: Advice | null; history: Entry[];
  outcomes: {at: number; option: string; text: string; impact: Impact; revision: number; verified: false}[];
  pins?: {trigger: string; outcomeRevision: number}[];
  reminderMatches?: {topicId: string; trigger: string; outcomeRevision: number; option: string;
    at: number; text: string; impact: Impact; verified: false}[];
};
const base = "/api/stage-e/deliberations";

export class DiscussionError extends Error {
  constructor(public status: number | null) {
    super(status === 409 ? "内容重复或记录有变，请核对后再提交。"
      : status === 403 ? "当前已无权查看这份讨论。"
      : status === 404 ? "没有找到这份讨论。" : "暂时无法核实结果，请重试或重新打开记录。");
  }
}

export function discussionClient(token: () => string, pending: PendingGoals) {
  const changes = new EventTarget();
  async function detail(path: string, command?: object) {
    const fromReport = path === "/from-costs";
    const claim = command && !fromReport ? await pending.claim(JSON.stringify(["discussion", path, command])) : null;
    const {status, body} = await stageERequest(base + path, token(),
      claim ? { ...command, requestId: claim.requestId } : command, 15000);
    if (command && "wording" in command && status === 400 && body?.error === "privateWording" &&
        body.actionAllowed === false) {
      claim?.release();
      throw new Error("这些文字含保密或隐藏要求，无法在这里保存改词。请返回原框仅作讨论。没有交办。");
    }
    if (status !== 200 || body?.actionAllowed !== false || typeof body.id !== "string" ||
        !Array.isArray(body.history) || !Array.isArray(body.evidence) || !Array.isArray(body.options) ||
        typeof body.revision !== "number" || (path && !fromReport && path.split("/")[1] !== body.id)) {
      if (status === 403 || status === 404 || status === 409) claim?.release();
      if (fromReport && status === 409) throw new Error("没有核实这份交付。请重新查看报告，确认材料与核验结果仍然有效。");
      throw new DiscussionError(status);
    }
    claim?.release();
    return body as Discussion;
  }
  return {
    invalidate: (reason: "notes" | "refresh" = "refresh") => changes.dispatchEvent(new Event(reason)),
    subscribe(refresh: () => void, notes = refresh) {
      changes.addEventListener("refresh", refresh);
      changes.addEventListener("notes", notes);
      return () => {
        changes.removeEventListener("refresh", refresh);
        changes.removeEventListener("notes", notes);
      };
    },
    async list() {
      const {status, body} = await stageERequest(base, token(), undefined, 15000);
      if (status !== 200 || body?.actionAllowed !== false || !Array.isArray(body.items)) throw new DiscussionError(status);
      return body.items as Topic[];
    },
    read: (id: string) => detail("/" + encodeURIComponent(id)),
    async previewCosts(input: {sheet: string; budget: string; start: number; end: number}): Promise<Comparison> {
      const {status, body} = await stageERequest(base + "/quote-preview", token(), input, 15000);
      if (status === 400 && typeof body?.error === "string" && body.actionAllowed === false) {
        throw new Error(body.error);
      }
      if (status !== 200 || body?.actionAllowed !== false || body.verified !== false || !body.draft) {
        throw new DiscussionError(status);
      }
      // Use the existing, month-by-month calculator to cross-check the service's intervals.
      const draft = body.draft as Comparison;
      const checked = evaluate(fromReport(draft));
      if (checked.minMonths !== input.start || checked.maxMonths !== input.end ||
          !Array.isArray(draft.bands) || draft.bands.length !== checked.bands.length ||
          checked.bands.some((b, i) => b.from !== draft.bands[i]?.from || b.through !== draft.bands[i]?.through ||
            JSON.stringify(b.best) !== JSON.stringify(draft.bands[i].best))) {
        throw new Error("两次计算的分段结果不一致，请核对报价。");
      }
      return checked;
    },
    create: (text: string, hidePreview = false, requestedWork = false) =>
      detail("", hidePreview ? { text, hidePreview } : requestedWork ? { text, requestedWork } : { text }),
    saveWording: (wording: Wording, note?: Topic) => note
      ? detail("/" + encodeURIComponent(note.id) + "/events", {expectedRevision: note.revision, wording})
      : detail("", {wording}),
    async order(note: Discussion) {
      const offer = note.localOrder;
      const first = note.history[0];
      if (note.status !== "open" || note.hidePreview || note.revision !== 1 ||
          first?.kind !== "create" || !first.requestedWork || !offer?.confirmation || offer.goalId ||
          !/^[a-f0-9]{64}$/.test(offer.confirmation)) throw new DiscussionError(409);
      // The server derives a stable order ID from the bound discussion.
      // No text, answers, reminders or membership decisions go in this request.
      const {status,body} = await stageERequest(base + "/" + encodeURIComponent(note.id) + "/orders",
        token(), {revision: note.revision, objective: offer.objective, confirmation: offer.confirmation});
      if (status !== 200 || body?.text !== offer.objective ||
          typeof body.id !== "string" || !/^g-[a-f0-9]{10}$/.test(body.id)) throw new DiscussionError(status);
      return body.id;
    },
    fromCosts: (goalId: string, capsule: string, months: number) =>
      detail("/from-costs", {goalId, capsule, months}),
    change: (topic: Topic, change: Change) => detail("/" + encodeURIComponent(topic.id) + "/events",
      { expectedRevision: topic.revision, ...change }),
  };
}

export type DiscussionClient = ReturnType<typeof discussionClient>;

export function useTopics(client: DiscussionClient | undefined, readAt: number | null | undefined,
                          visible: boolean, query = "") {
  // An earlier page or search must never supply results while a new check is pending.
  const [snapshot, setSnapshot] = useState<{ client: DiscussionClient; readAt: typeof readAt;
    query: string; items: Topic[]; error: string }>();
  const epoch = useRef(0);
  const load = useCallback(() => {
    if (!client || !visible || (query && document.hidden)) return;
    const seq = ++epoch.current;
    void client.list().then(items => {
      if (seq === epoch.current) setSnapshot({ client, readAt, query, items, error: "" });
    }).catch((e: Error) => {
      if (seq === epoch.current) setSnapshot({ client, readAt, query, items: [], error: e.message });
    });
  }, [client, visible, readAt, query]);
  useEffect(() => {
    if (!client || query) setSnapshot(undefined);
    if (!client || !visible) return;
    const timer = query ? window.setTimeout(load, 120) : undefined;
    if (!query) load();
    const forget = () => {
      ++epoch.current;
      setSnapshot(undefined);
    };
    window.addEventListener("focus", load);
    const unsubscribe = client.subscribe(() => { forget(); load(); });
    if (query) window.addEventListener("blur", forget);
    return () => {
      ++epoch.current;
      window.clearTimeout(timer);
      window.removeEventListener("focus", load);
      window.removeEventListener("blur", forget);
      unsubscribe();
    };
  }, [load, client, visible, query]);
  const current = client && snapshot?.client === client && snapshot.query === query
    && (!query || snapshot.readAt === readAt) ? snapshot : undefined;
  // The owner event stream drops this client on revocation, regardless of view.
  return { items: current?.items ?? [], error: current?.error ?? "", loading: !!client && visible && !current, load };
}
