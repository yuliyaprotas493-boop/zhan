// Stage F 结构化只读数据的前端解析：structuredViews / deliverable / costBasis / verdictLabel。
// 只读取后端真实返回的字段；缺失就标“后端未提供”，未知费用绝不显示为 0。

import { commissionedCost } from "./development.ts";

type Rec = Record<string, unknown>;
const rec = (v: unknown): Rec | null => (v && typeof v === "object" && !Array.isArray(v) ? (v as Rec) : null);
const str = (v: unknown): string => (typeof v === "string" ? v : "");
const num = (v: unknown): number | null => (typeof v === "number" && Number.isFinite(v) ? v : null);

export interface SvTable { type: "Table"; id: string; title: string; columns: { key: string; label: string }[]; rows: Rec[] }
export interface SvDiff { type: "Diff"; id: string; title: string; rows: { path: string; change: string }[]; summary: { created: number; modified: number; deleted: number } }
export interface SvChart { type: "Chart"; id: string; title: string; chartKind: "bar" | "line"; series: { label: string; value: number }[] }
export type SvItem = SvTable | SvDiff | SvChart;

export interface StructuredViewsRead { present: boolean; contract: string; readOnly: boolean; items: SvItem[]; skipped: number }

export function readStructuredViews(view: unknown): StructuredViewsRead {
  const sv = rec(rec(view)?.structuredViews);
  if (!sv) return { present: false, contract: "", readOnly: false, items: [], skipped: 0 };
  const items: SvItem[] = [];
  let skipped = 0;
  for (const raw of Array.isArray(sv.items) ? sv.items : []) {
    const it = rec(raw);
    if (!it) { skipped += 1; continue; }
    if (it.type === "Table" && Array.isArray(it.columns) && Array.isArray(it.rows)) {
      items.push({
        type: "Table", id: str(it.id), title: str(it.title),
        columns: it.columns.map((c) => ({ key: str(rec(c)?.key), label: str(rec(c)?.label) })),
        rows: it.rows.map((r) => rec(r) ?? {}),
      });
    } else if (it.type === "Diff" && Array.isArray(it.rows)) {
      const s = rec(it.summary) ?? {};
      items.push({
        type: "Diff", id: str(it.id), title: str(it.title),
        rows: it.rows.map((r) => ({ path: str(rec(r)?.path), change: str(rec(r)?.change) })),
        summary: { created: num(s.created) ?? 0, modified: num(s.modified) ?? 0, deleted: num(s.deleted) ?? 0 },
      });
    } else if (it.type === "Chart" && Array.isArray(it.series) && (it.chartKind === "bar" || it.chartKind === "line")) {
      items.push({
        type: "Chart", id: str(it.id), title: str(it.title), chartKind: it.chartKind,
        series: it.series.map((p) => ({ label: str(rec(p)?.label), value: num(rec(p)?.value) ?? 0 })),
      });
    } else skipped += 1;
  }
  return { present: true, contract: str(sv.contract), readOnly: sv.readOnly === true, items, skipped };
}

export interface DeliverableRead { present: boolean; provided: boolean; path: string; sizeBytes: number | null; text: string; review: string }

export function readDeliverable(view: unknown): DeliverableRead {
  const d = rec(rec(view)?.deliverable);
  if (!d) return { present: false, provided: false, path: "", sizeBytes: null, text: "", review: "" };
  return { present: d.present === true, provided: true, path: str(d.path), sizeBytes: num(d.sizeBytes), text: str(d.text), review: str(d.review) };
}

export interface CostRead { basis: string; label: string; amount: string }

const COST_LABELS: Record<string, string> = {
  local_zero_cost: "本机执行，零费用",
  unknown_model_cost: "有模型调用，费用未知",
  known_model_cost: "有模型调用，费用已知",
};

export function readCost(source: unknown): CostRead {
  const v = rec(source);
  if (rec(v?.development)?.commissioned === true) return {basis: "", label: commissionedCost, amount: ""};
  const cost = rec(v?.cost);
  const basis = str(v?.costBasis) || str(cost?.costBasis);
  if (!basis) return { basis: "", label: "后端未提供费用口径", amount: "" };
  const label = COST_LABELS[basis] ?? "费用口径：" + basis;
  const spent = num(cost?.spentMicros);
  let amount = "";
  if (basis === "unknown_model_cost" || (cost && cost.known === false) || (cost && spent === null && basis !== "local_zero_cost")) amount = "金额未知（不记为 0）";
  else if (basis === "known_model_cost" && spent !== null) amount = (spent / 1_000_000).toFixed(4).replace(/\.?0+$/, "") + "（按后端记录）";
  return { basis, label, amount };
}

export function readVerdictLabel(view: unknown): string {
  return str(rec(view)?.verdictLabel);
}

export const CHANGE_LABELS: Record<string, string> = { created: "新增", modified: "修改", deleted: "删除" };

export function cellText(v: unknown): string {
  if (v === null || v === undefined) return "";
  if (typeof v === "string" || typeof v === "number" || typeof v === "boolean") return String(v);
  return JSON.stringify(v);
}
