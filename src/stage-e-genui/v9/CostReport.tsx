import { useEffect, useRef, useState } from "react";
import { months, price, yuan, type Comparison } from "../costs";
import "./styles/costs.css";

export type Selection = {term: number; setTerm: (month: number) => void};
type Props = {data: Comparison; initial?: number; draft?: boolean; onDiscuss?: (term: number) => Promise<void>;
  selection?: Selection};

export function CostReport({ data, initial, onDiscuss, draft, selection }: Props) {
  const [local, setLocal] = useState(initial && initial >= data.minMonths && initial <= data.maxMonths
    ? initial : data.minMonths);
  const {term, setTerm} = selection ?? {term: local, setTerm: setLocal};
  const [pending, setPending] = useState(false);
  const [error, setError] = useState("");
  const report = useRef<HTMLElement>(null);
  useEffect(() => {
    if (initial !== undefined && !draft) report.current?.scrollIntoView({block: "center"});
  }, [initial, draft]);
  const discuss = async () => {
    if (!onDiscuss || pending || draft) return;
    setError("");
    setPending(true);
    try { await onDiscuss(term); }
    catch (e) { setError((e as Error).message); }
    finally { setPending(false); }
  };
  const options = data.options.map(option => ({option, total: price(option, term)}))
    .sort((a, b) => a.total - b.total);
  const maximum = Math.max(...options.map(o => o.total), data.budgetFen, 1);
  const scale = (value: number) => (100 * value / maximum) + "%";
  const band = data.bands.find(b => term >= b.from && term <= b.through);
  const over = options[0].total - data.budgetFen;
  return <section ref={report} className="cost-report" aria-label="总成本比较">
    <h4>用多久，哪种方案更省钱？</h4>
    <p className="card-desc">总预算 {yuan(data.budgetFen)}，含一次性费用、月费和退出费。这里只比较报价，不判断性能，也不会购买。</p>
    <div className="cost-bands" role="group" aria-label="按使用期限查看">
      {data.bands.map(b => <button type="button" key={b.from} disabled={pending} aria-pressed={b === band}
        onClick={() => setTerm(b.from)}>
        <span>{months(b.from, b.through)}</span>
        <strong>{b.best.length ? b.best.map((name, i) => <bdi key={name}>{i ? "、" : ""}{name}</bdi>) : "都超预算"}
          {b.best.length > 1 && " 并列"}</strong>
      </button>)}
    </div>
    <div className="cost-spot" aria-live="polite">
      <strong>用 {term} 个月</strong>
      <span>{over > 0 ? "至少超出 " + yuan(over) : "最低 " + yuan(options[0].total)}</span>
    </div>
    {data.minMonths < data.maxMonths && <label className="cost-slider">
      <span>{data.minMonths}</span>
      <input type="range" aria-label="使用月数" disabled={pending} min={data.minMonths} max={data.maxMonths} step="1" value={term}
        aria-valuetext={term + " 个月"} onChange={e => setTerm(Number(e.currentTarget.value))} />
      <span>{data.maxMonths}</span>
    </label>}
    <div className="cost-options">
      {options.map(({option: o, total}) =>
        <details key={o.name} className={total > data.budgetFen ? "over" : band?.best.includes(o.name) ? "best" : ""}>
          <summary>
            <span className="cost-label"><bdi>{o.name}</bdi><strong>{yuan(total)}</strong></span>
            <span className="cost-rail" aria-hidden="true">
              <i style={{width: scale(total)}} /><b style={{left: scale(data.budgetFen)}} />
            </span>
            <small>{total > data.budgetFen ? "超出 " + yuan(total - data.budgetFen)
              : (band?.best.includes(o.name) ? "最低 · " : "") + "预算剩余 " + yuan(data.budgetFen - total)}</small>
          </summary>
          <p>一次性 {yuan(o.upfrontFen)}，每月 {yuan(o.monthlyFen)} × {term}，退出费 {yuan(o.exitFen)}。</p>
          <p>依据　<bdi>{o.source}</bdi></p>
          <p>{o.withinThrough === null ? "所选期限内都超预算。" : o.withinThrough === data.maxMonths
            ? "所选期限内都符合预算。" : "使用超过 " + o.withinThrough + " 个月会超预算。"}</p>
        </details>)}
    </div>
    <p className="card-desc">竖线表示预算上限。点开方案可查报价和计算依据。{draft
      ? "这是本地试算，未送独审。" : "独审复核的是所给文件和计算，未向外部核实报价。"}</p>
    {onDiscuss && !draft && <>
      <div className="wish-actions">
        <button type="button" className="btn-primary" disabled={pending} onClick={() => void discuss()}>
          {pending ? "核对交付中…" : `按 ${term} 个月讨论怎么选`}
        </button>
      </div>
      <p className="card-desc">会记下当时的总价和依据。相同期限回到同一份讨论。不会签收或购买。</p>
      {error && <p role="alert" className="wish-error">{error}</p>}
    </>}
  </section>;
}
