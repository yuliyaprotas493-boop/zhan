/** Values are supplied by the bound cost order and represented in integer fen. */
export type CostScope = {minMonths: number; maxMonths: number; budgetFen: number};
export type Quote = {
  name: string; source: string; upfrontFen: number; monthlyFen: number; exitFen: number;
  firstFen: number; lastFen: number; withinThrough: number | null;
};
export type Comparison = CostScope & {
  schema: "zhan.cost-comparison.v1"; currency: "CNY"; options: Quote[];
  bands: {from: number; through: number; best: string[]}[];
};

export function costScope(data: unknown): CostScope | undefined {
  const obj = data as CostScope;
  if (!obj || !Number.isInteger(obj.minMonths) || !Number.isInteger(obj.maxMonths) ||
      obj.minMonths < 1 || obj.minMonths > obj.maxMonths || obj.maxMonths > 120 ||
      !Number.isSafeInteger(obj.budgetFen) || obj.budgetFen < 0) return;
  return {minMonths: obj.minMonths, maxMonths: obj.maxMonths, budgetFen: obj.budgetFen};
}

export function yuan(fen: number) {
  return "¥" + Math.floor(fen / 100).toLocaleString("zh-CN") + (fen % 100 ? "." + String(fen % 100).padStart(2, "0") : "");
}
export function months(first: number, last: number) {
  return (first === last ? String(first) : first + "–" + last) + " 个月";
}
export function price(option: Quote, term: number) {
  return option.upfrontFen + option.monthlyFen * term + option.exitFen;
}
