/** Local estimates only. Never copy review or acceptance metadata into a scenario. */
import { price, type Comparison, type Quote } from "./costs.ts";

export type Entry = { name: string; source: string; upfront: string; monthly: string; exit: string };
export type Inputs = { min: string; max: string; budget: string; entries: Entry[] };

function fen(value: string, field: string): number {
  if (typeof value !== "string" || !/^(?:0|[1-9][0-9]{0,8})(?:\.[0-9]{1,2})?$/.test(value)) {
    throw new Error(field + "请填 0 到 999999999.99 元，最多两位小数，不加符号或多余的前导零。");
  }
  const [whole, fraction = ""] = value.split(".");
  return Number(whole) * 100 + Number(fraction.padEnd(2, "0"));
}

function amount(value: number, field: string): string {
  if (!Number.isSafeInteger(value) || value < 0 || value > 99999999999) {
    throw new Error(field + "金额不在允许范围内，请核对原报告。");
  }
  return Math.floor(value / 100) + "." + String(value % 100).padStart(2, "0");
}

function month(value: string, field: string): number {
  if (typeof value !== "string" || !/^[1-9][0-9]{0,2}$/.test(value) || Number(value) > 120) {
    throw new Error("预算行的" + field + "请填 1 到 120 的整数。");
  }
  return Number(value);
}

function label(value: string, limit: number, field: string): string {
  if (typeof value !== "string" || !value || Array.from(value).length > limit) {
    throw new Error(field + "请填 1 到 " + limit + " 个字符。");
  }
  if (value !== value.trim() || /[\p{Cc}\p{Cf}\p{Cs}\p{Zl}\p{Zp}]/u.test(value)) {
    throw new Error(field + "不能含首尾空白、换行或控制字符。");
  }
  return value;
}

// Match stage_e.costs' NFKC + casefold equivalence. Fold one code point at a
// time to avoid contextual final sigma. Dotless i stays distinct from i.
function identifier(name: string): string {
  return Array.from(name.normalize("NFKC"), ch =>
    ch === "ı" ? ch : ch.toLowerCase().toUpperCase().toLowerCase()
  ).join("").trim().replace(/\s+/gu, " ");
}

// Python sorts by code point. JS's default UTF-16 order differs above U+FFFF.
function byName(a: Quote, b: Quote): number {
  const left = Array.from(a.name), right = Array.from(b.name);
  for (let i = 0; i < Math.min(left.length, right.length); i++) {
    if (left[i] !== right[i]) return left[i].codePointAt(0)! - right[i].codePointAt(0)!;
  }
  return left.length - right.length;
}

function parse(input: Inputs) {
  const minMonths = month(input?.min, "最短月数");
  const maxMonths = month(input.max, "最长月数");
  if (minMonths > maxMonths) throw new Error("预算行的最长月数不能小于最短月数。");
  const budgetFen = fen(input.budget, "预算行的总预算");
  if (!Array.isArray(input.entries) || input.entries.length < 2 || input.entries.length > 32) {
    throw new Error("请填写 2 到 32 行方案。");
  }
  const seen = new Map<string, number>();
  const options = Array.from(input.entries, (row, i): Quote => {
    const field = "第 " + (i + 1) + " 行的";
    const name = label(row?.name, 48, field + "方案名");
    const key = identifier(name);
    if (seen.has(key)) throw new Error(field + "方案名与第 " + seen.get(key) + " 行重复，请换个名字。");
    seen.set(key, i + 1);
    const source = label(row.source, 120, field + "依据");
    const upfrontFen = fen(row.upfront, field + "一次性费用");
    const monthlyFen = fen(row.monthly, field + "每月费用");
    const exitFen = fen(row.exit, field + "退出费用");
    return { name, source, upfrontFen, monthlyFen, exitFen, firstFen: 0, lastFen: 0, withinThrough: null };
  });
  return { minMonths, maxMonths, budgetFen, options };
}

export function fromReport(data: Comparison): Inputs {
  if (data?.schema !== "zhan.cost-comparison.v1" || data.currency !== "CNY" || !Array.isArray(data.options) ||
      !Number.isInteger(data.minMonths) || !Number.isInteger(data.maxMonths)) {
    throw new Error("请核对原报告中的预算和方案。");
  }
  const entries = Array.from(data.options, (q, i) => {
    const field = "原报告第 " + (i + 1) + " 行的";
    if (!q) throw new Error(field + "方案缺失。");
    return { name: q.name, source: q.source, upfront: amount(q.upfrontFen, field + "一次性费用"),
      monthly: amount(q.monthlyFen, field + "每月费用"), exit: amount(q.exitFen, field + "退出费用") };
  });
  const input = { min: String(data.minMonths), max: String(data.maxMonths),
    budget: amount(data.budgetFen, "原报告预算行的"), entries };
  parse(input);
  return input;
}

export function evaluate(input: Inputs): Comparison {
  const { minMonths, maxMonths, budgetFen, options } = parse(input);
  const bands: Comparison["bands"] = [];
  options.sort(byName);
  // At most 32 × 120 totals, each below 122 × 10^11 fen (a safe integer).
  for (let term = minMonths; term <= maxMonths; term++) {
    let lowest = budgetFen;
    const best: string[] = [];
    for (const option of options) {
      const total = price(option, term);
      if (term === minMonths) option.firstFen = total;
      if (term === maxMonths) option.lastFen = total;
      if (total > budgetFen) continue;
      option.withinThrough = term;
      if (total < lowest) {
        best.length = 0;
        lowest = total;
      }
      if (total === lowest) best.push(option.name);
    }
    const prev = bands.at(-1);
    if (prev && prev.best.length === best.length && best.every((name, i) => prev.best[i] === name)) {
      prev.through = term;
    } else {
      bands.push({ from: term, through: term, best });
    }
  }
  return { schema: "zhan.cost-comparison.v1", currency: "CNY", minMonths, maxMonths, budgetFen, options, bands };
}

export function materials(input: Inputs): Record<string, string> {
  const { minMonths, maxMonths } = parse(input);
  const text = (value: object) => JSON.stringify(value, null, 2) + "\n";
  const files: Record<string, string> = {
    "预算.json": text({ 最短月数: minMonths, 最长月数: maxMonths, 总预算元: input.budget }),
  };
  input.entries.forEach((row, i) => {
    files["方案" + String(i + 1).padStart(2, "0") + ".json"] = text({
      方案: row.name, 一次性元: row.upfront, 每月元: row.monthly, 退出元: row.exit, 依据: row.source,
    });
  });
  return files;
}
