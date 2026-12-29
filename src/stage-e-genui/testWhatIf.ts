/** Run with Node 24. The reader and the tests have no I/O dependencies. */
import { evaluate, fromReport, materials, type Entry, type Inputs } from "./whatIf.ts";

function equal(actual: unknown, expected: unknown) {
  if (JSON.stringify(actual) !== JSON.stringify(expected)) {
    throw new Error("Unexpected " + JSON.stringify(actual) + ", wanted " + JSON.stringify(expected));
  }
}

function refused(call: () => unknown, field: string) {
  try {
    call();
  } catch (error) {
    if (error instanceof Error && error.message.includes(field)) return;
    throw error;
  }
  throw new Error("Expected refusal for " + field);
}

const entry = (name: string, upfront = "0", monthly = "0", exit = "0"): Entry =>
  ({ name, source: "演练报价", upfront, monthly, exit });
const input: Inputs = { min: "3", max: "12", budget: "5000.00", entries: [
  entry("租用", "0", "500", "100"), entry("购入", "2400", "100", "100"), entry("定制", "5300", "60"),
] };
const snapshot = JSON.stringify(input);
const report = evaluate(input);
equal(report.bands, [
  { from: 3, through: 5, best: ["租用"] },
  { from: 6, through: 6, best: ["租用", "购入"] },
  { from: 7, through: 12, best: ["购入"] },
]);
equal(report.options.map(q => [q.name, q.firstFen, q.lastFen, q.withinThrough]), [
  ["定制", 548000, 602000, null], ["租用", 160000, 610000, 9], ["购入", 280000, 370000, 12],
]);
equal(evaluate(fromReport(report)), report);
const changed = fromReport(report);
changed.entries[0].name = "独立副本";
equal(report.options[0].name, "定制");
equal(changed.entries[0].upfront, "5300.00");
const files = materials(input);
equal(Object.keys(files), ["预算.json", "方案01.json", "方案02.json", "方案03.json"]);
equal(JSON.parse(files["预算.json"]), { 最短月数: 3, 最长月数: 12, 总预算元: "5000.00" });
equal(JSON.parse(files["方案01.json"]), { 方案: "租用", 一次性元: "0", 每月元: "500", 退出元: "100", 依据: "演练报价" });
equal(JSON.stringify(input), snapshot);

const tiny = { min: "1", max: "4", budget: "0.29", entries: [
  entry("乙", "0.28", "0.01"), entry("甲", "0.27", "0.01", "0.01"),
] };
equal(evaluate(tiny).bands, [
  { from: 1, through: 1, best: ["乙", "甲"] }, { from: 2, through: 4, best: [] },
]);
equal(evaluate({ ...tiny, min: "2", max: "2" }).bands, [{ from: 2, through: 2, best: [] }]);
const cap = "999999999.99";
const maximum: Inputs = { min: "1", max: "120", budget: cap,
  entries: Array.from({ length: 32 }, (_, n) => entry(String(n), cap, cap, cap)) };
equal(evaluate(maximum).options[0].lastFen, 99999999999 * 122);
equal(evaluate(fromReport(evaluate(maximum))), evaluate(maximum));
equal(Object.keys(materials(maximum)).at(-1), "方案32.json");
const unicode = { ...tiny, budget: "0", entries: [
  { ...entry("😀".repeat(48)), source: "字".repeat(120) }, entry("\ufffd"), entry("i"), entry("ı"),
] };
equal(evaluate(unicode).bands[0].best, ["i", "ı", "\ufffd", "😀".repeat(48)]);
equal(Object.keys(materials({ ...tiny, entries: [entry("../甲"), entry("a/b")] })),
  ["预算.json", "方案01.json", "方案02.json"]);

function invalid(patch: Partial<Inputs>, field: string) {
  const value = { ...input, ...patch };
  refused(() => evaluate(value), field);
  refused(() => materials(value), field);
}
for (const value of ["", "+1", "-1", " 1", "1\n", "1.001", ".1", "1.", "00", "1e2", "1,200", "1000000000", "１", 3]) {
  invalid({ budget: value as string }, "预算行");
  invalid({ entries: [entry("甲"), entry("乙", "0", value as string)] }, "第 2 行");
}
for (const min of ["0", "01", "1.0", "121", "2\n", "-2", "１", "", "13"]) invalid({ min }, "预算行");
invalid({ entries: [entry("甲")] }, "2 到 32");
invalid({ entries: [...maximum.entries, entry("多")] }, "2 到 32");
for (const name of ["", "名 ", " A", "x\u200by", "x\ud800", "a\n", "b\u2028c", "😀".repeat(49)]) {
  invalid({ entries: [entry(name), entry("甲")] }, "第 1 行");
}
invalid({ entries: [entry("甲"), { ...entry("乙"), source: "长".repeat(121) }] }, "第 2 行");
for (const [a,b] of [["Ａ A", "a   a"], ["Straße", "STRASSE"], ["AΣ", "aς"], ["é", "e\u0301"], ["A", "A"]]) {
  invalid({ entries: [entry(a), entry(b)] }, "第 2 行");
}
refused(() => fromReport({ ...report, budgetFen: 1.2 }), "预算行");
console.log("PASS local estimates, ties, budget limits, exact fen, source files, Unicode, invalid rows");
