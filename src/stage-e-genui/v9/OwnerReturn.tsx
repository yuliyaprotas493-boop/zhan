import { useLayoutEffect, useRef, useState, type ReactNode } from "react";
import type { MuseV9Model } from "./shellModel";
import type { V9IntentResult } from "./types";
import { returnTrail, validReturnReason } from "./ownerReturn.ts";

type ReturnProps = {
  note?: string;
  remaining: number;
  localText?: boolean;
  busy: boolean;
  onIntent: NonNullable<MuseV9Model["onIntent"]>;
  children: ReactNode;
};

export function OwnerReturn({ remaining, localText, busy, onIntent, children, note }: ReturnProps) {
  const [open, setOpen] = useState(false);
  const [reason, setReason] = useState("");
  const [sending, setSending] = useState(false);
  const [result, setResult] = useState<V9IntentResult | null>(null);
  const submitted = useRef(false);
  const count = [...reason].length;
  const blank = !reason.trim();
  const valid = validReturnReason(reason);
  const locked = result && result.status !== "failed";
  const submit = async (revise: boolean) => {
    if (busy || submitted.current || !valid || (revise && remaining === 0)) return;
    submitted.current = true;
    setSending(true);
    setResult(null);
    const unknown: V9IntentResult = {status: "unknown", message: "退回结果尚未确认，请重新打开本单核对，勿重复提交。"};
    try {
      const reply = await onIntent(revise ? "project.return.revise" : "project.return.close", reason);
      if (reply && reply.status === "failed") {
        submitted.current = false;
        setResult(reply);
      } else {
        setResult(reply && reply.status === "confirmed" ? reply : unknown);
      }
    } catch {
      setResult(unknown);
    } finally {
      setSending(false);
    }
  };

  if (!open) return <div className="wish-actions owner-return-actions">
    {children}
    <button type="button" className="btn-ghost" disabled={busy}
      onClick={() => setOpen(true)}>退回修改</button>
  </div>;

  return <section className="wish-editor change-details owner-return" aria-label="退回修改"
    data-protect-draft={locked ? undefined : ""}>
    {note && !reason && !locked && <button type="button" className="org-link" disabled={sending}
      onClick={() => setReason(note)}>引用本单最近笔记</button>}
    <label>哪里需要修改？
      <textarea rows={4} autoFocus value={reason} readOnly={sending || !!locked}
        aria-describedby="return-guidance" aria-invalid={!!reason && !valid}
        onChange={event => { setReason(event.target.value); setResult(null); }} />
    </label>
    <p className="card-desc" id="return-guidance">{count} / 480 字
      {reason && !valid && (count > 480 ? "　请缩短到 480 字以内。" :
        blank ? "　请写下退回原因。" : "　请去掉无效字符。")}</p>
    {!locked && <>
      <p>{remaining > 0
        ? localText
          ? "项目还可安排 " + remaining + " 张工单。安排修改会用 1 张，请在上面写完整新要求，如「把“原词”改成“另一个词”」。会从开项原件重做并重新复核。"
          : "项目还可安排 " + remaining + " 张工单。安排修改会占用其中 1 张，工程作者会收到你的反馈，按原目标修改后重新独审。"
        : "本项目的工单额度已用完，只能退回本版。"}</p>
      <p className="card-desc">仅退回会保留反馈和本版记录，不再安排修改。</p>
      <div className="wish-actions owner-return-actions">
        {remaining > 0 && <button type="button" className="btn-primary" disabled={!valid || sending}
          onClick={event => { if (event.detail <= 1) void submit(true); }}>退回并安排修改</button>}
        <button type="button" className={remaining ? "btn-ghost" : "btn-primary"} disabled={!valid || sending}
          onClick={event => { if (event.detail <= 1) void submit(false); }}>仅退回本版</button>
        <button type="button" className="btn-ghost" disabled={sending}
          onClick={() => { setOpen(false); setResult(null); setReason(""); }}>取消</button>
      </div>
    </>}
    <p role="status" className="card-desc">{sending ? "正在提交退回意见…" : result?.message}</p>
  </section>;
}

export function ReturnTrail({ m }: { m: MuseV9Model }) {
  const [message, setMessage] = useState("");
  const [busy, setBusy] = useState(false);
  const navigation = useRef(0);
  useLayoutEffect(() => () => { navigation.current++; }, [m.sheetTarget]);
  const trail = m.view && returnTrail(m.view);
  if (!trail) return null;
  const { previous, returned, nextGoal } = trail;
  const open = async (id: string) => {
    if (!m.onIntent || busy) return;
    const request = ++navigation.current;
    setBusy(true);
    setMessage("");
    try {
      const result = await m.onIntent("goal.open:" + id);
      if (request !== navigation.current) return;
      if (result && result.status === "confirmed") {
        m.setSpace("tasks");
        m.setSheetTarget(current => current === m.sheetTarget ? {kind: "task", id: "live-ws-" + id} : current);
      } else setMessage("未能打开关联工单，请从任务列表重新查看。");
    } catch {
      if (request === navigation.current) setMessage("未能打开关联工单，请检查连接。");
    } finally {
      if (request === navigation.current) setBusy(false);
    }
  };
  const link = (id: string, label: string) => m.onIntent && <button type="button" className="responsible-member"
    disabled={busy} onClick={() => void open(id)}>{label}</button>;
  return <article className="card owner-return">
    {previous && <>
      <h3 className="card-title">上一版的试用反馈</h3>
      <p className="return-reason" dir="auto">{previous.reason}</p>
      {link(previous.goal, "查看上一版")}
    </>}
    {returned && <>
      <h3 className="card-title">本版已退回</h3>
      <p className="return-reason" dir="auto">{returned.reason}</p>
      {nextGoal ? link(nextGoal, "查看修改单") : !returned.nextGoal &&
        <p className="card-desc">仅退回本版，未安排新工单。</p>}
    </>}
    {message && <p role="status" className="card-desc">{message}</p>}
  </article>;
}
