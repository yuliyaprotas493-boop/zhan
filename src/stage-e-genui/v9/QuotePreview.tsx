import { useEffect, useRef, useState } from "react";
import { months, price, yuan, type Comparison } from "../costs";
import { CostReport } from "./CostReport";
import "./styles/quote-preview.css";

type Draft = { sheet: string; budget: string; start: string; end: string };
type Props = {
  calculate: (input: { sheet: string; budget: string; start: number; end: number }) => Promise<Comparison>;
  close: () => void;
};

const header = "方案,一次性元,每月元,退出元,依据";
const example: Draft = {
  sheet: [header, "公交,0,90,0,虚构示例", "共享单车,0,60,0,虚构示例", "买车,300,5,0,虚构示例"].join("\n"),
  budget: "900", start: "3", end: "12",
};
const limit = 32 * 1024;

function download(data: Comparison, term: number) {
  const text = [
    "报价试算说明（本机试算，未送独审，不是正式交付）",
    "按输入报价计算，未核实报价，也不会购买。",
    `使用 ${term} 个月，总预算 ${yuan(data.budgetFen)}。`,
    "总成本 = 一次性费用 + 每月费用 × 使用月数 + 退出费。",
    "",
    ...data.options.map(o => {
      const total = price(o, term), left = data.budgetFen - total;
      return [o.name, `${yuan(o.upfrontFen)} + ${yuan(o.monthlyFen)} × ${term} + ${yuan(o.exitFen)} = ${yuan(total)}`,
        (left < 0 ? "超出预算 " : "预算剩余 ") + yuan(Math.abs(left)), "依据　" + o.source, ""].join("\n");
    }),
    "各期限内符合预算且总成本最低的方案",
    ...data.bands.map(b => months(b.from, b.through) + "　" + (b.best.join("、") || "都超预算")),
  ].join("\n");
  const link = document.createElement("a");
  link.href = URL.createObjectURL(new Blob([text], {type: "text/plain;charset=utf-8"}));
  link.download = "报价试算说明.txt";
  link.click();
  window.setTimeout(() => URL.revokeObjectURL(link.href), 1000);
}

export function QuotePreview({ calculate, close }: Props) {
  const [draft, setDraft] = useState<Draft>({sheet: "", budget: "", start: "", end: ""});
  const [dirty, setDirty] = useState(false);
  const [error, setError] = useState("");
  const [pending, setPending] = useState("");
  const [result, setResult] = useState<Comparison>();
  const [term, setTerm] = useState(1);
  const picker = useRef<HTMLInputElement>(null);
  const report = useRef<HTMLDivElement>(null);
  const epoch = useRef(0);

  const leave = () => {
    if (dirty && !window.confirm("离开后会清空试算草稿。确定返回吗？")) return;
    ++epoch.current;
    close();
  };
  useEffect(() => () => { ++epoch.current; }, []);
  useEffect(() => {
    const escape = (e: KeyboardEvent) => {
      if (e.key !== "Escape" || e.isComposing || e.defaultPrevented) return;
      e.preventDefault();
      if (!e.repeat) leave();
    };
    const warn = (e: BeforeUnloadEvent) => { e.preventDefault(); e.returnValue = ""; };
    window.addEventListener("keydown", escape, true);
    if (dirty) window.addEventListener("beforeunload", warn);
    return () => {
      window.removeEventListener("keydown", escape, true);
      window.removeEventListener("beforeunload", warn);
    };
  }, [dirty, close]);
  useEffect(() => {
    if (result) report.current?.focus();
  }, [result]);

  // File reads and calculations share one generation. Editing invalidates both.
  const reset = () => {
    setPending("");
    setError("");
    setResult(undefined);
    return ++epoch.current;
  };
  const edit = (patch: Partial<Draft>) => {
    reset();
    const next = {...draft, ...patch};
    setDraft(next);
    setDirty(Object.values(next).some(Boolean));
  };
  const open = async (file: File) => {
    // A file chooser is tentative. Retain the old calculation and month until
    // a valid replacement is accepted. Invalidate in-flight responses now.
    const seq = ++epoch.current;
    setError("");
    setPending("");
    if (!/\.(csv|tsv)$/i.test(file.name)) return setError("请选择 CSV 或 TSV 报价表。");
    if (file.size > limit) return setError("文件超过 32 KiB，请缩短报价表。");
    setPending("正在读取报价表…");
    try {
      const bytes = await file.arrayBuffer();
      if (seq !== epoch.current) return;
      const sheet = new TextDecoder("utf-8", {fatal: true}).decode(bytes);
      if (!sheet.trim()) return setError("文件为空，请选择含表头和方案的报价表。");
      if (sheet.includes("\u0000")) return setError("无法读取，请另存为 UTF-8 文本。");
      if (draft.sheet === sheet) return;
      if (dirty && draft.sheet && !window.confirm("用这个文件替换已输入的报价表吗？")) return;
      edit({sheet});
    } catch {
      if (seq === epoch.current) setError("无法读取文件，请确认文件可打开且使用 UTF-8 编码。");
    } finally {
      if (seq === epoch.current) setPending("");
    }
  };
  const run = async (input: Draft) => {
    const seq = reset();
    const {sheet, budget} = input;
    if (!sheet.trim()) return setError("请粘贴或打开报价表。");
    if (sheet.length > limit || new TextEncoder().encode(sheet).length > limit)
      return setError("报价表超过 32 KiB，请缩短内容。");
    if (!/^(?:0|[1-9][0-9]{0,8})(?:\.[0-9]{1,2})?$/.test(budget))
      return setError("总预算请填 0 至 999999999.99 元，整数部分不加前导零，最多两位小数。");
    const start = Number(input.start), end = Number(input.end);
    if (![input.start, input.end].every(v => /^[1-9][0-9]{0,2}$/.test(v)) || start > end || end > 120)
      return setError("月数请填 1 至 120 的整数，最长月数不能小于最短月数。");
    setPending("正在试算…");
    try {
      const data = await calculate({sheet, budget, start, end});
      if (seq !== epoch.current) return;
      setTerm(data.minMonths);
      setResult(data);
    } catch (e) {
      if (seq === epoch.current) setError(e instanceof Error && e.message || "试算未完成，请核对报价表后重试。");
    } finally {
      if (seq === epoch.current) setPending("");
    }
  };

  return <>
    <div className="scrim" onClick={leave} />
    <form className="input-sheet quote-preview" aria-label="报价试算" autoComplete="off"
      onSubmit={e => { e.preventDefault(); if (!pending) void run(draft); }}>
      <div className="quote-scroll">
        <h3 className="card-title">报价试算</h3>
        <p className="card-desc">只在本机计算。草稿不保存，试算不送审，也不会下单。</p>
        <div className="wish-actions">
          <input hidden type="file" ref={picker} accept=".csv,.tsv" aria-label="选择报价文件"
            onChange={e => {
              const file = e.currentTarget.files?.[0];
              e.currentTarget.value = "";
              if (file) void open(file);
            }} />
          <button type="button" className="btn-ghost" onClick={() => picker.current?.click()}>打开报价表</button>
          <button type="button" className="btn-ghost" onClick={() => {
            if (dirty && !window.confirm("用虚构示例替换当前报价、预算和期限吗？")) return;
            setDraft(example);
            setDirty(false);
            void run(example);
          }}>用虚构示例试算</button>
        </div>
        <label className="quote-sheet">报价表
          <textarea rows={5} spellCheck={false} value={draft.sheet} placeholder={header}
            aria-describedby="quote-format" onChange={e => edit({sheet: e.currentTarget.value})} />
        </label>
        <p id="quote-format" className="card-desc">可粘贴表格，或打开 UTF-8 的 CSV、TSV 文件，最多 32 KiB。含表头，另列 2 至 32 个方案。</p>
        <details className="quote-help">
          <summary>表头和费用怎么填？</summary>
          <p>{header}</p>
          <p>用英文逗号、中文逗号或制表符分隔。每行一个方案，名称不能重复。方案名最多 48 字，依据最多 120 字。</p>
          <p>金额用人民币元，最多两位小数，没有费用填 0。每月填整套方案的月总额，退出费在期末计一次，预算覆盖全期。</p>
        </details>
        <div className="quote-limits">
          <label>总预算（元）<input inputMode="decimal" value={draft.budget} onChange={e => edit({budget: e.currentTarget.value})} /></label>
          <label>最短月数<input inputMode="numeric" value={draft.start} onChange={e => edit({start: e.currentTarget.value})} /></label>
          <label>最长月数<input inputMode="numeric" value={draft.end} onChange={e => edit({end: e.currentTarget.value})} /></label>
        </div>
        {result && <div className="quote-result" tabIndex={-1} ref={report} aria-label="本机试算结果" role="region">
          <CostReport data={result} draft selection={{term, setTerm}} />
          <button type="button" className="btn-ghost" onClick={() => download(result,term)}>下载试算说明</button>
        </div>}
      </div>
      {error && <p role="alert">{error}</p>}
      {pending && <p role="status">{pending}</p>}
      <div className="wish-actions">
        <button type="button" className="btn-ghost" onClick={leave}>返回</button>
        <button type="submit" className="btn-primary" disabled={!!pending}>试算</button>
      </div>
    </form>
  </>;
}
