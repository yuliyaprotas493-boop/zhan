/** Ordinary opens never submit. Only an explicitly confirmed commission can send an idea. */
import { stageERequest } from "./stageEClient.ts";
import { checkedTextPlan } from "./personalIntake.ts";
import type { DevelopmentScope } from "./development";
export type PublicPerson = { member: string; family: string; instance: string; public_key: string };
export type SourceEntry = { path: string; size: number; sha256: string };
export type VersionRef = { goal: string; trial: string; capsuleSha256: string };
export type Station = {
  number: number; state: "ready"|"archived"|"changed"|"incomplete"; branch: string;
  head: string|null; ahead: number|null; dirty: boolean|null; path: string|null;
};
export type StationView = VersionRef & {version:1;stamp:string;available:boolean;base:string|null;stations:Station[]};
export type StationChange = {op:"create"|"archive"|"restore"|"recover";station:number;expected:string};
export type VersionSource = VersionRef & { id: string; title: string; trialArchiveSha256: string };
export type VersionOffer = ProjectPreview & { basedOn: VersionSource };
export type CommissionSource = { topicId: string; revision: number; text: string; target?: "engineering" };
export type CommissionProject = {
  id: string; title: string; sources: number; orders: number; remaining: number; assigned: boolean;
};
export type CommissionOffer = ProjectPreview & CommissionSource & {
  textPlan: ReturnType<typeof checkedTextPlan>;
  readonly creating?: true;
};
export interface Commission {
  list(source: CommissionSource): Promise<{items: CommissionProject[]; blocked: number}>;
  preview(source: CommissionSource, item: CommissionProject): Promise<CommissionOffer>;
  prepare?(source: CommissionSource, input: NewProject, signal?: AbortSignal): Promise<CommissionOffer>;
  give(offer: CommissionOffer): Promise<void>;
}
export type EngineeringOffer = ProjectPreview & CommissionSource & {
  target:"engineering"; creating:boolean;
  /** Separate consent to collect returns from this batch, including prior orders. */
  readonly receivePreview?: string;
};
export interface EngineeringCommission {
  list: Commission["list"];
  preview(source: CommissionSource, item: CommissionProject): Promise<EngineeringOffer>;
  prepare(source: CommissionSource, input: NewProject, signal?: AbortSignal): Promise<EngineeringOffer>;
  give(offer: EngineeringOffer): Promise<void>;
  receive?(offer: EngineeringOffer): Promise<void>;
}
export interface ProjectForm {
  title: string;
  engineer: PublicPerson;
  reviewer: PublicPerson;
  orders: number;
  files: SourceEntry[];
}
export interface ProjectPreview extends ProjectForm {
  id: string;
  preview: string;
  remaining: number;
  readonly basedOn?: VersionSource;
}
export interface ShelfItems {
  items: { id: string; title: string; sources: number; orders: number }[];
  blocked: number;
}
/** A live handoff grants no new orders. An outcome still needs project verification. */
export type ContinuationOffer = { preview: string; orders: number; unfinished: number; readonly relay?: true };
export type ContinuedProject = {
  id: string;
  title: string;
  revision: string;
  orders: number;
  returned: number;
  phase: "queued" | "working" | "waiting" | "attention" | "returned" | "stopped";
};
export type Continuations = { items: ContinuedProject[]; blocked: number };
const pendingSteps = ["author", "candidate", "review", "reviewReceived", "reviewClaimed", "reviewHeld",
  "reviewReply", "reviewIssue", "reviewUnresolved", "receipt", "processing"] as const;
export type PendingStep = { readonly step: typeof pendingSteps[number]; readonly round: 1 | 2 };
/** An explicit handoff for this private topic. No project text or workstation address. */
export type ProjectFollowUp = {
  topicId: string;
  revision: number;
  id: string;
  title: string;
  link: string;
  changed: boolean;
  phase: "recorded" | "queued" | "working" | "attention" | "returned" | "stopped" | "sentBack" | "accepted";
  readonly progress?: PendingStep;
};
export type ProjectFollowUps = { items: ProjectFollowUp[]; blocked: number };
export interface ProjectWatch {
  read(): Promise<Continuations>;
  stop(project: ContinuedProject): Promise<Continuations>;
}
export type NewProject = {
  title: string;
  orders: number;
  sources: File[];
} & (
  { localText?: false; engineer: File; reviewer: File } |
  { localText: true; engineer?: never; reviewer?: never }
);
export type ProjectShelf = {
  mode: "personal";
  unavailable?: boolean;
  readonly watch?: ProjectWatch;
  readonly followUps?: { read(view?: "progress"): Promise<ProjectFollowUps> };
  readonly commission?: Commission;
  readonly delegate?: EngineeringCommission;
  list(): Promise<ShelfItems>;
  prepare(input: NewProject, signal?: AbortSignal): Promise<ProjectPreview>;
  inspect(id: string): Promise<ProjectPreview>;
  create(preview: ProjectPreview): Promise<void>;
  reopen(preview: ProjectPreview, from?: ProjectFollowUp): Promise<void>;
} | {
  mode: "project";
  title: string;
  readonly focusGoal?: string;
  readonly localText?: boolean;
  readonly basedOn?: VersionSource;
  readonly version?: {
    preview(ref: VersionRef, title: string): Promise<VersionOffer>;
    open(offer: VersionOffer): Promise<void>;
    worktrees?(ref: VersionRef, change?: StationChange): Promise<StationView>;
  };
  readonly continueWork?: {
    offer(): Promise<ContinuationOffer | null>;
    giveBack(offer: ContinuationOffer): Promise<void>;
  };
  back(): Promise<void>;
};

const root = "/api/stage-e/project-shelf";
const personKeys = ["member", "family", "instance", "public_key"] as const;
const maxFile = 2 * 1024 * 1024;
const changed = "文件或身份在核对后发生变化。请重新选择并核对。";
const inactive = "个人空间或工程授权已变化，请重新打开应用。";
const editor = {member:"local-text-editor", family:"rust-text-edit-v1"};
const auditor = {member:"local-text-auditor", family:"python-text-check-v1"};
const textFile = /\.(txt|md|markdown|rst|json)$/i;

/** Only correctable input errors permit the owner to continue editing. */
export class ProjectInputError extends Error {}

function check(value: unknown, reason = "无法核对工程的授权信息。"): asserts value {
  if (!value) throw new Error(reason);
}
function record(row: unknown): row is Record<string, unknown> {
  return !!row && typeof row === "object" && !Array.isArray(row);
}
function fields(row: unknown, keys: string): row is Record<string, unknown> {
  const names = keys.split(" ");
  return record(row) && Object.keys(row).length === names.length && names.every(key => Object.hasOwn(row, key));
}
const integer = (value: unknown, min: number, max: number): value is number =>
  typeof value === "number" && Number.isSafeInteger(value) && value >= min && value <= max;
const digest = (value: unknown): value is string => typeof value === "string" && /^[0-9a-f]{64}$/.test(value);
function relative(path: unknown): path is string {
  if (typeof path !== "string" || path.length > 240 || path.includes("__GOALID__")) return false;
  const full = path.normalize("NFKC");
  return path.split("/").length === full.split("/").length &&
    !/[\p{Cc}\p{Cf}\p{Cs}\u2028\u2029<>:"\\|?*]|\.(pyc|pyo)$/iu.test(full) &&
    full.split("/").every(p => p && p.trim() === p && !p.startsWith(".") && !p.endsWith(".") &&
      !["target", "node_modules", "__pycache__"].includes(p.toLowerCase()));
}
const title = (s: unknown) => relative(s) && !s.includes("/") && [...s].length <= 40;
function publicPerson(row: unknown): row is PublicPerson {
  return fields(row, personKeys.join(" ")) && digest(row.public_key) && !/^0+$/.test(row.public_key) &&
    [row.member, row.family, row.instance].every(s =>
      typeof s === "string" && /^[a-zA-Z0-9][a-zA-Z0-9._-]{1,95}$/.test(s));
}
function separate(a: PublicPerson, b: PublicPerson) {
  const family = (s: string) => s.replace(/^(gpt|chatgpt|openai|codex).*/, "gpt")
    .replace(/^(alibaba\.)?qwen.*/, "qwen").replace(/^rust.*/, "rust");
  const author = a.family.toLowerCase(), reviewer = b.family.toLowerCase();
  check(personKeys.every(k => a[k].toLowerCase() !== b[k].toLowerCase()) &&
    family(author) !== family(reviewer) && family(reviewer) !== "rust",
    "工程作者和独审员须使用不同的成员、实例、来源和公钥。请核对双方公开身份。");
  check(family(reviewer) !== "qwen" || (author === "gpt" && reviewer === "qwen3-4b"),
    "本机审查要求受托 GPT 作者和固定的 Qwen3-4B 独审程序。");
}

async function sha256(buffer: ArrayBuffer) {
  const hash = await crypto.subtle.digest("SHA-256", buffer);
  return Array.from(new Uint8Array(hash), n => n.toString(16).padStart(2, "0")).join("");
}

function reserved(person: PublicPerson) {
  return [editor, auditor].some(role =>
    role.member === person.member.toLowerCase() || role.family === person.family.toLowerCase());
}

type Pair = Pick<ProjectForm, "engineer" | "reviewer">;
export function localTextProject({engineer, reviewer}: Pair) {
  return engineer.member === editor.member && engineer.family === editor.family &&
    reviewer.member === auditor.member && reviewer.family === auditor.family;
}

async function programs(row: unknown): Promise<Pair> {
  check(fields(row, "engineer reviewer") && publicPerson(row.engineer) && publicPerson(row.reviewer));
  const pair = {engineer:Object.freeze(row.engineer), reviewer:Object.freeze(row.reviewer)};
  check(localTextProject(pair));
  separate(pair.engineer, pair.reviewer);
  for (const role of ["engineer", "reviewer"] as const) {
    const person = pair[role];
    const key = Uint8Array.from(person.public_key.match(/../g)!, byte => parseInt(byte, 16));
    check(person.instance === role + "-" + (await sha256(key.buffer)).slice(0, 32));
  }
  return pair;
}

export async function readIdentity(file: File, name: string) {
  try {
    check(/\.json$/i.test(file.name) && !/private|secret|私钥/i.test(file.name) && file.size <= 4096);
    const raw = new TextDecoder("utf-8", {fatal: true}).decode(await file.arrayBuffer());
    const data: unknown = JSON.parse(raw);
    // The four public fields have plain identifiers as values. Also disallow
    // duplicate names that JSON.parse would otherwise silently overwrite.
    check(publicPerson(data) && !reserved(data) && raw.split(":").length === 5);
    return Object.freeze(data);
  } catch {
    throw new Error("请只选择" + name + "提供的公开身份 public.json。不要使用私钥或其他配置文件。");
  }
}

function encode(bytes: Uint8Array) {
  let raw = "";
  for (let i = 0; i < bytes.length; i += 16384)
    raw += String.fromCharCode(...bytes.subarray(i, i + 16384));
  return btoa(raw);
}

async function material(input: NewProject, copy: boolean) {
  const {sources, orders} = input;
  check(title(input.title), "请用 1 至 40 个字命名工程，避开路径符号、隐藏名称和首尾空格。");
  check(integer(orders, 1, 64), "工单上限须为 1 至 64 的整数。");
  check(integer(sources.length, 1, 99) && sources.every(f => f.size <= maxFile) &&
    sources.reduce((n, f) => n + f.size, 0) <= 2 * maxFile,
    "请选择 1 至 99 份文件，每份不超过 2 MiB，合计不超过 4 MiB。");
  let people: Pair | undefined;
  if (input.localText === true) {
    check(!("engineer" in input || "reviewer" in input), "本机文字修订不接受自选身份。");
  } else {
    check(input.localText === undefined || input.localText === false);
    people = {engineer:await readIdentity(input.engineer, "工程作者"),
      reviewer:await readIdentity(input.reviewer, "独审员")};
    separate(people.engineer, people.reviewer);
  }
  const paths = new Set<string>(), contents: string[] = [], files: SourceEntry[] = [];
  const prefix = sources[0].webkitRelativePath?.split("/")[0];
  for (const file of sources) {
    const entry = file.webkitRelativePath;
    const path = entry ? entry.slice(entry.indexOf("/") + 1) : file.name;
    check((prefix ? entry?.startsWith(prefix + "/") : !entry) && relative(path) &&
      !paths.has(path) && (entry || !path.includes("/")),
      "请移除隐藏文件、依赖目录、非法路径及重名文件。保留子目录请直接选择源码目录。");
    paths.add(path);
    check(!input.localText || textFile.test(path),
      "本机文字修订只接受 .txt、.md、.markdown、.rst 和 .json 文件。其他文件请改用普通受托工程。");
    check(file !== input.engineer && file !== input.reviewer, "请从源码中移除身份文件。");
    let buffer: ArrayBuffer, code: string;
    try {
      buffer = await file.arrayBuffer();
      code = new TextDecoder("utf-8", {fatal:true}).decode(buffer);
      check(buffer.byteLength === file.size && !/\0|\r(?!\n)/.test(code));
    } catch {
      throw new Error("源码无法读取，请重新选择 UTF-8 文本，换行使用 LF 或 CRLF。");
    }
    check(!/-----BEGIN [\w ]*PRIVATE KEY-----|"secret"\s*:\s*"[a-fA-F0-9]{64}"/.test(code),
      "源码可能含有私钥。请剔除敏感文件后重新选择。");
    if (input.localText && /\.json$/i.test(path)) {
      try { JSON.parse(code); }
      catch { throw new Error("请检查 JSON 文件的格式，修正后重新选择。"); }
    }
    files.push({path, size:file.size, sha256:await sha256(buffer)});
    if (copy) contents.push(encode(new Uint8Array(buffer)));
  }
  return {details:{title:input.title, orders, files}, people, contents};
}

function matches(view: ProjectPreview, form: ProjectForm) {
  return view.title === form.title && view.orders === form.orders &&
    personKeys.every(k => view.engineer[k] === form.engineer[k] && view.reviewer[k] === form.reviewer[k]) &&
    view.files.length === form.files.length && view.files.every((f,i) => {
      const raw = form.files[i];
      return f.path === raw.path && f.size === raw.size && f.sha256 === raw.sha256;
    });
}

function versionSource(row: unknown): row is VersionSource {
  return fields(row,"id title goal trial capsuleSha256 trialArchiveSha256") && digest(row.id) &&
    title(row.title) && typeof row.goal === "string" && /^g-[0-9a-f]{10}$/.test(row.goal) &&
    digest(row.trial) && digest(row.capsuleSha256) && digest(row.trialArchiveSha256);
}

async function preview(row: Record<string, unknown>): Promise<ProjectPreview> {
  const origin = record(row) && versionSource(row.basedOn) ? row.basedOn : undefined;
  check(fields(row, "title orders engineer reviewer files id preview remaining" + (origin ? " basedOn" : "")) && title(row.title) &&
    digest(row.id) && digest(row.preview) && integer(row.orders, 1, 64) && integer(row.remaining, 0, row.orders) &&
    publicPerson(row.engineer) && publicPerson(row.reviewer) && Array.isArray(row.files) &&
    integer(row.files.length, 1, 99));
  const local = reserved(row.engineer) || reserved(row.reviewer);
  if (local) await programs({engineer:row.engineer, reviewer:row.reviewer});
  else separate(row.engineer, row.reviewer);
  if (origin) {
    check(local && row.orders === 1 && origin.id !== row.id && origin.title !== row.title);
    Object.freeze(origin);
  }
  const paths = new Set<string>();
  let bytes = 0;
  for (const file of row.files) {
    check(fields(file, "path sha256 size") && relative(file.path) && !paths.has(file.path) &&
      (!local || textFile.test(file.path)) && digest(file.sha256) && integer(file.size, 0, maxFile));
    paths.add(file.path);
    bytes += file.size;
    Object.freeze(file);
  }
  check(bytes <= maxFile * 2);
  Object.freeze(row.files);
  Object.freeze(row.engineer);
  Object.freeze(row.reviewer);
  return Object.freeze(row) as unknown as ProjectPreview;
}

function list(row: Record<string, unknown>): ShelfItems {
  check(fields(row, "items blocked") && Array.isArray(row.items) && integer(row.blocked, 0, Number.MAX_SAFE_INTEGER));
  const ids = new Set<string>();
  for (const item of row.items) {
    check(fields(item, "id title sources orders") && digest(item.id) && !ids.has(item.id) &&
      title(item.title) && integer(item.orders, 1, 64) && integer(item.sources, 1, 99));
    ids.add(item.id);
  }
  return {items:row.items, blocked:row.blocked};
}

type Send = (path: string, body?: unknown) => Promise<unknown>;

function commissionSelection(send: Send, session: string, engineering = false) {
  const path = engineering ? "/commissions/engineering" : "/commissions";
  const projects = new WeakMap<CommissionProject, CommissionSource>();
  const source = ({topicId,revision,text,target}: CommissionSource) => {
    check(target === (engineering ? "engineering" : undefined) &&
      typeof topicId === "string" && /^d-[0-9a-f]{24}$/.test(topicId) &&
      integer(revision,1,Number.MAX_SAFE_INTEGER) && typeof text === "string" && text.trim() &&
      [...text].length <= 1024);
    return {topicId,revision,text};
  };
  return {
    source, path,
    async list(note: CommissionSource) {
      const original = source(note);
      const {topicId,revision} = original;
      const data = await send(path + "/projects", {session,topicId,revision});
      check(fields(data,"items blocked") && integer(data.blocked,0,Number.MAX_SAFE_INTEGER) &&
        Array.isArray(data.items));
      const ids = new Set<string>();
      const items = data.items.map(row => {
        check(fields(row,"id title sources orders remaining assigned") && digest(row.id) && !ids.has(row.id) &&
          title(row.title) && integer(row.sources,1,99) && integer(row.orders,1,64) &&
          integer(row.remaining,0,row.orders) && typeof row.assigned === "boolean" &&
          (!row.assigned || row.remaining < row.orders));
        ids.add(row.id);
        const item = Object.freeze(row) as CommissionProject;
        if (!item.assigned && item.remaining) projects.set(item,original);
        return item;
      });
      return {items,blocked:data.blocked};
    },
    select(note: CommissionSource, item: CommissionProject) {
      const selected = source(note);
      const original = projects.get(item);
      check(original?.topicId === selected.topicId && original.revision === selected.revision &&
        original.text === selected.text, changed);
      return selected;
    },
  };
}

function commissions(send: Send, session: string, current: () => void,
  change: (path: string, body: unknown) => Promise<void>): Commission {
  const {list, select, source, path} = commissionSelection(send, session);
  const confirmed = new WeakMap<CommissionOffer,NewProject | null>();
  async function offer(note: CommissionSource,data: unknown,creating: boolean): Promise<CommissionOffer> {
    const {topicId,revision,text} = note;
    check(fields(data,"project topicId revision text textPlan" + (creating ? " creating" : "")) &&
      data.topicId === topicId && data.revision === revision && data.text === text &&
      (!creating || data.creating === true) && record(data.project), changed);
    const plan = await preview(data.project);
    current();
    check(localTextProject(plan) && plan.remaining > 0, changed);
    const textPlan = checkedTextPlan(data.textPlan,plan.files.map(f=>f.path),Math.min(4,plan.files.length),text);
    return Object.freeze({...plan,topicId,revision,text,textPlan,...(creating ? {creating:true as const} : {})});
  }
  return {
    list,
    async preview(note,item) {
      const original = select(note,item);
      const {topicId,revision} = original;
      const data = await send(path + "/preview",{session,topicId,revision,id:item.id});
      const view = await offer(original,data,false);
      check(view.id === item.id && view.title === item.title && view.orders === item.orders &&
        view.remaining === item.remaining && view.files.length === item.sources, changed);
      confirmed.set(view,null);
      return view;
    },
    async prepare(note,input,signal) {
      const original = source(note);
      check(input.localText === true, changed);
      const {topicId,revision} = original;
      const {selected,form,contents} = await proposedProject(input,current,send,session,signal,true);
      signal?.throwIfAborted();
      const data = await send(path + "/prepare",{session,topicId,revision,form,contents});
      const view = await offer(original,data,true);
      signal?.throwIfAborted();
      check(matches(view,form) && !view.basedOn && view.remaining === view.orders, changed);
      // Keep only the selection. Re-read and compare every file after consent.
      confirmed.set(view,selected);
      return view;
    },
    async give(view) {
      current();
      const selected = confirmed.get(view);
      check(selected !== undefined && confirmed.delete(view), changed);
      const {topicId,revision,id,preview} = view;
      if (selected === null) return change(path + "/open",{session,topicId,revision,id,preview});
      const project = await confirmedProject(selected,view);
      await change(path + "/create",{session,topicId,revision,preview,...project});
    }
  };
}

async function proposedProject(input: NewProject, current: () => void, send: Send,
  session: string, signal?: AbortSignal, textPreview = false) {
  current();
  const selected = {...input, sources:[...input.sources]};
  let data: Awaited<ReturnType<typeof material>>;
  try {
    data = await material(selected, textPreview);
  } catch (error) {
    current();
    throw new ProjectInputError(error instanceof Error && error.constructor === Error
      ? error.message : "请核对文件格式与公开身份。");
  }
  signal?.throwIfAborted();
  const people = selected.localText === true
    ? await programs(await send("/programs", {session})) : data.people;
  check(people);
  signal?.throwIfAborted();
  return {selected, form:{...data.details, ...people}, contents:data.contents};
}

async function confirmedProject(selected: NewProject, view: ProjectPreview) {
  const {details, people, contents} = await material(selected, true);
  // Local keys came from the session and are bound to this exact frozen preview.
  const pair = selected.localText === true ? {engineer:view.engineer, reviewer:view.reviewer} : people;
  check(pair, changed);
  const form = {...details, ...pair};
  check(matches(view, form), changed);
  return {form, contents};
}

function engineeringCommissions(send: Send, session: string, current: () => void,
  change: (path: string, body: unknown) => Promise<void>): EngineeringCommission {
  const {list, select, source, path} = commissionSelection(send, session, true);
  const confirmed = new WeakMap<EngineeringOffer, NewProject | null>();
  async function offer(note: CommissionSource, data: unknown, creating: boolean): Promise<EngineeringOffer> {
    const {topicId,revision,text} = note;
    const receipt = record(data) && Object.hasOwn(data,"receivePreview");
    check(fields(data,"project topicId revision text creating" + (receipt ? " receivePreview" : "")) && data.topicId === topicId &&
      data.revision === revision && data.text === text && data.creating === creating && record(data.project), changed);
    const plan = await preview(data.project);
    current();
    check(!plan.basedOn && !localTextProject(plan) && plan.remaining > 0, changed);
    const base = {...plan,topicId,revision,text,target:"engineering" as const,creating};
    if (!receipt) return Object.freeze(base);
    const {receivePreview} = data;
    check(digest(receivePreview) && receivePreview !== plan.preview, changed);
    return Object.freeze({...base,receivePreview});
  }
  async function commit(view: EngineeringOffer, receive: boolean) {
    current();
    const selected = confirmed.get(view);
    check(selected !== undefined && confirmed.delete(view), changed);
    const {topicId,revision,id} = view;
    const preview = receive ? view.receivePreview : view.preview;
    check(digest(preview) && (!receive || preview !== view.preview), changed);
    const grant = {session,topicId,revision,preview,...(receive ? {receive:true} : {})};
    if (selected === null) return change(path + "/open",{...grant,id});
    const project = await confirmedProject(selected,view);
    await change(path + "/create",{...grant,...project});
  }
  return {
    list,
    async preview(note, item) {
      const original = select(note,item);
      const {topicId, revision} = original;
      const data = await send(path + "/preview", {session,topicId,revision,id:item.id});
      const view = await offer(original, data, false);
      check(view.id === item.id && view.title === item.title && view.orders === item.orders &&
        view.remaining === item.remaining && view.files.length === item.sources, changed);
      confirmed.set(view, null);
      return view;
    },
    async prepare(note, input, signal) {
      const original = source(note);
      const {topicId, revision} = original;
      check(input.localText !== true, changed);
      const {selected, form} = await proposedProject(input,current,send,session,signal);
      const data = await send(path + "/prepare", {session,topicId,revision,form});
      const view = await offer(original, data, true);
      signal?.throwIfAborted();
      check(matches(view,form) && view.remaining === view.orders, changed);
      confirmed.set(view, selected);
      return view;
    },
    give: view => commit(view,false),
    receive: view => commit(view,true),
  };
}

function readStations(ref: VersionRef, data: unknown): StationView {
  const oid = (s:unknown) => typeof s === "string" && /^[0-9a-f]{40}$/.test(s);
  check(fields(data,"version goal trial capsuleSha256 stamp available base stations") &&
    data.version === 1 && data.goal === ref.goal && data.trial === ref.trial &&
    data.capsuleSha256 === ref.capsuleSha256 && digest(data.stamp) && typeof data.available === "boolean" &&
    (data.base === null || oid(data.base)) && Array.isArray(data.stations) && data.stations.length <= 8);
  let last=0;
  for (const s of data.stations) {
    check(fields(s,"number state branch head ahead dirty path") && typeof s.number==="number" &&
      Number.isInteger(s.number) && s.number>last && s.number<=8 && s.branch==="zhan/w-"+s.number);
    last=s.number;
    if (s.state==="changed" || s.state==="incomplete") {
      check(s.head===null && s.ahead===null && s.dirty===null && s.path===null);
    } else {
      check((s.state==="ready" || s.state==="archived") && data.available && data.base && oid(s.head) &&
        typeof s.ahead==="number" && Number.isSafeInteger(s.ahead) && s.ahead>=0 &&
        (s.ahead===0)===(s.head===data.base) && typeof s.dirty==="boolean" && typeof s.path==="string" &&
        s.path.startsWith("/") && !/[\u0000-\u001f\u007f]/.test(s.path) && s.path.endsWith("/w-"+s.number));
    }
  }
  return data as StationView;
}

function versions(send: Send, session: string, sourceTitle: string, current: () => void,
  change: (path: string, body: unknown) => Promise<void>) {
  const offered = new WeakSet<VersionOffer>();
  return {
    async worktrees(ref: VersionRef, edit?: StationChange) {
      current();
      check(fields(ref,"goal trial capsuleSha256") && typeof ref.goal === "string" &&
        /^g-[0-9a-f]{10}$/.test(ref.goal) && digest(ref.trial) && digest(ref.capsuleSha256));
      if (edit) check(["create","archive","restore","recover"].includes(edit.op) && Number.isInteger(edit.station) &&
        edit.station>=1 && edit.station<=8 && digest(edit.expected));
      const data = await send("/worktrees/"+(edit?.op ?? "list"), {session,...ref,
        ...(edit ? {station:edit.station, expected:edit.expected} : {})});
      current();
      return readStations(ref,data);
    },
    async preview(ref: VersionRef, name: string): Promise<VersionOffer> {
      current();
      if (!title(name) || name === sourceTitle) throw new ProjectInputError("请为续修版取一个新的工程名称，限 40 字。");
      check(fields(ref,"goal trial capsuleSha256") && typeof ref.goal === "string" &&
        /^g-[0-9a-f]{10}$/.test(ref.goal) && digest(ref.trial) && digest(ref.capsuleSha256));
      const body = {session, goal:ref.goal, trial:ref.trial, capsuleSha256:ref.capsuleSha256, title:name};
      const data = await send("/versions/preview",body);
      check(record(data));
      const view = await preview(data);
      current();
      const origin = view.basedOn;
      check(origin && origin.title === sourceTitle && origin.goal === body.goal &&
        origin.trial === body.trial && origin.capsuleSha256 === body.capsuleSha256 &&
        view.title === name && view.orders === 1 && view.remaining === 1,changed);
      const result = view as VersionOffer;
      offered.add(result);
      return result;
    },
    async open(view: VersionOffer) {
      current();
      check(offered.delete(view),changed);
      const {goal,trial,capsuleSha256} = view.basedOn;
      await change("/versions/create",{session,goal,trial,capsuleSha256,title:view.title,preview:view.preview});
    },
  };
}

function followUps(send: Send, issued: WeakSet<ProjectFollowUp>) {
  const phases = ["recorded","queued","working","attention","returned","stopped","sentBack","accepted"];
  return {
    async read(view?: "progress"): Promise<ProjectFollowUps> {
      check(view === undefined || view === "progress");
      const data = await send(view ? "/follow-ups?view=progress" : "/follow-ups");
      check(fields(data,"items blocked") && Array.isArray(data.items) &&
        integer(data.blocked,0,Number.MAX_SAFE_INTEGER));
      const entries = new Set<string>(), links = new Set<string>();
      const names = new Map<string,string>(), revisions = new Map<string,number>();
      const items = data.items.map(item => {
        const detailed = view === "progress" && record(item) && Object.hasOwn(item,"progress");
        check(fields(item,"topicId revision id title link changed phase" + (detailed ? " progress" : "")) &&
          typeof item.topicId === "string" && /^d-[a-f0-9]{24}$/.test(item.topicId) &&
          integer(item.revision,1,Number.MAX_SAFE_INTEGER) && digest(item.id) &&
          typeof item.title === "string" && title(item.title) && digest(item.link) &&
          typeof item.changed === "boolean" && typeof item.phase === "string" && phases.includes(item.phase));
        if (detailed) {
          const value = item.progress;
          check(["recorded","queued","working","stopped"].includes(item.phase) && fields(value,"step round") &&
            (value.round === 1 || value.round === 2) && pendingSteps.some(step => step === value.step));
        }
        const key = item.topicId + "/" + item.id;
        check(!entries.has(key) && !links.has(item.link) &&
          (!names.has(item.id) || names.get(item.id) === item.title) &&
          (!revisions.has(item.topicId) || revisions.get(item.topicId) === item.revision));
        entries.add(key);
        links.add(item.link);
        names.set(item.id,item.title);
        revisions.set(item.topicId,item.revision);
        return Object.freeze(detailed ? {...item, progress:Object.freeze({...item.progress as PendingStep})} :
          {...item}) as ProjectFollowUp;
      });
      for (const item of items) issued.add(item);
      return {items,blocked:data.blocked};
    },
  };
}

function continuedWork(send: Send, session: string, relay: boolean,
  change: (path: string, body: unknown) => Promise<void>) {
  const options = new WeakSet<ContinuationOffer>();
  return {
    async offer() {
      const payload = await send("/continuation");
      check(fields(payload,"offer"));
      const row = payload.offer;
      if (row === null) return null;
      check(fields(row,"preview orders unfinished" + (relay ? " relay" : "")) &&
        (!relay || row.relay === true) && digest(row.preview) &&
        integer(row.orders,1,64) && integer(row.unfinished,1,row.orders));
      const item = Object.freeze({preview:row.preview, orders:row.orders, unfinished:row.unfinished,
        ...(relay ? {relay:true as const} : {})});
      options.add(item);
      return item;
    },
    async giveBack(item: ContinuationOffer) {
      check(options.delete(item),"请重新核对需续办的工单。");
      await change("/continue", {session, preview:item.preview, ...(relay ? {relay:true} : {})});
    },
  };
}

function continuationWatch(send: Send, session: string): ProjectWatch {
  const available = new WeakSet<ContinuedProject>();
  const phases = ["queued","working","waiting","attention","returned","stopped"];
  const view = (data: unknown): Continuations => {
    check(fields(data, "items blocked") && Array.isArray(data.items) && integer(data.blocked,0,1000000));
    const ids = new Set<string>();
    const items = data.items.map(row => {
      check(fields(row,"id title revision orders returned phase") && digest(row.id) && !ids.has(row.id)
        && title(row.title) && digest(row.revision) && integer(row.orders,1,64) &&
        integer(row.returned,0,row.orders) && typeof row.phase === "string" && phases.includes(row.phase) &&
        (row.phase !== "returned" || row.returned === row.orders) &&
        (row.phase !== "waiting" || row.returned < row.orders));
      ids.add(row.id);
      return Object.freeze({...row}) as ContinuedProject;
    });
    for (const item of items) if (item.phase !== "returned" && item.phase !== "stopped") available.add(item);
    return {items, blocked:data.blocked};
  };
  return {
    async read() { return view(await send("/continuations")); },
    async stop(item) {
      check(available.delete(item),"请重新核对工程续办状态。");
      const data = view(await send("/continuations/stop", {session, id:item.id, revision:item.revision}));
      check(data.items.some(row => row.id === item.id && (row.phase === "stopped" || row.phase === "returned")),
        "还不能确认已经停止，请重新打开工程项目查看。");
      return data;
    },
  };
}

// Neither owner secrets nor source bytes persist in this client. A cancelled
// preview releases its File references when the sheet drops the object.
export function shelfSession(token: () => string, request = stageERequest,
  navigate = (url: string) => location.replace(url), switching: (moving:boolean) => void = () => {}) {
  let active: {key:string; credential:string; client:ProjectShelf} | undefined;
  return (grant?: unknown, personal = false, scope?: DevelopmentScope): ProjectShelf | undefined => {
    const unavailable = record(grant) && grant.unavailable === true;
    const watching = personal && record(grant) && grant.watch === true;
    const following = personal && record(grant) && grant.followUps === true;
    const canAssign = following && record(grant) && grant.commission === true;
    const canDelegate = canAssign && record(grant) && grant.delegate === true;
    const focusGoal = !personal && record(grant) && typeof grant.focusGoal === "string" &&
      /^g-[a-f0-9]{10}$/.test(grant.focusGoal) ? grant.focusGoal : undefined;
    const localText = !!scope?.commissioned && "localText" in scope && scope.localText === true;
    const canContinue = !personal && localText && record(grant) && grant.continueWork === true;
    const relay = !personal && !!scope?.commissioned && !localText && record(grant) && grant.relayWork === true;
    const canVersion = !personal && localText && record(grant) && grant.versioning === true;
    const basedOn = canVersion && record(grant) && versionSource(grant.basedOn) &&
      grant.basedOn.title !== grant.title && scope?.commissioned && scope.orders === 1 ? grant.basedOn : undefined;
    if (!record(grant) || !(personal ? fields(grant, "mode session" + (unavailable ? " unavailable" : "") +
            (watching ? " watch" : "") + (following ? " followUps" : "") + (canAssign ? " commission" : "") +
            (canDelegate ? " delegate" : "")) :
          scope?.commissioned && fields(grant, "mode session title" + (canContinue ? " continueWork" : "") +
            (relay ? " relayWork" : "") +
            (focusGoal ? " focusGoal" : "") + (canVersion ? " versioning" : "") + (basedOn ? " basedOn" : "")) &&
          title(grant.title)) ||
        grant.mode !== (personal ? "personal" : "project") ||
        typeof grant.session !== "string" || !/^[a-f0-9]{32}$/.test(grant.session)) {
      active = undefined;
      return;
    }
    const {session} = grant;
    const key = JSON.stringify([session, grant.mode, grant.title, grant.unavailable, watching, canContinue, following, focusGoal,
      scope?.sources, scope?.files, scope?.commissioned ? scope.orders : undefined, localText, canVersion, basedOn,
      canAssign, canDelegate, relay]);
    const credential = token();
    if (key === active?.key && credential === active.credential) return active.client;
    const creating = new WeakMap<ProjectPreview, NewProject>();
    const opening = new WeakSet<ProjectPreview>();
    const issued = new WeakSet<ProjectFollowUp>();
    let pending = false;
    const current = () => check(active?.client === client && credential === token(), inactive);
    const send = async (path: string, body?: unknown) => {
      current();
      const result = await request(root + path, credential, body, 180000);
      current();
      if (result.status === 403) throw new Error(inactive);
      if (result.status === 409 && result.body?.pendingReplies === true)
        throw new ProjectInputError("仍有成员正在回复。请先等待或停止回复，再切换工作区。");
      if (result.status === 409 && result.body?.switchBusy === true)
        throw new Error("正在切换工作区。请等待当前操作完成，勿重复授权。");
      if (result.status === 409 && result.body?.projectExists === true)
        throw new ProjectInputError("工程名已登记，请重开原工程或另取名称。");
      if (result.status === 409 && path.startsWith("/commissions/")) {
        const message = result.body?.error;
        throw new ProjectInputError(result.body?.textScope === true && typeof message === "string" &&
          message.length <= 256 ? message : "想法、授权或工单余额已变化。请返回原话重新核对。");
      }
      check(result.status === 200 && result.body, result.status === 409 ?
        "工程或授权已变化。请核对项目名称、文件和身份后重新选择。" : "未能读取本机工程，请检查应用是否仍在运行。");
      return result.body;
    };
    const change = async (op: string, body: unknown) => {
      current();
      check(!pending, "正在切换，请勿重复操作。");
      pending = true;
      switching(true);
      try {
        const result = await send(op, body);
        check(fields(result, "launch") && typeof result.launch === "string");
        const match = /^http:\/\/127\.0\.0\.1:([1-9]\d{0,4})\/stage-e-genui\.html#launch=[a-zA-Z0-9_-]{43}$/.exec(result.launch);
        check(match && +match[1] <= 65535 && match[1] !== globalThis.location?.port, "无法确认本机工程地址。");
        current();
        active = undefined;
        navigate(result.launch);
      } catch (error) {
        switching(false);
        throw error;
      } finally {
        pending = false;
      }
    };
    const client: ProjectShelf = personal ? {
      mode:"personal", unavailable,
      ...(watching ? {watch:continuationWatch(send,session)} : {}),
      ...(following ? {followUps:followUps(send,issued)} : {}),
      ...(canAssign ? {commission:commissions(send,session,current,change)} : {}),
      ...(canDelegate ? {delegate:engineeringCommissions(send,session,current,change)} : {}),
      async list() { return list(await send("")); },
      async prepare(input, signal) {
        const {selected, form} = await proposedProject(input,current,send,session,signal);
        const view = await preview(await send("/preview", {form}));
        current();
        signal?.throwIfAborted();
        check(!view.basedOn && matches(view, form) && view.remaining === view.orders, changed);
        creating.set(view, selected);
        return view;
      },
      async inspect(id) {
        check(digest(id));
        const view = await preview(await send("/" + id));
        current();
        check(view.id === id);
        opening.add(view);
        return view;
      },
      async create(view) {
        current();
        const selected = creating.get(view);
        check(selected && creating.delete(view), changed);
        await change("/create", {preview:view.preview, ...await confirmedProject(selected,view)});
      },
      async reopen(view, from) {
        current();
        if (from !== undefined) {
          check(issued.has(from) && from.id === view.id && from.title === view.title,
            "请从当前想法重新核对原工程。");
        }
        check(opening.delete(view), changed);
        await change("/reopen", {id:view.id, preview:view.preview, ...(from ? {link:from.link} : {})});
      },
    } : {
      mode:"project", title:grant.title as string, localText,
      ...(focusGoal ? {focusGoal} : {}),
      ...(basedOn ? {basedOn:Object.freeze({...basedOn})} : {}),
      ...(canVersion ? {version:versions(send,session,grant.title as string,current,change)} : {}),
      ...(canContinue || relay ? {continueWork:continuedWork(send,session,relay,change)} : {}),
      async back() { await change("/return", {session}); },
    };
    active = {key, credential, client};
    return client;
  };
}
