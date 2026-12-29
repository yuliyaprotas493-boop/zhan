import type { MuseV9Model } from "./shellModel";
import { DOT_REACTIONS } from "./shellLabels";
import { safeCopyText } from "./storage";

export function ContextMenus({ m }: { m: MuseV9Model }) {
  return (
    <>
      {/* Card Long-Press Frosted Context Menu */}
      {m.cardCtx ? (
        <div className="card-ctx-overlay is-open" role="dialog" aria-modal="true" onClick={() => m.setCardCtx(null)}>
          <div className="card-ctx-preview" onClick={(e) => e.stopPropagation()}>
            <div className="card-compact-left">
              <span className={`card-compact-dot is-${m.cardCtx.kind}`} aria-hidden="true" />
              <span className="card-compact-title">{m.cardCtx.title}</span>
            </div>
            {m.cardCtx.sub ? <p className="card-desc">{m.cardCtx.sub}</p> : null}
          </div>
          <div className="card-ctx-menu" role="menu" onClick={(e) => e.stopPropagation()}>
            <button
              type="button"
              className="card-ctx-item"
              onClick={() => m.quoteIntoChat(m.cardCtx.kind, m.cardCtx.title)}
            >
              <span>引用到对话</span>
              <span>↗</span>
            </button>
            {!m.cardCtx.inSheet && m.cardCtx.kind !== "create" ? (
              <button
                type="button"
                className="card-ctx-item"
                onClick={() => {
                  const { kind, id } = m.cardCtx;
                  m.setCardCtx(null);
                  if (m.development?.commissioned && kind === "task" && id.startsWith("live-ws-")) {
                    void m.openGoal(id.slice("live-ws-".length));
                  }
                  m.setSheetTarget({ kind, id });
                  m.setMode("sheet");
                }}
              >
                <span>展开详情</span>
              </button>
            ) : null}
            {m.cardCtx.kind === "task" && m.cardCtx.id.startsWith("live-ws-") ? (
              <>
                {(() => {
                  const task = m.tasks.find((item) => item.id === m.cardCtx?.id);
                  const goalId = task?.remoteId ?? m.cardCtx.id.slice("live-ws-".length);
                  const status = task?.backendStatus ?? "";
                  const ended = ["completed", "blocked", "rejected"].includes(status);
                  if (ended || !goalId) return null;
                  const paused = status === "paused" || status === "paused_by_authority";
                  return (
                    <>
                      <button
                        type="button"
                        className="card-ctx-item"
                        onClick={() => {
                          m.setCardCtx(null);
                          void m.runTaskAction(goalId, paused ? "resume" : "pause");
                        }}
                      >
                        <span>{paused ? "恢复" : "暂停"}</span>
                      </button>
                      {!m.approved && !m.development && !m.view?.projectOrder && <button
                        type="button"
                        className="card-ctx-item"
                        onClick={() => {
                          m.setCardCtx(null);
                          void m.runTaskAction(goalId, "replan");
                        }}
                      >
                        <span>重新规划</span>
                      </button>}
                    </>
                  );
                })()}
              </>
            ) : null}
            <button
              type="button"
              className="card-ctx-item"
              onClick={() => {
                const payload = m.cardCtx.sub ? `${m.cardCtx.title}\n${m.cardCtx.sub}` : m.cardCtx.title;
                m.setCardCtx(null);
                void safeCopyText(payload).then(ok => m.showToast(ok ? "已复制" : "复制失败，请检查剪贴板权限"));
              }}
            >
              <span>复制文本</span>
            </button>
          </div>
        </div>
      ) : null}

      {/* Chat Message Long-Press Frosted Focus Overlay */}
      {m.msgCtx ? (
        <div className="card-ctx-overlay is-open" role="dialog" aria-modal="true" onClick={() => m.setMsgCtx(null)}>
          <div className="dot-reaction-pill" onClick={(e) => e.stopPropagation()}>
            {DOT_REACTIONS.map((emoji) => (
              <button key={emoji} type="button" onClick={() => m.toggleReaction(m.msgCtx.id, emoji)}>
                {emoji}
              </button>
            ))}
          </div>
          <div className="card-ctx-preview" onClick={(e) => e.stopPropagation()}>
            <div>{m.msgCtx.text}</div>
          </div>
          <div className="card-ctx-menu" role="menu" onClick={(e) => e.stopPropagation()}>
            <button
              type="button"
              className="card-ctx-item"
              onClick={() => {
                m.setReplyTarget(m.msgCtx);
                m.setMsgCtx(null);
              }}
            >
              <span>回复</span>
            </button>
            <button
              type="button"
              className="card-ctx-item"
              onClick={() => {
                const txt = m.msgCtx.text;
                m.setMsgCtx(null);
                void safeCopyText(txt).then(ok => m.showToast(ok ? "已复制" : "复制失败，请检查剪贴板权限"));
              }}
            >
              <span>复制</span>
            </button>
            <button
              type="button"
              className="card-ctx-item"
              style={{ color: "#e5484d" }}
              onClick={() => {
                const id = m.msgCtx.id;
                m.setThreads((prev) =>
                  prev.map((t) =>
                    t.id === m.activeThread.id ? { ...t, messages: t.messages.filter((m) => m.id !== id) } : t,
                  ),
                );
                m.setMsgCtx(null);
              }}
            >
              <span>删除</span>
            </button>
          </div>
        </div>
      ) : null}

      {/* Toast */}
      {m.toast ? (
        <div className="toast is-open" role="status" aria-live="polite">
          <span>{m.toast.text}</span>
          {m.toast.undo ? (
            <button
              type="button"
              onClick={() => {
                const fn = m.toast.undo;
                m.setToast(null);
                fn?.();
              }}
            >
              撤回
            </button>
          ) : null}
        </div>
      ) : null}
    </>
  );
}
