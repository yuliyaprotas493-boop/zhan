import {countAll,providers,states,type Entry,type Inbox} from "./approvalGuide";

const categories:Record<Entry["state"],string>={
  pending:"待我核对",sent:"拒绝已写入，待回执",archived:"插件已归档拒绝",
  unconfirmed:"超时未确认",expired:"已过期",native:"在原客户端核对",other:"已结束，结果待核对",
};

export function ApprovalBreakdown({view}:{view:Inbox}) {
  const summary=view.breakdown;
  if (!summary?.total) return null;
  return <details className="approval-breakdown">
    <summary>按客户端核对 · {summary.agents.length} 路 · {summary.total} 条</summary>
    <p>只统计本次读到且能核对的申请，每条只计当前状态。插件归档不代表外部平台已收到决定。</p>
    {summary.scanLimited && <p>已到扫描上限，以下仅为已读部分。</p>}
    {view.incomplete && <p>无法核对的文件未计入。</p>}
    {summary.total>view.rows.length &&
      <p>下方明细只列前 {view.rows.length} 条，另有 {summary.total-view.rows.length} 条请在原客户端核对。</p>}
    <ul>{summary.agents.map(line=><li key={line.agent}>
      <strong>{providers[line.agent]} · {countAll(line)} 条</strong>
      <p>{states.filter(key=>line[key]>0).map(key=>categories[key]+" "+line[key]).join(" · ")}</p>
    </li>)}</ul>
  </details>;
}
