import { useMemo, useState, useEffect, useRef } from "react";
import { createRoot } from "react-dom/client";
import { CostReport } from "../../../src/stage-e-genui/v9/CostReport";
import { type Comparison } from "../../../src/stage-e-genui/costs";
import { evaluate, fromReport, type Inputs } from "../../../src/stage-e-genui/whatIf";
import { verifyQuotes } from "../../../src/stage-e-genui/quoteProof";
import { Forecast } from "./Forecast";
import { Editor, save, blank } from "./Inputs";
import "./workbook.css";

function payload(): {files:Record<string,string>; notices:string} {
  try {
    const p = JSON.parse(document.querySelector("#data")!.textContent!);
    if (p.files && typeof p.files === "object" && typeof p.notices === "string") return p;
  } catch { /* The verifier will give a visible error and leave the empty editor usable. */ }
  return {files:{}, notices:"许可文本缺失，请重新下载原文件。"};
}
const {files,notices} = payload();
const raw = files["browser/COSTS.json"];
type Proof = Awaited<ReturnType<typeof verifyQuotes>>;
const empty: Inputs = {min:"3",max:"12",budget:"5000",entries:[blank(),blank()]};
const jsonBlob = (text: string) => new Blob([text],{type:"application/json;charset=utf-8"});

function Brand() {
  return <div className="brand">
    <svg width="31" height="31" viewBox="0 0 40 40" aria-hidden="true">
      {Array.from({length:6},(_,i) => <path key={i} transform={`rotate(${i*60} 20 20)`}
        d="M20 19 Q9 7 20 1 Q31 7 20 19" fill={i%2 ? "#74bd92" : "#147860"}/>)}
      <circle cx="20" cy="20" r="3" fill="#163f33"/>
    </svg>
    <strong>绽</strong><span>个人决策</span>
  </div>;
}

function Evidence({proof}: {proof: Proof}) {
  const [checking, setChecking] = useState(false);
  const [message, announce] = useState("");
  const check = async () => {
    setChecking(true);
    try {
      const result = await verifyQuotes(files);
      announce(`复核完成，${result.approvals} 份签名有效，成本报告与逐月计算一致。`);
    } catch (e) { announce((e as Error).message); }
    finally { setChecking(false); }
  };
  return <section className="evidence block">
    <div className="e-head">
      <div><div className="eyebrow">原始任务 · 本机演练</div>
        <h2>“请帮我比较这几种方案的总成本”</h2></div>
      <button type="button" className="secondary" onClick={check} disabled={checking}>
        {checking ? "核验中…" : "再核验一次"}</button>
    </div>
    <ol>{[["4 份材料","1 份预算和 3 份报价"],[proof.receipts+" 条回执","4 份文件核对和 1 次汇总"],
      [proof.approvals+" 份独审签名","4 次初审、1 次汇总复审、4 次重核"],["核验通过","尚未由用户签收"]].map(([k,v],i) =>
        <li key={k}><span>{i+1}</span><div><strong>{k}</strong><small>{v}</small></div></li>)}</ol>
    <p role="status">{message}</p>
    <details><summary>查看原件、签名和计算方法</summary>
      <p>总成本等于一次性费用，加上每月费用乘以使用月数，再加退出费。每笔金额按分计算，预算不足时保留超支金额。报价为本地示例，不代表真实市场报价。</p>
      <p>本页按月复算四份输入，在本机核验五条回执与九份 Ed25519 签名。独立审查由另一位同模型家族的审查员完成。原演练没有调用模型、没有付费，也未替用户签收。签名只适用于原始交付。</p>
      <dl><dt>任务</dt><dd>{proof.goalId}</dd><dt>审查公钥指纹</dt><dd>{proof.fingerprint}</dd><dt>报告 SHA-256</dt><dd>{proof.reportSha256}</dd></dl>
      <div className="action-row">
        {["预算","租用","购入","定制"].map(name => <button key={name} type="button"
          onClick={() => save(jsonBlob(files["input/"+name+".json"]), name+".json")}>{name}.json</button>)}
        <button type="button" onClick={() => save(jsonBlob(JSON.stringify(files,null,2)), "绽-样例核验原件.json")}>下载 34 份核验原件</button>
      </div>
    </details>
  </section>;
}

function Workbook() {
  const [proof, setProof] = useState<Proof | null>(null);
  const [error, setError] = useState("");
  const [draft, changeMode] = useState(false);
  const [sampleMonth, sampleAt] = useState(6);
  const [draftMonth, draftAt] = useState<number | null>(null);
  const [input, update] = useState<Inputs>(empty);
  const result = useRef<HTMLDivElement>(null);
  const editor = useRef<HTMLDivElement>(null);
  const [editing, edit] = useState(false);
  useEffect(() => {
    verifyQuotes(files).then(confirmation => {
      update(fromReport(JSON.parse(raw)));
      setProof(confirmation);
    }).catch(e => {setError(e.message); changeMode(true); edit(true);});
  }, []);
  const {data, invalid} = useMemo(() => {
    if (!draft) return {data: proof ? JSON.parse(raw) as Comparison : null, invalid:""};
    try {return {data:evaluate(input), invalid:""};}
    catch(e) {return {data:null, invalid:(e as Error).message};}
  }, [draft,input,proof]);
  const term = data ? Math.max(data.minMonths, Math.min(data.maxMonths, draft ? draftMonth ?? sampleMonth : sampleMonth)) : 1;
  const selection = {term, setTerm:draft ? draftAt : sampleAt};
  const enter = (custom: boolean) => {
    if (custom && draftMonth === null) draftAt(sampleMonth);
    changeMode(custom);
    edit(custom);
    if (custom) requestAnimationFrame(() => editor.current?.scrollIntoView({block:"start"}));
    else window.scrollTo(0,0);
  };
  return <div className="mv9-app book">
    <header><Brand/><span className="local"><i/>离线可用 · 数据留在本机</span></header>
    <div className="intro">
      <div>
        <h1>{draft ? "算一算自己的方案" : "租用，还是购入？"}</h1>
        <p>{draft ? "改预算、使用期或报价，看看答案会不会变。"
          : "用同一笔预算比较三份报价。拖动使用月数，看看哪种方案最省钱。"}</p>
      </div>
      {proof && <nav aria-label="报告与试算">
        <button aria-pressed={!draft} type="button" onClick={() => enter(false)}>已审样例</button>
        <button aria-pressed={draft} type="button" onClick={() => enter(true)}>用自己的报价</button>
      </nav>}
    </div>
    {error && <div className="error block" role="alert">原样例未显示。{error} 你仍可使用空白试算。</div>}
    {!error && !proof && <p role="status">正在本机核对原始文件与独审签名…</p>}
    {draft && <div ref={editor} className="editing">
      {editing && <Editor value={input} update={update} invalid={invalid} show={() => {
        edit(false);
        requestAnimationFrame(() => result.current?.scrollIntoView({block:"start"}));
      }}/>}
    </div>}
    {data && <div ref={result} className="output">
      <section className="state-row">
        <span className={draft?"stage tag-draft":"stage"}>{draft?"本机试算 · 未送独审":"✓ 样例复核通过 · " + proof?.approvals + " 份签名有效"}</span>
        {draft ? <button type="button" className="text" onClick={() => enter(true)}>修改报价 ↑</button> :
          <button type="button" className="text" onClick={() => save(jsonBlob(raw),"COSTS.json")}>下载原始报告 ↓</button>}
      </section>
      <div className="layout">
        <Forecast data={data} selection={selection} />
        <div className="block side">
          <CostReport data={data} draft={draft} selection={selection} />
        </div>
      </div>
    </div>}
    {!draft && proof && <Evidence proof={proof}/>}
    {draft && <div className="action-row end">
      {proof && <button type="button" onClick={() => enter(false)}>返回已审样例</button>}
      {!editing && <button type="button" className="primary" onClick={() => enter(true)}>继续改报价</button>}
    </div>}
    <footer>绽　·　报价比较 <span>所有金额均为人民币，未下单，未付款。</span>
      <details><summary>软件许可</summary><pre>{notices}</pre></details>
    </footer>
  </div>;
}
createRoot(document.querySelector("#book")!).render(<Workbook/>);
