/** Build one self-contained workbook. Only the frozen public R17 demonstration is eligible. */
import { build } from "vite";
import { readFileSync, writeFileSync, realpathSync } from "node:fs";
import { dirname, resolve } from "node:path";
import { fileURLToPath } from "node:url";
import { createHash } from "node:crypto";
import { verifyQuotes } from "../../../src/stage-e-genui/quoteProof.ts";

const here = dirname(fileURLToPath(import.meta.url));
const root = resolve(here, "../../..");
const evidence = resolve(here, "../round17/evidence");
const hash = data => createHash("sha256").update(data);
const load = (folder, name, encoding = "utf8") => {
  const path = resolve(folder, name);
  if (!path.startsWith(folder + "/") || realpathSync(path) !== path) throw Error("只读受控文件");
  return readFileSync(path, {encoding});
};
const files = {};
function add(name) {
  files[name] = load(evidence, name, name.endsWith(".sig") ? "base64" : "utf8");
  return files[name];
}
for (const name of ["租用", "购入", "定制", "预算"]) add("input/" + name + ".json");
for (const name of ["budget.json", "review/reviewer.json", "browser/COSTS.json", "upgrade-manifest.json",
      "upgrade-report.json"]) add(name);
const goal = JSON.parse(add("goal.json"));
for (const {invocation_id} of goal.history) {
  if (!/^i-[a-f0-9]{32}$/.test(invocation_id)) throw Error("回执编号有误");
  add("receipts/" + invocation_id + ".json");
}
for (const unit of JSON.parse(add("packet.json")).goals[0].units) {
  for (const {request} of unit.versions) {
    if (!/^[0-9a-f]{64}$/.test(request)) throw Error("核验材料编号有误");
    add("review/" + request + ".json");
    add("review/" + request + ".sig");
  }
}
const proof = await verifyQuotes(files);
if (Object.keys(files).length !== 34 || proof.approvals !== 9 || proof.receipts !== 5) throw Error("演练原件不完整");

const lock = JSON.parse(load(root, "package-lock.json")).packages;
const notices = ["react","react-dom","scheduler","vite","rolldown"].map(name => {
  const path = "node_modules/" + name;
  const pkg = JSON.parse(load(root, path + "/package.json"));
  const terms = load(root, path + (name === "vite" ? "/LICENSE.md" : "/LICENSE")).split("# Licenses of bundled dependencies")[0];
  if (pkg.version !== lock[path].version || pkg.name !== (lock[path].name || name) ||
      pkg.license !== "MIT" || lock[path].license !== "MIT" || !terms.includes("Permission is hereby granted"))
    throw Error("请先核对第三方声明");
  return pkg.name + " " + pkg.version + "\n" + terms.trim();
}).join("\n\n");
const bundle = await build({
  root, configFile:false, publicDir:false, logLevel:"error",
  define:{"process.env.NODE_ENV":'"production"'},
  build:{write:false, copyPublicDir:false, cssCodeSplit:false, sourcemap:false, target:"es2022",
    rollupOptions:{input:resolve(here,"workbook.tsx"), output:{format:"iife", inlineDynamicImports:true}}}
});
const js = bundle.output.find(item => item.type === "chunk")?.code;
const css = bundle.output.find(item => item.fileName.endsWith(".css"))?.source;
if (!js || !css || bundle.output.length !== 2 || /<\/script/i.test(js) || /<\/style/i.test(css)) throw Error("请核对打包内容");
const integrity = hash(js).digest("base64");
const payload = JSON.stringify({files, notices}).replaceAll("<", "\\u003c");
const html = `<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; base-uri 'none'; form-action 'none'; script-src 'sha256-${integrity}'; style-src 'unsafe-inline'; img-src data:; frame-src 'none'; connect-src 'none'">
<meta name="referrer" content="no-referrer">
<title>绽 · 租用还是购入？</title>
<style>${css}</style>
</head>
<body>
<main id="book"><p>请在支持 JavaScript 的现代浏览器中打开本文件。无需联网。</p></main>
<script id="data" type="application/json">${payload}</script>
<script>${js}</script>
</body>
</html>
`;
writeFileSync(process.argv[2], html, {flag:"wx", mode:0o600});
console.log(hash(html).digest("hex"), Buffer.byteLength(html), "bytes", proof.approvals, "approvals");
