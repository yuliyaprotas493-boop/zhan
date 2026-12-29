/** The owner can choose one current text. Browsing never authorizes or issues a work order. */
import type { DevelopmentScope } from "./development";
import { stageERequest } from "./stageEClient.ts";

export interface PersonalTopic {
  ref: string;
  title: string;
  revised: boolean;
  goalId?: string;
}

export interface PersonalPreview {
  ref: string;
  preview: string;
  text: string;
  revised: boolean;
  project: string;
  engineer: string;
  reviewer: string;
  paths: readonly string[];
  sources: number;
  files: number;
  limit: number;
  remaining: number;
  textIssue?: string;
  textPlan?: { before: string; after: string; matches: Readonly<Record<string, number>> };
  goalId?: string;
  changedSinceOrder?: boolean;
}

export interface PersonalIntake {
  list(): Promise<PersonalTopic[]>;
  preview(ref: string): Promise<PersonalPreview>;
  submit(selection: PersonalPreview): Promise<string>;
}

const endpoint = "/api/stage-e/personal-intake";
const digest = (s: unknown) => typeof s === "string" && /^[a-f0-9]{64}$/.test(s);
const member = (s: unknown) => typeof s === "string" && /^[a-zA-Z0-9][a-zA-Z0-9._-]{1,95}$/.test(s);
const goal = (s: unknown) => typeof s === "string" && /^g-[0-9a-f]{10}$/.test(s);
const plain = (s: unknown, n: number) => typeof s === "string" && s.trim() && [...s].length <= n &&
  !/[\x00-\x08\x0b\x0c\x0e-\x1f\uD800-\uDFFF]/u.test(s);

function check(ok: unknown): asserts ok {
  if (!ok) throw new Error("无法核对个人空间与工程的连接。");
}
function exact(item: unknown, keys: string) {
  const fields = keys.split(" ");
  check(!!item && typeof item === "object" && !Array.isArray(item) &&
    Object.keys(item).length === fields.length && fields.every(field => Object.hasOwn(item, field)));
}

/** Both entry points must show the same proposed edits and the same limits. */
export function checkedTextPlan(value: unknown, paths: readonly string[], files: number, original?: string) {
  const plan = value as Record<string, unknown>;
  exact(plan, "before after matches");
  check(plain(plan.before, 96) && plain(plan.after, 96) && plan.before !== plan.after &&
    !!plan.matches && typeof plan.matches === "object" && !Array.isArray(plan.matches));
  if (original !== undefined) {
    // The server parses the request. Match the *whole* quoted values shown
    // by the confirmation UI, even when one is a substring of the other.
    const words = original.match(/“[^“”]+”|「[^「」]+」|"[^"]+"/gu);
    check(words?.length === 2 && words[0].slice(1,-1) === plan.before && words[1].slice(1,-1) === plan.after);
  }
  const changes = Object.entries(plan.matches as Record<string, number>);
  check(changes.length > 0 && changes.length <= files && changes.every(([name,count]) =>
    paths.includes(name) && Number.isSafeInteger(count) && count > 0) &&
    changes.reduce((total,[,n]) => total + n, 0) <= 4096);
  Object.freeze(plan.matches);
  return Object.freeze(plan) as {before:string;after:string;matches:Record<string,number>};
}

function topics(items: unknown): PersonalTopic[] {
  check(Array.isArray(items));
  const seen = new Set<string>();
  return items.map(row => {
    exact(row, row?.goalId === undefined ? "ref revised title" : "ref revised title goalId");
    check(digest(row.ref) && !seen.has(row.ref) && plain(row.title, 73) &&
      typeof row.revised === "boolean" && (row.goalId === undefined || goal(row.goalId)));
    seen.add(row.ref);
    return row;
  });
}

function parsePreview(body: Record<string, unknown>, ref: string, scope: DevelopmentScope) {
  const linked = body.goalId !== undefined;
  const local = scope.commissioned && scope.localText;
  exact(body, "ref preview text revised project engineer reviewer sources paths files limit remaining" +
    (linked ? " goalId changedSinceOrder" : local ? (body.textIssue !== undefined ? " textIssue" : " textPlan") : ""));
  check(body.ref === ref && digest(body.preview) && typeof body.revised === "boolean" &&
    plain(body.text, 1024) && plain(body.project, 512) && member(body.engineer) &&
    member(body.reviewer) && body.engineer !== body.reviewer && scope.commissioned &&
    body.sources === scope.sources && body.files === scope.files && body.limit === scope.orders &&
    typeof body.remaining === "number" && Number.isSafeInteger(body.remaining) &&
    body.remaining >= 0 && body.remaining <= scope.orders &&
    (!linked || (goal(body.goalId) && typeof body.changedSinceOrder === "boolean" && body.remaining < scope.orders)));
  check(Array.isArray(body.paths) && body.paths.length === scope.sources &&
    new Set(body.paths).size === scope.sources && body.paths.every(path =>
      typeof path === "string" && path.length <= 240 && !/[\p{Cc}\p{Cf}\p{Cs}<>:"\\|?*]/u.test(path) &&
      path.split("/").every((part: string) => part && part.trim() === part && !part.endsWith("."))));
  if (local) {
    check(body.engineer === "local-text-editor" && body.reviewer === "local-text-auditor");
    if (!linked && body.textIssue !== undefined) check(plain(body.textIssue, 256));
    else if (!linked) checkedTextPlan(body.textPlan, body.paths, scope.files);
  }
  Object.freeze(body.paths);
  return Object.freeze(body) as unknown as PersonalPreview;
}

// Retain no list, text or bearer in persistent browser storage. A refresh of the
// same listing keeps the open picker. A grant change invalidates in-flight reads.
export function intakeSession(token: () => string, request = stageERequest) {
  let active: { key: string; client: PersonalIntake; credential: string } | undefined;
  return (grant?: unknown, scope?: DevelopmentScope): PersonalIntake | undefined => {
    if (!scope?.commissioned || typeof grant !== "string" || !/^[a-f0-9]{32}$/.test(grant)) {
      active = undefined;
      return;
    }
    const key = [grant, scope.sources, scope.files, scope.orders, scope.localText].join(".");
    const credential = token();
    if (active?.key === key && active.credential === credential) return active.client;

    const issued = new WeakSet<PersonalPreview>();
    const current = () => client === active?.client && credential === token();
    const read = async (ref?: string, body?: { preview: string }) => {
      check(current() && (ref === undefined || digest(ref)));
      const result = await request(ref === undefined ? endpoint : endpoint + "/" + ref, credential, body);
      check(current() && result.status === 200 && result.body);
      return result.body;
    };
    const client: PersonalIntake = {
      async list() {
        const result = await read();
        exact(result, "items");
        return topics(result.items);
      },
      async preview(ref) {
        check(digest(ref));
        const row = parsePreview(await read(ref), ref, scope);
        if (!row.goalId && !row.textIssue && row.remaining > 0) issued.add(row);
        return row;
      },
      async submit(row) {
        check(issued.delete(row));
        const result = await read(row.ref, { preview: row.preview });
        exact(result, "id");
        check(goal(result.id));
        return result.id;
      },
    };
    active = { key, client, credential };
    return client;
  };
}
