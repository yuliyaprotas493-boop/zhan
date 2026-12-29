/** Owner selection and one-time handoff. Run with node 24. */
import { shelfSession, type NewProject, type ProjectForm, type PublicPerson } from "./projectShelf.ts";
import type { stageERequest } from "./stageEClient.ts";
import type { DevelopmentScope } from "./development";

function expect(ok: unknown) {
  if (!ok) throw new Error("工程切换不符合核对结果");
}
async function refused(call: Promise<unknown>) {
  try { await call; } catch { return; }
  throw new Error("本次操作应拒绝");
}
const session = "d".repeat(32);
const grant = {mode:"personal", session};
const project = {mode:"project", title:"目录维护", session};
const scope: DevelopmentScope = {
  commissioned:true, orders:1, files:2, sources:2, model:"受托工程作者", calls:0,
};
const id = "1".repeat(64), preview = "2".repeat(64);
const launch = "http://127.0.0.1:12111/stage-e-genui.html#launch=" + "a".repeat(43);
const engineer = {member:"cheng", instance:"one", family:"gpt", public_key:"1".repeat(64)};
const reviewer = {member:"shen", instance:"two", family:"check", public_key:"2".repeat(64)};
const json = (row: Partial<PublicPerson>, name = "public.json") => new File([JSON.stringify(row)], name);
function selected(name="ui/menu.ts", text="返回项目") {
  const file = new File([text], name.split("/").at(-1));
  Object.defineProperty(file, "webkitRelativePath", {value:"目录/" + name});
  return file;
}
const input: NewProject = {
  title:project.title, orders:1, engineer:json(engineer), reviewer:json(reviewer),
  sources:[selected(), selected("main.ts", "import './ui/menu'\r\n")],
};
const calls: {path:string; body:unknown}[] = [], visited: string[] = [];
let token = "", redirect = launch, changed = {}, saved: ProjectForm;
const request: typeof stageERequest = async (path, credential, body) => {
  expect(credential === token);
  calls.push({path, body});
  if (path.endsWith("/preview")) saved = structuredClone((body as {form:ProjectForm}).form);
  if (path.endsWith("/preview") || path.endsWith("/" + id))
    return {status:200, body:{...saved, remaining:body ? 1 : 0, id, preview, ...changed}};
  if (!body) return {status:200, body:{items:[{id, title:project.title, orders:1, sources:2}], blocked:1, ...changed}};
  return {status:200, body:{launch:redirect}};
};
const bind = shelfSession(() => token, request, url => { visited.push(url); });
expect(!bind() && !bind(grant) && !bind(project, true) && !bind(project, false) &&
  !bind(grant, false, scope) && !bind({...grant, leak:"x"}, true));
const client = bind(grant, true);
if (client?.mode !== "personal") throw new Error();
expect(client === bind({...grant}, true) && !calls.length);
const stop = new AbortController();
const cancelled = client.prepare(input, stop.signal);
stop.abort();
await refused(cancelled);
expect(!calls.length);
for (const bad of [
  {sources:[]}, {sources:[selected("../main.ts")]}, {sources:[selected(".identity")]},
  {sources:[selected("lib/index.ts"), selected("lib/index.ts")]},
  {sources:[selected("text", "\r") ]}, {sources:[selected("text", "\0")]},
  {sources:[selected("backup", JSON.stringify({secret:"a".repeat(64)}))]},
  {sources:[new File([new Uint8Array([255])], "bad")]}, {orders:65},
  {engineer:json(engineer,"private.json")}, {engineer:json({...engineer,public_key:"0".repeat(64)})},
  {engineer:new File([JSON.stringify({...engineer, secret:"x"})], "public.json")},
  {engineer:new File([JSON.stringify(engineer).replace("{", '{"member":"fake",')], "public.json")},
  {reviewer:json({...reviewer, family:"OpenAI"})}, {reviewer:json({...reviewer, member:"Cheng"})},
  {reviewer:json({...reviewer, public_key:engineer.public_key})}, {title:"../非工程"},
]) await refused(client.prepare({...input, ...bad}));
expect(!calls.length);
const first = await client.prepare(input);
expect(first.files[0].path === "ui/menu.ts" && first.files[0].size === 12 && first.remaining === 1 &&
  !JSON.stringify(calls).includes("返回项目") && calls.length === 1 && calls[0].path.endsWith("/preview"));
expect(Object.isFrozen(first) && Object.isFrozen(first.files) && Object.isFrozen(first.files[0]) &&
  Object.isFrozen(first.engineer));
await refused(client.reopen(first));
await refused(client.create({...first}));
await refused(client.inspect("../../x"));
expect(calls.length === 1);
const mutable = selected();
const before = await client.prepare({...input, sources:[mutable]});
mutable.arrayBuffer = async () => new TextEncoder().encode("调换文件").buffer;
await refused(client.create(before));
const identity = json(engineer);
const row = await client.prepare({...input, engineer:identity});
identity.arrayBuffer = () => json({...engineer, instance:"another"}).arrayBuffer();
await refused(client.create(row));
for (changed of [{title:"另一个工程"}, {orders:2}, {files:[]}, {remaining:0}, {preview:"bad"}, {extra:"x"},
  {engineer:{...engineer, public_key:"9".repeat(64)}}]) await refused(client.prepare(input));
expect(calls.every(c => c.path.endsWith("/preview")));
changed = {};
await client.create(first);
const body = calls.at(-1).body as {form:ProjectForm; contents:string[]};
expect(body.form.files[0].sha256 === first.files[0].sha256 && body.contents.length === 2 &&
  body.contents[0] === btoa(String.fromCharCode(...new TextEncoder().encode("返回项目"))) &&
  visited.length === 1 && visited[0] === launch);
await refused(client.create(first));
await refused(client.list());

const from = bind(grant, true);
if (from?.mode !== "personal") throw new Error();
expect((await from.list()).blocked === 1);
changed = {private:"x"};
await refused(from.list());
changed = {};
const old = await from.inspect(id);
expect(old.remaining === 0);
await refused(from.create(old));
const late = from.inspect(id);
const destination = bind(project, false, scope);
await refused(late);
await refused(from.reopen(old));
if (destination?.mode !== "project") throw new Error();
await destination.back();
expect(calls.at(-1).path.endsWith("/return") && JSON.stringify(calls.at(-1).body) === JSON.stringify({session}));
for (redirect of [launch.replace("127.0.0.1", "localhost"), launch + "&x=y", launch.replace("12111", "99999"),
  launch.replace("/stage-e", "/other"), launch.slice(0,-1)]) {
  const test = bind({...grant, unavailable:true}, true);
  if (test?.mode !== "personal" || !test.unavailable) throw new Error();
  const prior = await test.inspect(id);
  await refused(test.reopen(prior));
  await refused(test.reopen(prior));
}
expect(visited.length === 2);
redirect = launch;
const next = bind(grant, true);
if (next?.mode !== "personal") throw new Error();
const restart = await next.inspect(id);
const stale = next.reopen(restart);
token = "replaced";
await refused(stale);
expect(visited.length === 2);
const last = bind(grant, true);
if (last?.mode !== "personal") throw new Error();
await last.reopen(await last.inspect(id));
expect(visited.length === 3);
console.log("工程清单、公开身份、内容复核、授权变化与一次性切换检查通过");
