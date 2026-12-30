import type {PrivateMethod} from "./localGoals";

function download(memory:string,id:string) {
  const link=document.createElement("a");
  link.href=URL.createObjectURL(new Blob([memory],{type:"text/markdown;charset=utf-8"}));
  link.download="专业写法-"+id+".md";
  link.click();
  window.setTimeout(()=>URL.revokeObjectURL(link.href),30000);
}

export function MethodReview({guide,busy,learn}:{guide:PrivateMethod;busy:boolean;learn:()=>void}) {
  if(guide.withdrawn)return <p className="lg-muted">已停止借用和送审，过去的办理与独审记录保留备查。</p>;
  if(guide.proposalUnverified)return null;
  const v=guide.learning;
  const reviewer=(v?.role??guide.learnRole)==="menxia"?"门下":"刑部";
  const assessments=v?.assessments??[];
  const checked=assessments.filter(r=>r.matched!==undefined);
  const matched=checked.filter(r=>r.matched);
  return <>
    {!v&&<p className="lg-muted">从签收原稿提取，只供原成员处理同类任务。尚未经过经验独审。</p>}
    {!v&&!guide.learnSeal&&!guide.proposalUnverified&&
      <p>审查席或独立本机模型不可用。可先登记，待独审后再记入成员档案。</p>}
    {v&&<div data-method-review={v.state}>
      <p role="status">{reviewer}{v.state==="running"?"正在独审这条写法，离开页面后仍会继续。":
        v.state==="interrupted"?"的独审结果待核，未记入成员档案。不会自动重试。":
        v.state==="rejected"?"退回了这条写法，未记入成员档案。":"独审通过，已记入原成员的本机专业记忆。"}</p>
      {v.reason&&<p>{v.reason}</p>}
      {v.state==="applied"&&<p className="lg-muted">{assessments.length?
        "独审后最近 "+assessments.length+" 份交付中，"+checked.length+" 份可核对，"+matched.length+
        " 份格式相符，其中 "+matched.filter(r=>r.state==="accepted").length+" 份已签收。按常用写法带入 "+checked.filter(r=>r.via==="default").length+" 份，手选 "+checked.filter(r=>r.via==="manual").length+" 份。格式相符只说明采用了写法。":
        "下次沿用后，这里会按原件核对格式和签收结果。"}</p>}
      <details className="lg-proof">
        <summary>查看经验独审依据</summary>
        <p>{reviewer} · {v.model} · 与起草模型同系列，独立性有限。仅本机模型审查，未代任何人签字。</p>
        <p>{v.trigger==="atAcceptance"?"签收时同时交审，":v.trigger==="afterAcceptance"?"签收后另行交审，":"早期记录未区分交审时间，"}单独授权至多 1 次。{v.prompt!==undefined&&v.completion!==undefined?
          "实测输入 "+v.prompt+"、输出 "+v.completion+" 个 Token。":"尚无可核实用量。"}</p>
        {v.state==="applied"&&<p>原稿引文　<q>{v.quote}</q></p>}
        <p>候选编号　{v.proposal}</p>
        <p>来源摘要　{v.source}</p>
        {v.evidence&&<p>独审记录摘要　{v.evidence}</p>}
        {v.memory&&<button type="button" className="org-link" onClick={()=>download(v.memory!,v.proposal)}>下载本条专业记忆</button>}
      </details>
    </div>}
    {guide.learnSeal&&<>
      <button type="button" className="org-link" onClick={learn} disabled={busy}>
        {v?"授权重新独审一次":"交"+reviewer+"独审，核实后记住"}</button>
      <p className="lg-muted">只用本机 {guide.learnModel} 核对这份原稿和写法，最多 1 次。与起草模型同系列，独立性有限。通过后设为同类任务的常用写法，保留已有常用选择。</p>
    </>}
  </>;
}
