/** The local choice is per creation, never an extra field in a wire form. Run with Node 24. */
import type { stageERequest } from "./stageEClient.ts";
import { localTextProject, shelfSession, type NewProject, type ProjectForm } from "./projectShelf.ts";

function expect(ok: unknown) {
  if (!ok) throw new Error("本机文字修订与授权不符");
}
async function refused(call: Promise<unknown>) {
  try { await call; } catch { return; }
  throw new Error("本次操作应拒绝");
}

const grant = {mode:"personal", session:"a".repeat(32)};
const id = "1".repeat(64), preview = "2".repeat(64);
const engineer = {member:"local-text-editor", family:"rust-text-edit-v1",
  public_key:"01".repeat(32), instance:"engineer-72cd6e8422c407fb6d098690f1130b7d"};
const reviewer = {member:"local-text-auditor", family:"python-text-check-v1",
  public_key:"02".repeat(32), instance:"reviewer-75877bb41d393b5fb8455ce60ecd8dda"};
const pair = {engineer, reviewer};
const ordinary = {member:"author", family:"gpt", instance:"ordinary", public_key:"3".repeat(64)};
const file = (identity: unknown) => new File([JSON.stringify(identity)], "public.json");
const data = {title:"修订术语", orders:1, sources:[new File(["标题"], "说明.MD"), new File(['["标题"]'], "记录.json")]};
const local: NewProject = {...data, localText:true};
const calls: {op:string; body:unknown}[] = [];
let changed = {}, saved: ProjectForm, abort: AbortController | undefined;
const request: typeof stageERequest = async (path, _, body) => {
  const op = path.split("/").at(-1);
  calls.push({op, body});
  if (op === "programs") {
    abort?.abort();
    return {status:200, body:structuredClone({...pair, ...changed})};
  }
  if (op === "preview") saved = structuredClone((body as {form:ProjectForm}).form);
  if (op === "preview" || op === id)
    return {status:200, body:structuredClone({...saved, remaining:1, id, preview, ...changed})};
  return {status:200, body:{launch:"http://127.0.0.1:12456/stage-e-genui.html#launch=" + "x".repeat(43)}};
};
const bind = shelfSession(() => "", request, () => {});
const client = bind(grant, true);
if (client?.mode !== "personal") throw new Error();
for (const input of [
  {...data, engineer:file(engineer), reviewer:file(reviewer)},
  {...data, engineer:file(ordinary), reviewer:file(reviewer)},
  {...data, engineer:file({...ordinary, family:engineer.family}),
    reviewer:file({member:"other", family:"other", instance:"other", public_key:"4".repeat(64)})},
  {...local, engineer:file(ordinary)}, {...local, reviewer:file(reviewer)},
  {...local, sources:[new File(["正文"], "app.ts")]}, {...local, sources:[new File(["["], "记录.JSON")]},
]) await refused(client.prepare(input as NewProject));
const stop = new AbortController();
const stopped = client.prepare(local, stop.signal);
stop.abort();
await refused(stopped);
expect(!calls.length);
abort = new AbortController();
await refused(client.prepare(local, abort.signal));
abort = undefined;
for (changed of [
  {other:"unexpected"}, {engineer:ordinary}, {engineer:reviewer, reviewer:engineer},
  {engineer:{...engineer, private_key:"extra"}}, {reviewer:{...reviewer, member:"Local-text-auditor"}},
  {engineer:{...engineer, instance:"engineer-" + "0".repeat(32)}},
  {reviewer:{...reviewer, instance:"reviewer-" + engineer.instance.slice(9), public_key:engineer.public_key}},
]) await refused(client.prepare(local));
expect(calls.length && calls.every(c => c.op === "programs" && JSON.stringify(c.body) === JSON.stringify({session:grant.session})));
changed = {};
calls.length = 0;
const mutable = new File(["原文"], "说明.txt");
const previous = await client.prepare({...local, sources:[mutable]});
mutable.arrayBuffer = async () => new TextEncoder().encode("新文").buffer;
await refused(client.create(previous));
expect(calls.every(c => c.op !== "create"));
calls.length = 0;
const view = await client.prepare(local);
expect(localTextProject(view) && Object.isFrozen(view.engineer) && Object.isFrozen(view.reviewer));
expect(calls.map(c => c.op).join() === "programs,preview" && !JSON.stringify(calls).includes("标题") &&
  Object.keys(saved).sort().join() === "engineer,files,orders,reviewer,title");
await refused(client.create({...view}));
await client.create(view);
const sent = calls.at(-1).body as {form:ProjectForm; contents:string[]};
expect(calls.length === 3 && calls[2].op === "create" && JSON.stringify(sent.form) === JSON.stringify(saved) &&
  sent.contents.length === 2 && sent.contents[0] === btoa(String.fromCharCode(...new TextEncoder().encode("标题"))));

const next = bind(grant, true);
if (next?.mode !== "personal") throw new Error();
calls.length = 0;
for (changed of [{engineer:ordinary}, {reviewer:{...reviewer, instance:"bad"}}, {files:[{...saved.files[0], path:"src.js"}]}])
  await refused(next.inspect(id));
changed = {};
expect(localTextProject(await next.inspect(id)) && calls.every(c => c.op === id && c.body === undefined));
const scope = {commissioned:true, orders:1, files:2, sources:2, model:"受托工程作者", calls:0} as const;
const project = {...grant, mode:"project", title:data.title};
const pending = next.prepare(local);
const normal = bind(project, false, scope);
await refused(pending);
const marked = {...scope, localText:true} as const;
const current = bind(project, false, marked);
expect(normal?.mode === "project" && !normal.localText && current?.mode === "project" && current.localText &&
  current !== normal && !bind({...project, localText:true}, false, marked));
console.log("本机文字修订的选择、身份核对、取消、创建与重开检查通过");
