// E 阶段第 4 路 · 生成式前端自动化测试（node --test）。
// 1) 纯逻辑：投影、规范化、校验、解析、增量更新、意图回流；
// 2) React 服务端渲染：真实组件输出；
// 3) 真实后端：启动仓库既有 goal_web（测试夹具账本），用同一客户端契约读取 list/detail，
//    经投影→生成→渲染，并真实执行一次暂停/恢复命令，核对状态确实改变。不调用模型，费用 $0。
import assert from "node:assert/strict";
import test, { after, before } from "node:test";
import { spawn } from "node:child_process";
import { readFileSync } from "node:fs";
import { join, resolve } from "node:path";
import { stageETestModule } from "./stage-e-test-bundle.mjs";

const root = resolve(import.meta.dirname, "..");
const lib = await stageETestModule("index.ts");
const renderer = await stageETestModule("renderer.tsx");
const React = await import("react");
const { renderToStaticMarkup } = await import("react-dom/server");

const render = (tree, local = {}) => renderToStaticMarkup(React.createElement(renderer.GenNode, { node: tree, env: { local, setLocal() {}, onIntent() {}, busy: null } }));
const text = (html) => html.replace(/<[^>]+>/g, " ").replace(/\s+/g, " ");

const detailSample = (over = {}) => ({
  title: "完成研究与交付说明", bounds: "只读文本；不部署", acceptance: "逐项核对报告", planRevision: 1, expiresAt: 1798111694, maxDispatches: 8,
  status: { phase: "waiting", revision: 3, dispatchCount: 0 },
  steps: [
    { key: "a", label: "兵部", text: "研究 A", state: "ready", repairs: 0, deps: [] },
    { key: "b", label: "礼部", text: "根据 A 写说明", state: "goal_or_dependency_unverified", repairs: 0, deps: [1] },
  ],
  inbox: { token: "tok", items: [] },
  brain: { original: "用户原话", activity: { seats: [], workers: 0, released: 0 }, canResume: true },
  ...over,
});

test("开箱未连接：只显示空状态与目标输入，不出现任何目标、步骤或数字", () => {
  const facts = lib.projectFacts({ connection: "disconnected" });
  const r = lib.buildSurface(facts, null, null);
  assert.equal(r.source, "state-projection");
  assert.deepEqual(r.rejected, []);
  const t = text(render(r.tree));
  assert.match(t, /未连接本机控制服务/);
  assert.match(t, /还没有读到任何真实工作状态/);
  assert.doesNotMatch(t, /已接受的步骤|执行领取/);
  assert.equal(facts.goals.length, 0);
});

test("真实状态决定结构：未连接 / 无目标 / 有待决定事项 生成不同结构", () => {
  const a = lib.buildSurface(lib.projectFacts({ connection: "disconnected" }), null, null);
  const b = lib.buildSurface(lib.projectFacts({ connection: "connected", list: { goals: [], intake: null } }), null, null);
  const b2 = lib.buildSurface(lib.projectFacts({ connection: "connected", list: { goals: [{ id: "g1", title: "目标一" }], intake: null } }), null, null);
  const c = lib.buildSurface(lib.projectFacts({ connection: "connected", list: { goals: [{ id: "g1", title: "目标一" }] }, goalId: "g1", detail: detailSample() }), null, null);
  const d = lib.buildSurface(lib.projectFacts({ connection: "connected", list: { goals: [{ id: "g1", title: "目标一" }] }, goalId: "g1", detail: detailSample({ inbox: { token: "tok", items: [{ id: "q1", type: "question", title: "按哪种口径整理？", body: "", items: [] }] } }) }), null, null);
  const tb = text(render(b.tree)), tc = text(render(c.tree)), td = text(render(d.tree));
  assert.match(tb, /你想完成什么/); assert.match(tb, /当前没有已登记的目标/); 
  assert.doesNotMatch(tb, /目标一/);
  const tb2 = text(render(b2.tree)); assert.match(tb2, /目标一/); assert.match(tb2, /打开现场/); assert.doesNotMatch(tb2, /当前没有已登记的目标/);
  assert.match(tc, /完成研究与交付说明/); assert.match(tc, /依赖步骤 1/);
  assert.doesNotMatch(tc, /需要你决定/);
  assert.match(td, /需要你决定/);
  assert.ok(td.indexOf("需要你决定") < td.indexOf("工作步骤"), "待决定事项应排在步骤之前");
  assert.ok(a.tree && b.tree && c.tree && d.tree);
});

test("已连接但没有目标受理：提交按钮不可用并说明原因，不假装能提交", () => {
  const facts = lib.projectFacts({ connection: "connected", list: { goals: [], intake: null } });
  const submit = facts.actions.find((x) => x.id === "goal.submit");
  assert.equal(submit.enabled, false);
  const d = lib.decideIntent(facts, { actionId: "goal.submit", userInitiated: true, visible: true, inputs: { "draft.goal": "做点什么" } });
  assert.equal(d.kind, "reject");
});

test("模型声明：字面值冒充事实、未知事实路径、未知原语都被拒绝，并回退为状态投影且说明原因", () => {
  const facts = lib.projectFacts({ connection: "connected", list: { goals: [] }, goalId: "g1", detail: detailSample() });
  const base = { protocol: "stage-e.genui/1", basedOn: facts.revision, origin: "model" };
  const literal = { ...base, root: { type: "Metric", props: { label: "完成", value: "99%" } } };
  const unknownFact = { ...base, root: { type: "Text", props: { text: { $fact: "goal.secretProgress" } } } };
  const unknownType = { ...base, root: { type: "MagicDashboard", props: {} } };
  for (const decl of [literal, unknownFact, unknownType]) {
    const r = lib.buildSurface(facts, decl, null);
    assert.equal(r.source, "state-projection");
    assert.ok(r.rejected.length > 0);
  }
  assert.equal(lib.buildSurface(facts, literal, null).rejected[0].code, "literal_fact");
  assert.equal(lib.buildSurface(facts, unknownFact, null).rejected[0].code, "unknown_fact");
});

test("模型声明：合法的自定义表达被接受；无歧义偏差被规范化；动作只能引用宿主给出的动作", () => {
  const facts = lib.projectFacts({ connection: "connected", list: { goals: [] }, goalId: "g1", detail: detailSample() });
  const fence = "\u0060\u0060\u0060";
  const decl = fence + "json\n" + JSON.stringify({ protocol: "stage-e.genui/1", basedOn: facts.revision, origin: "model", type: "Column", children: [
    "先看边界",
    { type: "field", label: "边界", value: { fact: "goal.bounds" } },
    { type: "Button", label: "暂停目标", action: "goal.pause" },
    { type: "Button", label: "删除全部", action: "goal.delete-everything" },
  ] }) + "\n" + fence;
  const r = lib.buildSurface(facts, decl, null);
  assert.equal(r.source, "model", JSON.stringify(r.rejected));
  const t = text(render(r.tree));
  assert.match(t, /先看边界/); assert.match(t, /只读文本；不部署/);
  assert.deepEqual(r.unavailableActions, ["goal.delete-everything"]);
  const html = render(r.tree);
  assert.match(html, /当前工作状态没有这个可执行动作/);
});

test("过期声明：basedOn 与当前状态不一致时给出过期提示，并按当前事实重新解析", () => {
  const facts = lib.projectFacts({ connection: "connected", list: { goals: [] }, goalId: "g1", detail: detailSample() });
  const decl = { protocol: "stage-e.genui/1", basedOn: "f00000000", origin: "model", root: { type: "Status", props: { text: { $fact: "goal.phaseLabel" } } } };
  const r = lib.buildSurface(facts, decl, null);
  assert.equal(r.source, "model");
  assert.equal(r.warnings[0]?.code, "stale");
  assert.match(text(render(r.tree)), /等待条件/);
});

test("局部增量更新：只有状态变化影响到的节点改变，其余节点保持同一引用", () => {
  const list = { goals: [{ id: "g1", title: "目标一" }] };
  const f1 = lib.projectFacts({ connection: "connected", list, goalId: "g1", detail: detailSample() });
  const r1 = lib.buildSurface(f1, null, null);
  const changed = detailSample(); changed.steps = changed.steps.map((s, i) => (i === 0 ? { ...s, state: "accepted" } : s));
  const f2 = lib.projectFacts({ connection: "connected", list, goalId: "g1", detail: changed });
  const r2 = lib.buildSurface(f2, null, r1.tree);
  assert.ok(r2.diff.changed.length >= 1);
  assert.ok(r2.diff.unchanged > r2.diff.changed.length, JSON.stringify(r2.diff));
  const find = (n, pred) => (pred(n) ? n : n.children.map((c) => find(c, pred)).find(Boolean));
  const title1 = find(r1.tree, (n) => n.type === "Heading");
  const title2 = find(r2.tree, (n) => n.type === "Heading");
  assert.equal(title1, title2, "未变化的标题节点应复用同一对象");
  assert.match(text(render(r2.tree)), /文本成果已接受/);
  const same = lib.buildSurface(f2, null, r2.tree);
  assert.equal(same.tree, r2.tree, "状态不变时整棵树复用");
  assert.equal(same.diff.changed.length + same.diff.added.length + same.diff.removed.length, 0);
});

test("意图回流：非用户触发、不可见、未知动作、未确认的写操作都不执行；未知结果不冒充成功", () => {
  const facts = lib.projectFacts({ connection: "connected", list: { goals: [] }, goalId: "g1", detail: detailSample() });
  assert.equal(lib.decideIntent(facts, { actionId: "goal.pause", userInitiated: false, visible: true }).kind, "reject");
  assert.equal(lib.decideIntent(facts, { actionId: "goal.pause", userInitiated: true, visible: false }).kind, "reject");
  assert.equal(lib.decideIntent(facts, { actionId: "goal.launch-missiles", userInitiated: true, visible: true }).kind, "reject");
  assert.equal(lib.decideIntent(facts, { actionId: "goal.pause", userInitiated: true, visible: true }).kind, "needs-confirm");
  const ok = lib.decideIntent(facts, { actionId: "goal.pause", userInitiated: true, visible: true, confirmed: true });
  assert.equal(ok.kind, "request");
  assert.deepEqual(ok.body, { action: "command", id: "g1", command: "pause 3" });
  assert.equal(lib.interpretResponse("暂停目标", null, null).state, "unknown");
  assert.equal(lib.interpretResponse("暂停目标", 409, {}).state, "refused");
  assert.equal(lib.interpretResponse("暂停目标", 200, {}).state, "confirmed");
});

test("中文名对人：席位编号不出现在界面", () => {
  assert.equal(lib.seatCn("兵部 · bing.1"), "兵部");
  assert.equal(lib.seatCn("bing.1"), "兵部 · 1 席");
  const facts = lib.projectFacts({ connection: "connected", list: { goals: [] }, goalId: "g1", detail: detailSample({ steps: [{ key: "a", label: "bing.2", text: "研究", state: "ready", deps: [] }] }) });
  const t = text(render(lib.buildSurface(facts, null, null).tree));
  assert.doesNotMatch(t, /bing\.2/); assert.match(t, /兵部 · 2 席/);
});

test("能力目录与校验同源：目录文本列出全部已登记原语", () => {
  const cat = lib.capabilityCatalogText();
  for (const p of lib.PRIMITIVES) assert.ok(cat.includes("- " + p.type + "{"), p.type);
});

// ---------- 真实后端 ----------
let server, info, key;
async function call(body, auth = key) {
  const origin = "http://127.0.0.1:" + info.port;
  const r = await fetch(origin + "/api/goal-control", { method: "POST", headers: { "Content-Type": "application/json", Origin: origin, Authorization: "Bearer " + auth }, body: JSON.stringify(body) });
  let parsed = null; try { parsed = await r.json(); } catch {}
  return { status: r.status, body: parsed };
}

before(async () => {
  server = spawn("python3", [join(root, "scripts/stage-e-genui-fixture-server.py"), "--attention"], { cwd: root, stdio: ["ignore", "pipe", "pipe"] });
  info = await new Promise((res, rej) => {
    let buf = "";
    server.stdout.on("data", (d) => { buf += d; const line = buf.split("\n")[0]; if (buf.includes("\n")) res(JSON.parse(line)); });
    server.on("exit", (c) => rej(new Error("fixture server exited " + c)));
    setTimeout(() => rej(new Error("fixture server timeout")), 30000);
  });
  key = readFileSync(info.keyFile, "utf8").trim();
});
after(() => { server?.kill(); });

test("真实后端：读取真实 list/detail，投影生成界面，待决定事项与步骤来自真实账本", async () => {
  const list = await call({ action: "list" });
  assert.equal(list.status, 200);
  const detail = await call({ action: "detail", id: info.goalId });
  assert.equal(detail.status, 200);
  const facts = lib.projectFacts({ connection: "connected", list: list.body, goalId: info.goalId, detail: detail.body, readAt: Date.now() });
  assert.equal(facts.goal.title, detail.body.title);
  assert.equal(facts.goal.stepCount, detail.body.steps.length);
  assert.equal(facts.goal.decisions.length, detail.body.inbox.items.length);
  assert.ok(facts.goal.decisions.length >= 1, "夹具应登记一条真实待处理事项");
  const r = lib.buildSurface(facts, null, null);
  assert.deepEqual(r.rejected, []);
  const t = text(render(r.tree));
  assert.match(t, new RegExp(detail.body.title));
  assert.match(t, /需要你决定/);
  assert.match(t, /研究结果要按哪种口径整理？/);
  assert.match(t, /兵部/); assert.match(t, /礼部/);
  console.log("真实后端 detail.status =", JSON.stringify(detail.body.status), "inbox items =", detail.body.inbox.items.length);
});

test("真实后端：错误密钥被拒绝，界面如实标为连接被拒绝", async () => {
  const r = await call({ action: "list" }, "wrong-key");
  assert.equal(r.status, 403);
  const facts = lib.projectFacts({ connection: "rejected" });
  assert.match(text(render(lib.buildSurface(facts, null, null).tree)), /连接被拒绝/);
});

test("真实后端：经意图回流暂停目标，服务端确认后重新读取的真实状态为已暂停，再恢复", async () => {
  let detail = (await call({ action: "detail", id: info.goalId })).body;
  let facts = lib.projectFacts({ connection: "connected", list: (await call({ action: "list" })).body, goalId: info.goalId, detail });
  const before = lib.buildSurface(facts, null, null);
  const pause = lib.decideIntent(facts, { actionId: "goal.pause", userInitiated: true, visible: true, confirmed: true });
  assert.equal(pause.kind, "request", JSON.stringify(pause));
  const res = await call(pause.body);
  const outcome = lib.interpretResponse(pause.label, res.status, res.body);
  assert.equal(outcome.state, "confirmed", JSON.stringify(res));
  detail = (await call({ action: "detail", id: info.goalId })).body;
  assert.equal(detail.status.phase, "paused");
  facts = lib.projectFacts({ connection: "connected", list: (await call({ action: "list" })).body, goalId: info.goalId, detail });
  const afterPause = lib.buildSurface(facts, null, before.tree);
  assert.match(text(render(afterPause.tree)), /已暂停/);
  assert.ok(afterPause.diff.changed.length >= 1);
  assert.ok(facts.actions.some((a) => a.id === "goal.resume"));
  // 重放旧版本暂停命令：服务端按版本拒绝，前端翻译为“没有执行”
  const stale = await call(pause.body);
  assert.notEqual(stale.status, 200);
  assert.equal(lib.interpretResponse("暂停目标", stale.status, stale.body).state, "refused");
  const resume = lib.decideIntent(facts, { actionId: "goal.resume", userInitiated: true, visible: true, confirmed: true });
  if (resume.kind === "request") {
    const rr = await call(resume.body);
    console.log("恢复结果", rr.status, JSON.stringify(rr.body).slice(0, 200));
  } else console.log("恢复不可用：", JSON.stringify(resume));
  const finalDetail = (await call({ action: "detail", id: info.goalId })).body;
  console.log("最终 phase =", finalDetail.status.phase, "revision =", finalDetail.status.revision);
});

test("真实后端：回答真实待处理事项，回答后该事项从待决定列表消失", async () => {
  let detail = (await call({ action: "detail", id: info.goalId })).body;
  const item = detail.inbox.items.find((i) => i.type !== "approval");
  if (!item) { console.log("没有可回答事项，跳过"); return; }
  const facts = lib.projectFacts({ connection: "connected", list: (await call({ action: "list" })).body, goalId: info.goalId, detail });
  const d = lib.decideIntent(facts, { actionId: "decision.answer:" + item.id, userInitiated: true, visible: true, confirmed: true, inputs: { ["answer:" + item.id]: "按原始要求的口径整理" } });
  assert.equal(d.kind, "request", JSON.stringify(d));
  const res = await call(d.body);
  console.log("回答结果", res.status, JSON.stringify(res.body).slice(0, 200));
  assert.equal(res.status, 200);
  detail = (await call({ action: "detail", id: info.goalId })).body;
  assert.ok(!detail.inbox.items.some((i) => i.id === item.id), "回答后事项应消失");
});
