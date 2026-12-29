/** Read-only verifier for the published round 17 rehearsal, never for edited estimates. */
import { evaluate } from "./whatIf.ts";

const PIN = "7bd2f889534e338534432496a4e8c385103f7057dfc49f91b57bab529df6997b";
// These projections aren't individually signed. Pin their exact UTF-8 texts, in this order.
const projections = ["goal.json", "budget.json", "packet.json", "upgrade-manifest.json",
  "upgrade-report.json", "review/reviewer.json"];
const SNAPSHOT = "7aa6c3dc1535825ab424aa292d9da7ce1a66dce69d8100df1c5f411e28fd4e7d";
const encode = (s: string) => new TextEncoder().encode(s);
const hex = (b: Uint8Array) => Array.from(b, n => n.toString(16).padStart(2, "0")).join("");
const hash = async (b: ReturnType<typeof encode>) => hex(new Uint8Array(await crypto.subtle.digest("SHA-256", b)));
const sha = (s: string) => hash(encode(s));
const sorted = (v: unknown, indent?: number) => JSON.stringify(v, (_, item) =>
  item && typeof item === "object" && !Array.isArray(item)
    ? Object.fromEntries(Object.keys(item).sort().map(k => [k, item[k]])) : item, indent);
const same = (a: unknown, b: unknown) => sorted(a) === sorted(b);
class Mismatch extends Error {}
function check(ok: unknown, part: string) {
  if (!ok) throw new Mismatch(part + "与公开演练记录不符，复核未通过。");
}

async function verify(files: Record<string, string>) {
  const used = new Set<string>();
  function text(path: string) {
    check(Object.hasOwn(files, path) && typeof files[path] === "string", "文件清单");
    used.add(path);
    return files[path];
  }
  const raw = projections.map(text);
  check(await sha(JSON.stringify(raw)) === SNAPSHOT, "任务、结算或发布记录");
  const [meta, budget, packet, release, report, identity] = raw.map(s => JSON.parse(s));
  const { public_key, ...reviewer } = identity;
  const publicBytes = Uint8Array.from(public_key.match(/../g) as string[], pair => parseInt(pair, 16));
  const fingerprint = await hash(publicBytes);
  check(fingerprint === PIN && packet.reviewerFingerprint === PIN, "审查公钥");
  const key = await crypto.subtle.importKey("raw", publicBytes, "Ed25519", false, ["verify"]);
  const goalId = meta.goalId, [goal] = packet.goals;
  check(packet.recomputed && packet.rehearsal && packet.goals.length === 1 && goal.goal === goalId &&
    goal.report === "方案成本比较" && goal.summary === "已复算" && goal.units.length === 5 &&
    meta.status === "completed" && !meta.acceptancePresent && !meta.modelCalls.length &&
    meta.history.length === 5 && !Object.keys(meta.pending).length, "演练任务");
  const boundary = report.checks.find((row: {name: string}) => row.name === "authorization_boundary");
  check(report.verdict === "PASS" && report.automaticDeliveryCheck && report.task_passed && report.integrity_passed &&
    report.verifiedCapsule === meta.capsule.integrity && report.capsule.integrity === report.verifiedCapsule &&
    report.capsule.seq === meta.capsule.seq && report.workbench.runtimeReceipts === goal.units.length &&
    boundary.status === "pass" && boundary.mode === "linux-trial-v1" && boundary.revision === release.revision &&
    boundary.files === Object.keys(release.sha256).length + 1 && boundary.manifestSha256 === await sha(raw[3]), "发行包复核");

  const paths = ["定制.json", "租用.json", "购入.json", "预算.json"];
  const sources = paths.map(path => text("input/" + path));
  const inputs = await Promise.all(sources.map(async (source, i) => {
    const sha256 = await sha(source);
    // Python's JSON source descriptor uses ASCII escapes and spaces after separators.
    const path = JSON.stringify(paths[i]).replace(/[^ -~]/g, c => "\\u" + c.charCodeAt(0).toString(16).padStart(4, "0"));
    const descriptor = '{"path": ' + path + ', "sha256": "' + sha256 + '"}';
    return { ref: await sha(sorted(["source", {text: descriptor}])), sha256, size: encode(source).length };
  }));
  const budgetRow = JSON.parse(sources[3]);
  const calculated = evaluate({min: String(budgetRow.最短月数), max: String(budgetRow.最长月数), budget: budgetRow.总预算元,
    entries: sources.slice(0, 3).map(source => {
      const row = JSON.parse(source);
      return {name: row.方案, source: row.依据, upfront: row.一次性元, monthly: row.每月元, exit: row.退出元};
    })});
  const costs = text("browser/COSTS.json");
  check(sorted(calculated, 2) + "\n" === costs, "总价、预算或并列结果");
  const requests = new Set<string>(), invocations = new Set<string>();
  for (const [i, unit] of goal.units.entries()) {
    const index = i === 4, uid = index ? "index" : "file-" + (i + 1);
    const row = meta.history.find((r: {unit_id: string}) => r.unit_id === uid);
    const iid = row.invocation_id, path = "work/" + goalId + "/" + unit.output;
    const receipt = text("receipts/" + iid + ".json"), result = JSON.parse(receipt);
    const items = index ? inputs : [inputs[i]];
    const content = index ? costs : JSON.stringify(inputs[i].sha256);
    const size = encode(content).length;
    const timing = result.builtinTiming;
    const ticks = [row.runtimeIntervalNs[0], timing.receivedNs, timing.startedNs, timing.endedNs,
      timing.finishedNs, row.runtimeIntervalNs[1]].map(Number);
    check(unit.unit === uid && unit.output === (index ? "COSTS.json" : "results/" + (i + 1) + ".json") &&
      meta.attempts[uid] === 1 && row.settled && row.phase === "reviewed" &&
      row.member_id === unit.member && row.member_id !== reviewer.member && row.review.reviewer_id === reviewer.member &&
      row.review.approved && row.review.invocation_id === iid && result.invocationId === iid && result.status === "succeeded" &&
      result.capabilityId === (index ? "fn.fs.write" : "fn.sha256") && timing.clock === "CLOCK_MONOTONIC" &&
      ticks.every((t, n) => Number.isSafeInteger(t) && (!n || t >= ticks[n-1])) &&
      same(result.output, index ? {bytes: size, path} : inputs[i].sha256) &&
      unit.receipt === await sha(receipt) && unit.sha256 === await sha(content) && same(unit.inputs, items), "原件或执行回执");
    invocations.add(iid);
    const manifest = '[{"bytes": ' + size + ', "path": "' + path + '", "sha256": "' + unit.sha256 + '"}]';
    check(await sha(manifest) === row.review.artifact_digest &&
      same(unit.versions.map((v: {current: boolean}) => v.current), index ? [true] : [false, true]), "交付摘要或审批版本");
    for (const version of unit.versions) {
      const ref = version.request, base = "review/" + ref;
      const request = text(base + ".json"), encoded = text(base + ".sig");
      const bytes = atob(encoded), signature = Uint8Array.from(bytes, ch => ch.charCodeAt(0));
      check(signature.length === 64 && btoa(bytes) === encoded && await sha(request) === ref &&
        await crypto.subtle.verify("Ed25519", key, signature, encode(request)), "独审签名或请求原件");
      const req = JSON.parse(request), c = req.check, b = c.bundle;
      check(version.signature === "现有签名有效" && same(req.reviewer, reviewer) &&
        req.public_key === public_key && req.plan_ref === goal.plan &&
        req.protocol === "zhan.inventory.approval.v1" && same(req.output, [path]) && !("supplement" in req) &&
        req.check_ref === await sha(sorted(["inventory-check", c])) && c.key.goal_id === goalId &&
        c.key.unit_id === uid && c.key.invocation_id === iid && same(c.inputs, items) && !("byteProof" in c) &&
        c.method === (index ? "costs.python-integer-window.v1" : "inventory.python-hashlib.v1") &&
        c.receipt_sha256 === unit.receipt && c.output_sha256 === unit.sha256 &&
        (b.history_ref === row.verification.history_ref) === version.current, "签名与原件关联");
      const clause = await sha('{"constraints": [], "text": ' + JSON.stringify(req.clauses.content.text) + '}');
      const review = {candidate_ref:b.candidate_ref, contract_ref:b.contract_ref, history_ref:b.history_ref,
        reviewer, covered:["content"], clause_hashes:{content:clause}, reviewed_deleted:[], substitute:false,
        check_ref:req.check_ref, signature:hex(signature), verdict:"pass"};
      check((await sha(sorted(["review", review])) === row.verification.review_ref) === version.current, "当前独审结论");
      requests.add(ref);
    }
  }
  const settled = new Set<string>();
  for (const lease of budget.leases) {
    check(lease.goal_id === goalId && invocations.has(lease.invocation) && !lease.conflict && lease.status === "settled" &&
      lease.dispatch_state === "settled" && !lease.pending && !lease.reserved && !lease.charged, "结算记录");
    settled.add(lease.invocation);
  }
  check(requests.size === 9 && invocations.size === 5 && settled.size === 5 && budget.totals.settled === 5 &&
    !budget.totals.spent && !budget.totals.unknown_usage && used.size === Object.keys(files).length, "证据清单");
  return {approvals: requests.size, receipts: invocations.size, fingerprint, reportSha256: await sha(costs), goalId};
}

export async function verifyQuotes(files: Record<string, string>): Promise<{
  approvals: number; receipts: number; fingerprint: string; reportSha256: string; goalId: string;
}> {
  try {
    return await verify({...files});
  } catch (error) {
    if (error instanceof Mismatch) throw error;
    if (!globalThis.crypto?.subtle || error instanceof Error && error.name === "NotSupportedError") {
      throw new Error("此环境不支持所需的 Web Crypto 或 Ed25519 验签，未完成复核。");
    }
    throw new Error("证据损坏或格式无法识别，未完成复核。");
  }
}
