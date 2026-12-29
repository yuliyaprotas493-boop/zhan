import { useEffect, useRef, useState, type PointerEvent } from "react";
import { price, yuan, type Comparison } from "../../../src/stage-e-genui/costs";
import type { Selection } from "../../../src/stage-e-genui/v9/CostReport";

const inks = ["#bd7547", "#007d5b", "#526eb1", "#804b84", "#974046", "#4c6676"];
const axisStep = (max: number) => {
  const size = 10 ** Math.floor(Math.log10(Math.max(1, max / 4)));
  return [1, 1.5, 2, 2.5, 4, 5, 7.5, 10].map(f => Math.ceil(size * f)).find(x => x * 4 >= max) ?? max;
};
function compact(fen: number) {
  if (fen >= 1e10) return +(fen / 1e10).toFixed(2) + " 亿";
  if (fen >= 1e7) return +(fen / 1e6).toFixed(2) + " 万";
  return yuan(fen).slice(1);
}

function explain(data: Comparison, term: number) {
  const ranked = [...data.options].sort((a, b) => price(a, term) - price(b, term));
  const [first, second] = ranked;
  const low = price(first, term), higher = price(second, term);
  const gap = higher - low;
  const tied = ranked.filter(q => price(q, term) === low);
  const fixed = first.upfrontFen + first.exitFen - second.upfrontFen - second.exitFen;
  const monthly = first.monthlyFen - second.monthlyFen;
  const next = data.bands.find(b => b.from > term);
  const leaders = tied.slice(0, 2).map(o => o.name).join("、") + (tied.length > 2 ? "等 " + tied.length + " 个方案" : "");
  const title = low > data.budgetFen ? "所有报价都超出预算" : leaders + (gap ? "更省钱" : "并列最低");
  let note = "";
  if (low > data.budgetFen) {
    note = `即使选报价最低的「${first.name}」，也会超出 ${yuan(low - data.budgetFen)}。` +
      (term > data.minMonths && price(first,data.minMonths) <= data.budgetFen ?
        "可以试试缩短使用期限，或重新询价。" : "可核对费用明细，或重新询价。");
  } else if (fixed * monthly < 0) {
    const smaller = fixed < 0 ? first : second;
    const larger = fixed < 0 ? second : first;
    note = `把一次性费用和退出费相加，「${smaller.name}」比「${larger.name}」少付 ${yuan(Math.abs(fixed))}，但每月多付 ${yuan(Math.abs(monthly))}。`;
  } else {
    note = gap ? `按这段使用期计算，「${first.name}」比第二便宜的「${second.name}」少花 ${yuan(gap)}。`
      : "同价时，价格无法帮你取舍。可以再比退出条件、服务可靠性和维修责任。";
  }
  if (next && low <= data.budgetFen) {
    const leader = next.best.length > 1 ? "有多个方案并列最低" : next.best.length
      ? "「" + next.best[0] + "」的报价最低" : "所有方案都超预算";
    note += `用到第 ${next.from} 个月，${leader}。`;
  }
  return {title, low, note};
}

export function Forecast({data, selection}: {data: Comparison; selection: Selection}) {
  const {term, setTerm} = selection;
  const info = explain(data, term);
  const area = useRef<HTMLDivElement>(null);
  const [width, resize] = useState(540);
  useEffect(() => {
    const observer = new ResizeObserver(rows => resize(Math.max(200, Math.floor(rows[0].contentRect.width))));
    observer.observe(area.current!);
    return () => observer.disconnect();
  }, []);
  const {minMonths: start, maxMonths: end, budgetFen: budget} = data;
  const peak = Math.max(...data.options.map(o => o.lastFen), 1);
  const step = axisStep(Math.max(peak, budget <= peak * 1.75 ? budget : 0));
  const height = width < 360 ? 227 : 267;
  const left = 63, right = width - 22, top = 22, bottom = height - 33;
  const x = (m: number) => end === start ? (left + right)/2 : left + (right-left) * (m-start)/(end-start);
  const y = (amount: number) => bottom - (bottom-top) * amount / (step * 4);
  const ticks = Math.min(end-start, Math.max(2, Math.floor((right - left)/42)));
  const marks = Array.from({length:ticks+1}, (_, i) => start + Math.round((end-start)*i/Math.max(1,ticks)));
  const move = (e: PointerEvent<SVGSVGElement>) => {
    if (end === start) return;
    const frame = e.currentTarget.getBoundingClientRect();
    const ratio = ((e.clientX - frame.left) * width / frame.width - left)/(right-left);
    setTerm(Math.round(start + Math.max(0, Math.min(1, ratio)) * (end-start)));
  };
  const color = (i: number) => inks[i] ?? "#929c98";
  const band = data.bands.find(b => term >= b.from && term <= b.through)!;
  return <article className="block forecast">
    <div className="f-summary">
      <div className="eyebrow">使用 {term} 个月 · 最低总价</div>
      <strong className="f-total">{yuan(info.low)}</strong>
      <h2>{info.title}</h2>
      <p>{info.note}</p>
    </div>
    <div className="f-top"><h3>不同使用期的总价</h3><span>单位　元</span></div>
    <div className="f-area" ref={area}>
      <svg viewBox={`0 0 ${width} ${height}`} role="img"
        aria-label={`使用 ${start} 到 ${end} 个月的总成本。当前为 ${term} 个月。也可使用月数滑杆调整。`}
        onPointerDown={e => {e.currentTarget.setPointerCapture(e.pointerId); move(e);}}
        onPointerMove={e => {if (e.currentTarget.hasPointerCapture(e.pointerId)) move(e);}}>
        {[0,1,2,3,4].map(i => <g key={i}>
          <line x1={left} y1={y(i*step)} x2={right} y2={y(i*step)} stroke="#e1e7e3" />
          <text textAnchor="end" x={left-9} y={y(i*step)+4}>{compact(i*step)}</text>
        </g>)}
        {budget > 0 && budget <= 4*step && <line x1={left} x2={right} y1={y(budget)} y2={y(budget)}
          stroke="#8a918d" strokeDasharray="4 5" strokeWidth="1.3" />}
        {marks.filter(m => Math.abs(x(m)-x(term))>32).map(m =>
          <text key={m} textAnchor="middle" x={x(m)} y={bottom+22}>{m}</text>)}
        <line x1={x(term)} x2={x(term)} y1={top-6} y2={bottom+2} stroke="#233a33" strokeWidth="1.1" />
        <rect x={x(term)-20} y={bottom+6} width="40" height="22" fill="#1c3b33" rx="7" />
        <text className="marker" x={x(term)} y={bottom+21} textAnchor="middle">{term}月</text>
        {data.options.map((o,i) => <line key={o.name} x1={x(start)} x2={x(end)} y1={y(o.firstFen)}
          y2={y(o.lastFen)} stroke={color(i)} strokeWidth={i<6 ? 2.5 : 1.3} opacity={i<6?1:.55} />)}
        {data.options.map((o,i) => <circle key={o.name} cx={x(term)} cy={y(price(o,term))}
          r={band.best.includes(o.name) ? 6 : 4.5} stroke="#fff" strokeWidth={2} fill={color(i)}/>)}
      </svg>
    </div>
    <div className="f-legend">{data.options.slice(0, 6).map((o,i) =>
      <span key={o.name}><i style={{background:color(i)}}/>{o.name}</span>)}
      {data.options.length > 6 && <span><i style={{background:color(6)}}/>其余 {data.options.length - 6} 项</span>}
      {budget > 0 && budget <= 4*step && <span><i className="dashed"/>预算</span>}
    </div>
    <p className="footnote">{end === start ? "本次只核对一个月数。" : "在图上拖动竖线，查看其他月份的总价。"}金额已包含退出费。</p>
  </article>;
}
