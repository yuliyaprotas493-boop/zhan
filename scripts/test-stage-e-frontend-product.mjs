// Stage E 前端产品化测试：新原语、无歧义规范化、安全降级、无障碍与手机端布局结构（node --test）。
import assert from "node:assert/strict";
import test from "node:test";
import { stageETestModule } from "./stage-e-test-bundle.mjs";

const lib = await stageETestModule("index.ts");
const proto = await stageETestModule("protocol.ts");
const wb = await stageETestModule("workbenchFacts.ts");
const renderer = await stageETestModule("renderer.tsx");
const React = await import("react");
const { renderToStaticMarkup } = await import("react-dom/server");

const render = (tree, local = {}) =>
  renderToStaticMarkup(React.createElement(renderer.GenNode, { node: tree, env: { local, setLocal() {}, onIntent() {}, busy: null } }));
const text = (html) => html.replace(/<[^>]+>/g, " ").replace(/\s+/g, " ");

test("新原语目录：Prose / Callout / Tabs 已登记且与校验同源", () => {
  const catalog = lib.capabilityCatalogText();
  for (const name of ["Prose", "Callout", "Tabs"]) {
    assert.match(catalog, new RegExp(`- ${name}\\{`));
    assert.ok(proto.PRIMITIVE_BY_TYPE.has(name));
  }
});

test("无歧义规范化：Card/Badge/Markdown/Accordion/KV/Input 正确归一并记录 notes", () => {
  const facts = lib.projectFacts({ connection: "disconnected" });
  const decl = {
    protocol: "stage-e.genui/1",
    basedOn: facts.revision,
    origin: "model",
    root: {
      type: "Card",
      title: "说明",
      children: [
        { type: "Badge", text: { $fact: "connection.label" }, tone: "active" },
        { type: "Markdown", text: "# 结论\n- 第一条\n- **重点** `code`" },
        { type: "KV", label: "状态", value: { $fact: "connection.state" } },
        { type: "Accordion", title: "细节", children: [{ type: "Input", name: "note", label: "备注" }] },
      ],
    },
  };
  const r = lib.buildSurface(facts, decl, null);
  assert.equal(r.source, "model", JSON.stringify(r.rejected));
  const html = render(r.tree);
  assert.match(html, /class="g-section/);
  assert.match(html, /class="g-status/);
  assert.match(html, /class="g-prose/);
  assert.match(html, /<li>第一条<\/li>/);
  assert.match(html, /<strong>重点<\/strong>/);
  assert.match(html, /<code class="g-inline-code">code<\/code>/);
  assert.match(html, /class="g-disclosure"/);
});

test("Prose 安全渲染：不执行 HTML/XSS 注入，按纯文本转义", () => {
  const facts = lib.projectFacts({ connection: "disconnected" });
  const decl = {
    protocol: "stage-e.genui/1",
    basedOn: facts.revision,
    origin: "model",
    root: { type: "Prose", props: { text: "<script>alert(1)</script>\n\n> 引用一段话" } },
  };
  const r = lib.buildSurface(facts, decl, null);
  assert.equal(r.source, "model");
  const html = render(r.tree);
  assert.doesNotMatch(html, /<script>/);
  assert.match(html, /&lt;script&gt;alert\(1\)&lt;\/script&gt;/);
  assert.match(html, /<blockquote class="g-quote">引用一段话<\/blockquote>/);
});

test("Tabs 无障碍与局部状态切换：渲染 role=tablist/tab/tabpanel 并按 local 切换面板", () => {
  const facts = lib.projectFacts({ connection: "disconnected" });
  const decl = {
    protocol: "stage-e.genui/1",
    basedOn: facts.revision,
    origin: "model",
    root: {
      type: "Tabs",
      props: { name: "facets", labels: "概览、证据" },
      children: [
        { type: "Text", props: { text: "这是概览内容" } },
        { type: "Text", props: { text: "这是证据内容" } },
      ],
    },
  };
  const r = lib.buildSurface(facts, decl, null);
  assert.equal(r.source, "model");
  const html1 = render(r.tree, {});
  assert.match(html1, /role="tablist"/);
  assert.match(html1, /role="tab"[^>]*aria-selected="true"[^>]*>概览/);
  assert.match(html1, /这是概览内容/);
  assert.doesNotMatch(html1, /这是证据内容/);

  const html2 = render(r.tree, { "tabs:facets": "证据" });
  assert.match(html2, /role="tab"[^>]*aria-selected="true"[^>]*>证据/);
  assert.match(html2, /这是证据内容/);
  assert.doesNotMatch(html2, /这是概览内容/);
});

test("Workbench 回退投影：决策置顶、成果直达、证据分页（Tabs）", () => {
  const facts = wb.projectWorkbenchFacts({
    connection: "connected",
    workspaces: [{ id: "g1", title: "研究本地检索", statusLabel: "等待你决定", shape: "compare" }],
    goalId: "g1",
    readAt: Date.now(),
    sse: { state: "已订阅实时推送", updates: 1 },
    view: {
      id: "g1",
      text: "研究本地检索",
      status: "awaiting_decision",
      statusLabel: "等待你决定",
      shape: "compare",
      planner: "local",
      paused: false,
      costLabel: "0（仅本机零费用能力）",
      stateDiffLabel: "v1 · +1 / ~0 / -0",
      kernel: {
        verdict: "PASS",
        structureDigest: "d1",
        stateDigest: "s1",
        waves: [],
        waveCount: 1,
        units: [{ id: "u1", purpose: "对比 SQLite 与 JSONL", stateLabel: "已完成", depsLabel: "无前置依赖", artifactsLabel: "" }],
        unitCount: 1,
        doneCount: 1,
      },
      organization: { stations: [{ id: "st1", key: "工部", state: "idle", authoritySeat: "工部", ownsLabel: "src/" }], board: [] },
      runtime: { receipts: [], receiptCount: 0, maxPeakTreeRssKb: 1024, sandboxes: "bwrap" },
      decisions: [{ id: "d1", pending: true, approval: true, question: false, answerKey: "answer:d1", prompt: "是否采用 SQLite WAL 方案？" }],
      deliverable: { present: true, path: "work/g1/report.md", text: "# 结论\n推荐 SQLite WAL。", review: "" },
      continuity: { capsuleSeq: 2, capsuleIntegrity: "valid", lastHandoffLabel: "尚未发生跨会话接力" },
    },
  });
  const surface = wb.projectWorkbenchSurface(facts);
  const v = lib.validateSurface(surface, { facts, actionIds: new Set(facts.actions.map((a) => a.id)) });
  assert.equal(v.ok, true, JSON.stringify(v));
  const resolved = lib.resolveSurface(v.surface, facts, {});
  const html = render(resolved.tree);
  const t = text(html);
  assert.match(t, /需要你决定/);
  assert.match(t, /是否采用 SQLite WAL 方案/);
  assert.match(t, /成果与交付/);
  assert.match(t, /推荐 SQLite WAL/);
  assert.match(t, /完成进度/);
  assert.match(t, /过程与技术细节/);
  assert.ok(t.indexOf("需要你决定") < t.indexOf("成果与交付"), "待决定事项应排在成果之前");
  assert.ok(t.indexOf("成果与交付") < t.indexOf("完成进度"), "成果应排在过程细节之前");
});
