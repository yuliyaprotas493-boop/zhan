/** Run locally with Node 24. No file-system reads, requests, or persistent state. */
import { compareLines, formatComparison, readMaterials, searchDifferences, selectedComparison } from "./materialDiff.ts";

function check(ok: boolean, description: string) {
  if (!ok) throw new Error(description);
}

async function rejects(files: File[], reason: string) {
  try { await readMaterials(files); }
  catch (error) {
    check(error instanceof Error && error.message.includes(reason), "拒绝原因应为 " + reason);
    return;
  }
  throw new Error("意外读入：" + reason);
}

// Exhaustively verify that the unmarked lines form a longest common subsequence.
// Short strings over two symbols exercise ambiguous alignments and duplicate runs.
const sequences = [""];
for (const s of sequences) if (s.length < 5) sequences.push(s + "甲", s + "乙");
const subsequences = sequences.map(s => {
  let subs = [""];
  for (const char of s) subs = subs.concat(subs.map(t => t + char));
  return new Set(subs);
});
sequences.forEach((s, i) => sequences.forEach((t, j) => {
  const a = [...s], b = [...t];
  const rows = compareLines(a, b);
  const old = rows.flatMap(r => r.before ?? []);
  const next = rows.flatMap(r => r.after ?? []);
  const kept = a.filter((_, k) => !old.includes(k)).join("");
  const expected = Math.max(...[...subsequences[i]].filter(u => subsequences[j].has(u)).map(u => u.length));
  check(kept === b.filter((_, k) => !next.includes(k)).join("") && kept.length === expected, s + " → " + t);
  check(old.every((k, x) => k < a.length && (!x || k > old[x-1])) &&
    next.every((k, x) => k < b.length && (!x || k > next[x-1])), "行号必须单调且不越界");
}));

const file = (s: string, name = "售后.txt") => new File([s], name);
const a = file("\ufeff范围\r\n7 天\r\n凭发票\r\n");
const b = file("范围\n14 天\n凭发票\n到店\n");
const [base, other] = await readMaterials([a, b]);
const rows = compareLines(base.lines, other.lines);
const text = formatComparison(base, other, rows);
check(base.name !== other.name && rows.length === 2 && text.includes("【变更】") && text.includes("【新增】") &&
  text.includes("基准 第 2 行：7 天") && text.includes("对照 第 4 行：到店"), "重名、换行、行号和内容");
check(compareLines(other.lines, base.lines)[1].kind === "删除", "反向对照");
check(!compareLines(base.lines, base.lines).length && !compareLines([], []).length, "相同或空文件");
check(compareLines(["内容 "], ["内容"])[0].kind === "变更", "保留空格");
const max = Array.from({length: 2000}, (_, i) => "第" + i + "行");
check(compareLines(max, max.slice().reverse()).length === 3998, "长文逆序");
check((await readMaterials([a, b, file("", "a.CSV"), file("", "b.MD"), file("", "c.markdown"), file(max.join("\n"))])).length === 6,
  "支持 6 份材料及长度上限");

const hits = searchDifferences(rows, base, other, "到店");
check(hits.numbers.join() === "2" && hits.pattern?.test("到店") === true, "筛选后保留原差异序号");
check(!searchDifferences(rows, base, other, "凭发票").numbers.length, "不匹配相邻未改的原文");
check(searchDifferences(rows, base, other, "7 天").numbers.join() === "1" &&
  searchDifferences(rows, base, other, "14 天").numbers.join() === "1", "变更前后都能查");
check(searchDifferences(rows, base, other, "   ").numbers.join() === "1,2", "清空搜索恢复所有差异");
const third = {name:"条款.md", lines:["范围", "七天 [VIP]+", "凭发票", ""]};
const more = compareLines(base.lines, third.lines);
check(searchDifferences(more, base, third, "[vip]+").numbers.join() === "1" &&
  !searchDifferences(more, base, third, ".*").numbers.length, "忽略大小写，按字面匹配标点");
check(searchDifferences(compareLines(other.lines, base.lines), other, base, "到店").numbers.join() === "2", "反向删除可查");
const picked = selectedComparison([base, other, third], [
  {base:0, other:1, row:rows[hits.numbers[0] - 1]}, {base:0, other:2, row:more[0]},
]);
check(picked.includes("对照 第 4 行：到店") && picked.includes("对照 第 2 行：七天 [VIP]+") &&
  picked.includes(other.name) && picked.includes(third.name) &&
  !picked.includes("14 天") && !picked.includes("凭发票"), "仅追加跨版本所选行，保留出处，不带未选行和上下文");
check(selectedComparison([base,other], rows.map(row => ({base:0,other:1,row}))) ===
  "材料对照（所选字面差异）\n" + text && selectedComparison([base,other], []) === "", "兼容原草稿格式");
const later = searchDifferences(compareLines([], max), {name:"空",lines:[]}, {name:"长文",lines:max}, "第1999行");
check(later.numbers.join() === "2000", "分页后命中仍可定位末行");

let reads = 0;
const probe = file("");
probe.arrayBuffer = async () => { reads++; return new ArrayBuffer(0); };
await rejects([probe], "2 至 6");
await rejects(Array(7).fill(probe), "2 至 6");
await rejects([probe, file("x", "a.doc")], "格式不支持");
await rejects([probe, file("x".repeat(256 * 1024 + 1))], "太大");
check(!reads, "数量、后缀或大小不符时不能读取任何文件内容");
await rejects([a, file("\n".repeat(2000))], "太长");
await rejects([a, file("字".repeat(4097))], "太长");
await rejects([a, new File([Uint8Array.of(255)], "a.txt")], "UTF-8");
await rejects([a, file("x\0a")], "非文本");
console.log("材料对照通过：3969 组逐行对照、关键词筛选、原文与行号、跨版本引用、文件限制和编码校验。");
