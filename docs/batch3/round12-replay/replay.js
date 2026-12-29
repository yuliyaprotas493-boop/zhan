"use strict";
const byId = id => document.getElementById(id);
const data = JSON.parse(byId("evidence-data").textContent);
const bytes = base64 => Uint8Array.from(atob(base64), c => c.charCodeAt(0));
const decode = raw => new TextDecoder("utf-8", {fatal:true}).decode(raw);
const encode = text => new TextEncoder().encode(text);
const hex = raw => Array.from(new Uint8Array(raw), x => x.toString(16).padStart(2, "0")).join("");
const sha = async raw => hex(await crypto.subtle.digest("SHA-256", raw));

const chapters = [
  {
    badge:"第十二轮　/　已交付 · 未签收",
    title:"五份文件，", accent:"两组重复",
    lead:"“" + data.quote + "”",
    intro:"本次按这句原话建单。本机完成查重，没有删除文件。同一家族的另一位 AI 代理负责独审，未代用户签收。",
    start:3,
    frames:[
      ["home", "先看能做什么", "打开工作台时还没有任务。五份授权样本可用来查重，也可以生成一份校验清单。"],
      ["explore", "保留没说完的想法", "先输入“我不确定该怎么办”，再选“现在找重复”。原话仍在输入框里，工作台没有替用户建单。"],
      ["review", "送交独审，关闭页面", "改成上方原话，点“记下”，只创建了一项任务。画面停在关页前。之后本机服务保持运行，独审退回汇总一次，服务自动补证。"],
      ["delivery", "重新打开，查收结果", "独审通过后，停服复核再重启。回到工作台，四个文件分成两组，说明.txt 单独一份。测试下载了完整报告，没有点“演练签收”。"]
    ]
  },
  {
    badge:"第十一轮　/　独立演练 · 与查重单分开",
    title:"七个席位，", accent:"一段履历",
    lead:"从知秋的任期，看到核验员的回执。",
    intro:"这次另开工作区，演练成员管理与校验清单。下列五张截图来自这次演练，不计入第十二轮的执行与独审。",
    start:0,
    frames:[
      ["paused","给总架构师改名，暂停任职","总架构师改名为知秋。任命后再暂停，任期仍保留。重启本机服务，名册仍显示“暂停任职”。"],
      ["tenure","恢复任职，再调岗","恢复任职后，知秋从总架构师调到执行总管。旧任期结束，过往记录仍然可查。"],
      ["directory","在七席名册里找现任","在名册查看现任执行总管，再进入知秋的档案解除任命。直到这一步，工作区仍然没有任务。"],
      ["work","查核验员的实际贡献","随后提交“生成项目文件校验清单”。文件核验员 1 的档案里，能看到最近回执和已结算的 1 步工作。"],
      ["link","从履历回到任务","打开这项任务，再点核验员的回执，就能回到同一份档案。这里的校验清单仍在等待独审。"]
    ]
  }
];
let current, frame;
function show(index) {
  const count = current.frames.length;
  frame = (index + count) % count;
  const [name, title] = current.frames[frame];
  for (const [i, button] of Array.from(byId("steps").children).entries()) {
    button.setAttribute("aria-pressed", String(i === frame));
  }
  byId("photo").src = "data:image/png;base64," + data.photos[name].bytes;
  byId("photo").alt = "V9 浏览器截图 · " + title;
  byId("caption").textContent = "V9 实测原图　" + (frame+1) + " / " + count + "　" + title;
}
function chapter(index) {
  current = chapters[index];
  document.body.classList.toggle("team", !!index);
  byId("order").setAttribute("aria-pressed", String(!index));
  byId("people").setAttribute("aria-pressed", String(!!index));
  byId("orderActions").hidden = byId("evidence").hidden = !!index;
  byId("teamNote").hidden = !index;
  byId("chapter").textContent = current.badge;
  for (const key of ["title", "accent", "lead", "intro"]) byId(key).textContent = current[key];
  byId("steps").replaceChildren();
  current.frames.forEach(([,title,description], i) => {
    const button = document.createElement("button");
    button.innerHTML = '<span class="num"></span><strong></strong><span class="copy"></span>';
    button.children[0].textContent = "0" + (i+1);
    button.children[1].textContent = title;
    button.children[2].textContent = description;
    button.onclick = () => show(i);
    byId("steps").append(button);
  });
  show(current.start);
}
byId("order").onclick = () => chapter(0);
byId("people").onclick = () => chapter(1);
byId("prev").onclick = () => show(frame-1);
byId("next").onclick = () => show(frame+1);
const dialog = document.querySelector("dialog");
byId("open").onclick = byId("zoom").onclick = () => {
  byId("full").src = byId("photo").src;
  byId("full").alt = byId("photo").alt;
  dialog.showModal();
};
byId("close").onclick = () => dialog.close();
document.addEventListener("keydown", event => {
  if (dialog.open || event.altKey || event.ctrlKey || event.metaKey) return;
  if (event.key === "ArrowLeft") show(frame-1);
  if (event.key === "ArrowRight") show(frame+1);
});
for (let i = 0; i < 48; i++) {
  const oval = document.createElementNS("http://www.w3.org/2000/svg", "ellipse");
  oval.setAttribute("rx","334");
  oval.setAttribute("ry","128");
  oval.setAttribute("transform","rotate(" + i*3.75 + ")");
  byId("pattern").append(oval);
}
chapter(0);

// Group by actual bytes. Do not trust filenames or the supplied grouping for comparison.
function groups() {
  const byContent = new Map();
  for (const [name, raw] of Object.entries(data.sources)) {
    if (!byContent.has(raw)) byContent.set(raw, []);
    byContent.get(raw).push(name);
  }
  return Array.from(byContent, ([raw,paths]) => ({raw,paths}));
}
function samples() {
  byId("download").href = URL.createObjectURL(new Blob([bytes(data.output)], {type:"application/json"}));
  let group = 0;
  for (const {raw, paths} of groups()) {
    const details = document.createElement("details");
    const summary = document.createElement("summary");
    const content = bytes(raw);
    const count = document.createElement("small");
    count.textContent = "每份 " + content.length + " 字节";
    summary.textContent = paths.length > 1 ? "第 " + (++group) + " 组 · 内容相同" : "单独一份";
    summary.append(count);
    details.append(summary);
    for (const name of paths) {
      const span = document.createElement("span");
      span.className = "path";
      span.textContent = name;
      summary.append(span);
    }
    const text = document.createElement("pre");
    text.textContent = decode(content);
    details.append(text);
    byId("groups").append(details);
  }
}

// Recompute the same source references as Python's sorted descriptor and compact outer JSON.
async function describe(path, raw) {
  const content = bytes(raw);
  const sha256 = await sha(content);
  const escaped = JSON.stringify(path).replace(/[^ -~]/g, c => "\\u" + c.charCodeAt(0).toString(16).padStart(4,"0"));
  const text = '{"path": ' + escaped + ', "sha256": "' + sha256 + '"}';
  const ref = await sha(encode(JSON.stringify(["source",{text}])));
  return {ref,sha256,size:content.length};
}
function check(value) {
  if (!value) throw new Error("evidence mismatch");
}
const equal = (a,b) => JSON.stringify(a) === JSON.stringify(b);
async function verify() {
  const inputs = await Promise.all(Object.entries(data.sources).map(([path, raw]) => describe(path,raw)));
  const proof = groups().filter(g => g.paths.length > 1).map(({paths,raw}) =>
    ({bytesPerFile:bytes(raw).length, identical:true, paths}));
  const output = bytes(data.output);
  check(data.quote === "请帮我找出项目中哪些文件内容相同");
  check(inputs.length === 5 && proof.length === 2);
  check(equal(JSON.parse(decode(output)), {filesChecked:5, groups:proof.map(g => g.paths)}));
  const keyHex = "d792408831f5462a771b07f84dc53f3ae12ab9aed279a2f00f2b6db8630cd358";
  const raw = Uint8Array.from(keyHex.match(/../g), pair => parseInt(pair,16));
  check(await sha(raw) === byId("fingerprint").textContent);
  const key = await crypto.subtle.importKey("raw", raw, "Ed25519", false, ["verify"]);
  const records = data.records;
  check(records.length === 12 && new Set(records.map(r => r.ref)).size === 12);
  const invocations = new Set();
  let parent;
  for (const [i,r] of records.entries()) {
    const summary = i >= 10;
    const unit = summary ? "index" : "file-" + (1 + Math.floor(i/2));
    const body = bytes(r.body);
    const sig = bytes(r.sig);
    check(r.returned === (i === 10) && await sha(body) === r.ref);
    const signed = r.returned ? new Uint8Array([...encode("zhan.return.byte-proof.v1\n"), ...body]) : body;
    check(await crypto.subtle.verify("Ed25519", key, sig, signed));
    const req = JSON.parse(decode(body));
    const c = req.check;
    check(req.public_key === keyHex && req.protocol === "zhan.inventory.approval.v1");
    check(req.reviewer.family === "gpt-6" && req.reviewer.instance === "r12-independent-01");
    check(c.key.goal_id === "g-b4d63b1273" && c.key.unit_id === unit);
    invocations.add(c.key.invocation_id);
    const expected = summary ? inputs.slice().sort((a,b) => a.sha256 < b.sha256 ? -1 : a.sha256 > b.sha256 ? 1 : 0) : [inputs[Math.floor(i/2)]];
    check(equal(c.inputs, expected));
    check(c.output_sha256 === await sha(summary ? output : encode(JSON.stringify(expected[0].sha256))));
    if (r.returned) parent = req;
    if (i === 11) {
      const {supplement, ...initial} = req;
      check(equal(initial, parent) && equal(supplement.groups, proof));
      check(supplement.reason === "byte-proof" && supplement.round === 1);
      check(supplement.parent === records[10].ref && supplement.returnSignature === hex(bytes(records[10].sig)));
    }
  }
  check(invocations.size === 6);
  const photos = Object.values(data.photos);
  check(photos.length === 9);
  for (const p of photos) check(await sha(bytes(p.bytes)) === p.sha);
}
function result(state,message) {
  byId("status").dataset.result = state;
  byId("status").textContent = message;
}
byId("verify").onclick = async () => {
  byId("verify").disabled = true;
  result("busy","正在本机核对签名、样本、交付与截图…");
  try {
    if (!window.crypto?.subtle) {
      result("unknown","此环境无法使用 Web Crypto，尚未复验。请用支持 Ed25519 的浏览器在可信环境中打开。");
      return;
    }
    await verify();
    result("pass","本机复验通过。11 份批准和 1 份退回签名有效，五份样本、下载原件与九张截图核对一致。未代签收。");
  } catch (error) {
    if (error.name === "NotSupportedError") result("unknown","浏览器不支持所需的验签算法，复验未完成。");
    else result("fail","复验失败。签名、原件或截图未通过核对。请另行核实来源，暂勿采信本页。");
  } finally {
    byId("verify").disabled = false;
  }
};
try { samples(); }
catch { result("fail","无法读取样本或交付文件。请核实验收簿是否完整。"); }
