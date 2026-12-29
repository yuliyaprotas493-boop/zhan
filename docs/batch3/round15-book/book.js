"use strict";
const id = key => document.getElementById(key);
const bytes = base64 => Uint8Array.from(atob(base64), c => c.charCodeAt(0));
const encode = text => new TextEncoder().encode(text);
const decode = raw => new TextDecoder("utf-8", {fatal:true, ignoreBOM:true}).decode(raw);
const hex = raw => Array.from(raw, n => n.toString(16).padStart(2,"0")).join("");
const sha = async raw => hex(new Uint8Array(await crypto.subtle.digest("SHA-256", raw)));
const same = (a,b) => a.length === b.length && a.every((v,i) => v === b[i]);
const pretty = value => encode(JSON.stringify(value, null, 2) + "\n");
const equal = (a,b) => JSON.stringify(a) === JSON.stringify(b);
function check(value) {
  if (!value) throw new Error("材料不符");
}
async function readBook() {
  const text = id("data").textContent;
  check(await sha(encode(text)) === "@pin@");
  return JSON.parse(text);
}
function groupFiles(sources) {
  // Compare file bytes, independent of their hashes.
  const groups = [];
  for (const [path, raw] of Object.entries(sources)) {
    const content = bytes(raw);
    const found = groups.find(g => same(g.content, content));
    if (found) found.paths.push(path);
    else groups.push({paths:[path], content});
  }
  return groups;
}

// Match the Python source descriptor from the earlier reader, including ASCII escapes.
async function describe(path, raw) {
  const content = bytes(raw);
  const sha256 = await sha(content);
  const escaped = JSON.stringify(path).replace(/[^ -~]/g, c => "\\u" + c.charCodeAt(0).toString(16).padStart(4,"0"));
  const text = '{"path": ' + escaped + ', "sha256": "' + sha256 + '"}';
  const ref = await sha(encode(JSON.stringify(["source",{text}])));
  return {ref,sha256,size:content.length};
}
async function verifyReports(data) {
  const sources = Object.entries(data.sources);
  const inputs = await Promise.all(sources.map(([path,raw]) => describe(path,raw)));
  const proof = groupFiles(data.sources).filter(g => g.paths.length > 1)
    .map(({paths,content}) => ({bytesPerFile:content.length, identical:true, paths}));
  check(inputs.length === 5 && proof.length === 2);
  const duplicates = pretty({filesChecked:5, groups:proof.map(g => g.paths)});
  const sums = inputs.map((item,i) => item.sha256 + "  " + sources[i][0] + "\n").join("");
  const handover = pretty({"DUPLICATES.json":decode(duplicates), SHA256SUMS:sums});
  check(same(bytes(data.reports["DUPLICATES.json"]), duplicates));
  check(same(bytes(data.reports.SHA256SUMS), encode(sums)));
  check(same(bytes(data.reports["HANDOVER.json"]), handover));
  return {inputs, proof, handover};
}
async function verify() {
  const data = await readBook();
  const {inputs, proof, handover} = await verifyReports(data);
  const {public_key, ...reviewer} = data.reviewer;
  const rawKey = Uint8Array.from(public_key.match(/../g), pair => parseInt(pair,16));
  check(await sha(rawKey) === id("fingerprint").textContent);
  const key = await crypto.subtle.importKey("raw", rawKey, "Ed25519", false, ["verify"]);
  const requests = new Set(), invocations = new Set();
  check(data.units.length === 6);
  for (const [i,unit] of data.units.entries()) {
    const summary = i === 5;
    check(unit.name === (summary ? "index" : "file-" + (i+1)));
    const expected = summary ? inputs.slice().sort((a,b) => a.sha256 < b.sha256 ? -1 : a.sha256 > b.sha256 ? 1 : 0) : [inputs[i]];
    const output = summary ? handover : encode(JSON.stringify(inputs[i].sha256));
    const receipt = bytes(unit.receipt);
    const result = JSON.parse(decode(receipt));
    check(result.status === "succeeded");
    if (!summary) check(result.output === inputs[i].sha256);
    invocations.add(result.invocationId);
    check(equal(unit.versions.map(v => v.current), summary ? [true] : [false,true]));
    for (const version of unit.versions) {
      const raw = bytes(version.body);
      check(await sha(raw) === version.ref);
      check(await crypto.subtle.verify("Ed25519", key, bytes(version.signature), raw));
      requests.add(version.ref);
      const req = JSON.parse(decode(raw));
      const c = req.check;
      check(req.public_key === public_key && equal(req.reviewer,reviewer));
      check(req.protocol === "zhan.inventory.approval.v1" && req.plan_ref === data.plan && !("supplement" in req));
      check(c.key.goal_id === data.goal && c.key.unit_id === unit.name && c.key.invocation_id === result.invocationId);
      check(c.receipt_sha256 === await sha(receipt) && c.output_sha256 === await sha(output));
      check(equal(c.inputs,expected) && (c.bundle.history_ref === unit.history) === version.current);
      if (summary) check(c.method === "handover.python-byte-comparison-and-sums.v1" && equal(c.byteProof,proof));
      else check(c.method === "inventory.python-hashlib.v1" && !("byteProof" in c));
    }
  }
  check(invocations.size === 6 && requests.size === 11);
}
function message(target,state,text) {
  id(target).dataset.state = state;
  id(target).textContent = text;
}
function verification() {
  id("verify").onclick = async () => {
    id("verify").disabled = true;
    message("status","busy","正在本机复算交接报告、核对回执和签名…");
    try {
      await verify();
      message("status","ok","11 份签名有效，6 份回执和 3 份下载均一致。未签收。");
    } catch (e) {
      if (e.name === "NotSupportedError" || !window.crypto?.subtle) {
        message("status","unknown","此浏览器不支持所需的验签方法，未完成复验。请用新版浏览器打开。");
      } else {
        message("status","fail","复验失败，暂勿采信本册。请从可信渠道核对原件。");
        document.querySelectorAll("a[download]").forEach(link => link.removeAttribute("href"));
        id("choose").disabled = true;
      }
    } finally {
      id("verify").disabled = false;
    }
  };
}
function renderGroups(sources) {
  let n = 0;
  for (const {paths,content} of groupFiles(sources)) {
    const details = document.createElement("details");
    const header = document.createElement("summary");
    const name = document.createElement("strong");
    name.textContent = paths.length === 1 ? "单独" : "第 " + (++n) + " 组";
    const files = document.createElement("span");
    for (const path of paths) {
      const item = document.createElement("bdi");
      item.textContent = path;
      if (files.childElementCount) files.append(" · ");
      files.append(item);
    }
    const pre = document.createElement("pre");
    pre.textContent = decode(content);
    header.append(name,files);
    details.append(header,pre);
    id("groups").append(details);
  }
}
const reports = {"HANDOVER.json":"完整交接报告","DUPLICATES.json":"查重报告",SHA256SUMS:"校验清单"};
function downloads(data) {
  const entries = Object.keys(reports).map(name => [name, bytes(data.reports[name])]);
  for (const [name,raw] of entries) {
    const a = document.querySelector('a[download="' + name + '"]');
    a.href = URL.createObjectURL(new Blob([raw], {type:name.endsWith(".json") ? "application/json" : "application/octet-stream"}));
    a.title = name;
  }
  id("choose").onclick = () => id("file").click();
  id("file").onchange = async () => {
    const file = id("file").files[0];
    if (!file) return;
    id("file").value = "";
    message("match","busy","正在比对…");
    try {
      const candidates = entries.filter(([name,raw]) => file.size === raw.length);
      if (candidates.length) {
        const input = new Uint8Array(await file.arrayBuffer());
        const match = candidates.find(([name,raw]) => same(raw,input));
        if (match) {
          message("match","ok","内容与本册的" + reports[match[0]] + "完全一致。");
          return;
        }
      }
      message("match","fail","内容不符。请确认选的是本册下载的文件，或重新下载。");
    } catch {
      message("match","fail","文件未能读完，无法判断是否一致。");
    }
  };
}
const chapters = {
  14: {
    titles:["交付结果","交办原话","可选范围"],
    scope:"第十四轮在本机核对了 5 份演练文件。交接选项只展示可办范围，实际任务保留了交办原话。"
  },
  13: {
    titles:["写下想法","比较方向","出现反例","重启后复议"],
    scope:"第十三轮另一次演练，讨论家庭机器人公司先做巡检还是整理。加入反例后，先前的选择需要重新考虑。材料和反馈均为演练示例，未做市场调查，也未派工。"
  },
  11: {
    titles:["成员名册","暂停任职","调岗记录","个人回执","对应任务"],
    scope:"第十一轮另一次演练。知秋从总架构师调任执行总管，仍可查暂停和恢复记录。任命只涉及只读职责。文件核验员可从个人档案找到当时待审的任务。"
  }
};
function gallery(photos) {
  let round = "14", index = 0;
  const buttons = document.querySelectorAll("[data-round]");
  function show(n) {
    const {titles,scope} = chapters[round];
    index = (n + titles.length) % titles.length;
    buttons.forEach(b => b.setAttribute("aria-pressed", b.dataset.round === round));
    id("photo").src = "data:image/png;base64," + photos[round][index];
    id("photo").alt = titles[index] + "截图";
    id("caption").textContent = titles[index] + " · " + (index+1) + " / " + titles.length;
    id("scope").textContent = scope;
  }
  buttons.forEach(b => b.onclick = () => { round = b.dataset.round; show(0); });
  id("prev").onclick = () => show(index-1);
  id("next").onclick = () => show(index+1);
  const dialog = document.querySelector("dialog");
  id("zoom").onclick = () => {
    id("full").src = id("photo").src;
    id("full").alt = id("photo").alt;
    dialog.showModal();
    dialog.scrollTop = 0;
  };
  id("close").onclick = () => dialog.close();
  show(0);
}
async function openBook() {
  if (!window.crypto?.subtle) {
    id("alert").textContent = "此浏览器无法在本机校验材料，尚未复验。请在支持 Web Crypto 的新版浏览器中打开。";
    return;
  }
  try {
    const data = await readBook();
    id("quote").textContent = data.quote;
    renderGroups(data.sources);
    downloads(data);
    verification();
    gallery(data.photos);
    id("reader").hidden = false;
    id("alert").hidden = true;
  } catch {
    id("alert").textContent = "演练材料损坏或无法读取，已停止展示。请从可信渠道重新取得验收册。";
  }
}
openBook();
