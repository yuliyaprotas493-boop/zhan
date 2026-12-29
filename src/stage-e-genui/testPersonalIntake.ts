/** Owner-to-project client contract. No browser storage, key or server required. */
import { intakeSession } from "./personalIntake.ts";
import type { StageEBody, stageERequest } from "./stageEClient.ts";
import type { DevelopmentScope } from "./development";
const scope: DevelopmentScope = {
  commissioned: true, calls: 0, model: "受托工程作者", sources: 3, files: 3, orders: 2,
};
const ref = "a".repeat(64), link = "b".repeat(32), preview = "c".repeat(64);
const topic = { ref, title: "改一下首页", revised: true };
const item = { ref, preview, text: "  改一下首页🎁\n保留原来的颜色　", revised: true, project: "甲 · alpha",
  engineer: "author-7", reviewer: "review-2", paths: ["首页.html","lib/menu.ts","style.css"],
  files: 3, sources: 3, remaining: 1, limit: 2 };
let token = "", calls = 0;
let response: StageEBody = { items: [topic] };
const writes: Array<{ path: string; body: unknown }> = [];
const request: typeof stageERequest = async (path, credential, body) => {
  if (token !== credential) throw new Error("凭据不符");
  calls++;
  if (body !== undefined) writes.push({ path, body });
  return { status: 200, body: response };
};
function expect(ok: unknown) {
  if (!ok) throw new Error("个人想法契约不符");
}
async function denied(action: Promise<unknown>) {
  try { await action; } catch { return; }
  throw new Error("应拒绝该次选择或交办");
}
const bind = intakeSession(() => token, request);
expect(!bind() && !bind(link, undefined) && !bind(link + "z", scope));
const client = bind(link, scope);
expect(client === bind(link, { ...scope }) && !calls);
expect((await client.list())[0].ref === ref);
for (const items of [[topic, topic], [{ ...topic, details: "私有" }], [{ ...topic, goalId: 2 }], [{}]]) {
  response = { items };
  await denied(client.list());
}
const before = calls;
await denied(client.preview("../"));
expect(before === calls);
for (const bad of [{ ref: preview }, { history: [] }, { preview: "x" }, { reviewer: item.engineer },
  { text: "" }, { text: "x".repeat(1025) }, { text: "\uD800" }, { goalId: "g-0123456789" },
  { sources: 4 }, { limit: 3 }, { remaining: -1 }, { remaining: 0.5 }, { remaining: 3 },
  { files: 4 }, { paths: [] }, { paths: ["a","a","c"] }, { paths: ["a","b","../c"] },
  { paths: ["/private/notes","b","c"] }, { goalId: "other", changedSinceOrder: true }]) {
  response = { ...item, ...bad };
  await denied(client.preview(ref));
}
for (const previous of [{ ...item, remaining: 0 }, { ...item, goalId: "g-0123456789", changedSinceOrder: true }]) {
  response = previous;
  await denied(client.submit(await client.preview(ref)));
}
response = { ...item };
const selected = await client.preview(ref);
expect(!writes.length && Object.isFrozen(selected) && Object.isFrozen(selected.paths) && selected.text === item.text);
await denied(client.submit({ ...selected }));
response = { id: "g-0123456789" };
expect(await client.submit(selected) === response.id);
await denied(client.submit(selected));
expect(writes.length === 1 && writes[0].path.endsWith("/" + ref) &&
  JSON.stringify(writes[0].body) === JSON.stringify({ preview }));

response = { ...item };
const late = client.preview(ref);
const replacement = bind("d".repeat(32), scope);
await denied(late);
await denied(client.list());
const old = await replacement.preview(ref);
token = "second";
await denied(replacement.submit(old));
const active = bind("d".repeat(32), scope);
expect(active !== replacement);
await denied(active.submit(old));
const fresh = await active.preview(ref);
const posted = active.submit(fresh);
bind();
await denied(posted);
await denied(active.preview(ref));
expect(writes.length === 2);
console.log("PASS 选择器授权、隐私、单次交办、撤销和迟到响应");
