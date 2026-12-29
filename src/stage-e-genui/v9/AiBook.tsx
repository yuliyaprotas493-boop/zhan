import { useRef } from "react";
import type { MuseV9Model } from "./shellModel";
import type { V9ChatThread } from "./types";
import "./styles/bookActions.css";

export function AiBook({ m }: { m: MuseV9Model }) {
  const gestureRef = useRef<{ x: number; y: number; left: number } | null>(null);
  const closeBook = () => {
    m.setMode("idle");
    m.setSpace(m.returnOrigin.space);
  };
  const canTransfer = Boolean(m.discussions && (m.personalSpace || m.onIntent));
  const transfer = () => {
    if (!canTransfer) return;
    if (m.pendingQuotes.length || m.replyTarget) {
      m.showToast("只能带文字，请先移除引用或取消回复。");
      return;
    }
    if (!m.chatInput.trim()) {
      m.showToast("先写下想带到工作台的内容。");
      return;
    }
    if (m.quickText && m.quickText !== m.chatInput) {
      m.showToast("工作台已有草稿，请先到「记一件事」处理。");
      return;
    }
    if (!m.quickText) m.setQuickText(m.chatInput);
    m.setMode("input");
  };
  const point = (e: React.TouchEvent) => e.changedTouches[0] ?? e.touches[0];
  return (
    <>
      {/* 3-Page AI Book (创作 ↔ 对话 ↔ 脉络) */}
      {m.mode === "ai_book" ? (
        <section className="ai-book" aria-label="对话空间">
          <div
            className="book-topbar"
            style={{ justifyContent: "center" }}
            onDoubleClick={closeBook}
            onTouchStart={(e) => {
              const t0 = point(e);
              gestureRef.current = { x: t0.clientX, y: t0.clientY, left: -1 };
            }}
            onTouchEnd={(e) => {
              const start = gestureRef.current;
              gestureRef.current = null;
              if (!start) return;
              const t0 = point(e);
              const dx = t0.clientX - start.x;
              const dy = t0.clientY - start.y;
              if (dy > 70 && dy > Math.abs(dx)) closeBook();
            }}
          >
            {m.personalSpace ? <span className="card-compact-metric">本机对话</span> : <div className="seg-control book-seg">
              {([[0, "创作"], [1, "对话"], [2, "脉络"]] as [number, string][]).map(([pIdx, lbl]) => (
                <button
                  key={pIdx}
                  type="button"
                  aria-pressed={m.bookPage === pIdx}
                  className={`seg-btn${m.bookPage === pIdx ? " is-active" : ""}`}
                  onClick={() => {
                    m.bookUserSwipedRef.current = true;
                    m.forceBookPage(pIdx);
                  }}
                >
                  {lbl}
                </button>
              ))}
            </div>}
          </div>

          <div
            className="book-pager"
            ref={m.bookPagerRef}
            onTouchStart={(e) => {
              m.bookUserSwipedRef.current = true;
              const t0 = point(e);
              const pager = m.bookPagerRef.current;
              gestureRef.current = { x: t0.clientX, y: t0.clientY, left: pager?.scrollLeft ?? 0 };
            }}
            onTouchEnd={(e) => {
              const start = gestureRef.current;
              gestureRef.current = null;
              if (!start || start.left > 8) return;
              const t0 = point(e);
              const dx = t0.clientX - start.x;
              const dy = t0.clientY - start.y;
              if (dx > 70 && dx > Math.abs(dy)) closeBook();
            }}
            onScroll={() => {
              const p = m.bookPagerRef.current;
              if (p && p.clientWidth > 0) {
                m.setBookPage(Math.round(p.scrollLeft / p.clientWidth));
              }
            }}
          >
            {/* Page 0: 创作 */}
            {!m.personalSpace && <div className="book-page" style={{ padding: 20 }} />}

            {/* Page 1: 对话 (Dot-caliber serene chat, text-only Muse header) */}
            <div className="book-page">
              <div className="chat-util-bar">
                <button
                  type="button"
                  className="chat-util-btn"
                  aria-label="历史"
                  onClick={() => {
                    const nextIdx = (m.threads.findIndex((t) => t.id === m.activeThread.id) + 1) % m.threads.length;
                    m.setActiveThreadId(m.threads[nextIdx].id);
                  }}
                >
                  ≡
                </button>
                <div className="book-record">
                  <span className="chat-avatar-name">Muse</span>
                  <span id="book-local">发送只保存在本机，机器人不会回复。</span>
                </div>
                <button
                  type="button"
                  className="chat-util-btn"
                  aria-label="新对话"
                  onClick={() => {
                    const nt: V9ChatThread = { id: `th-${Date.now().toString(36)}`, title: "Muse", updatedAt: Date.now(), messages: [] };
                    m.setThreads((prev) => [nt, ...prev]);
                    m.setActiveThreadId(nt.id);
                  }}
                >
                  +
                </button>
              </div>

              <div
                className={`chat-stream${m.showTimestamps ? " show-timestamps" : ""}`}
                onTouchStart={(e) => {
                  m.pressStartRef.current = { x: e.touches[0].clientX, y: e.touches[0].clientY };
                }}
                onTouchMove={(e) => {
                  if (m.pressStartRef.current && m.pressStartRef.current.x - e.touches[0].clientX > 28) {
                    m.setShowTimestamps(true);
                  }
                }}
                onTouchEnd={() => m.setShowTimestamps(false)}
              >
                {m.activeThread.messages.map((msg) => {
                    return (
                      <div key={msg.id} className={`chat-msg ${msg.role === "user" ? "is-user" : "is-ai"}`}>
                        {msg.quote ? <span className="chat-read-receipt">↩ {msg.quote}</span> : null}
                        {msg.attachments?.length ? (
                          <div className="chat-attach-strip" style={{ padding: 0, marginBottom: 4 }}>
                            {msg.attachments.map((att, ai) => (
                              <span key={ai} className="chat-quote-pill">
                                <span className={`card-compact-dot is-${att.kind}`} aria-hidden="true" />
                                <span>{att.title}</span>
                              </span>
                            ))}
                          </div>
                        ) : null}
                        <div
                          className="chat-bubble"
                          onContextMenu={(e) => {
                            e.preventDefault();
                            m.setMsgCtx(msg);
                          }}
                        >
                          {msg.text}
                          {msg.reactions?.length ? (
                            <span className="chat-reaction-badge">{msg.reactions.join("")}</span>
                          ) : null}
                          <span className="chat-msg-time-rail">{msg.time}</span>
                        </div>
                      </div>
                    );
                  })}
              </div>

              {m.pendingQuotes.length > 0 || m.replyTarget ? (
                <div className="chat-attach-strip">
                  {m.replyTarget && <span className="chat-quote-pill">
                    <span>回复「{m.replyTarget.text.slice(0, 16)}」</span>
                    <button type="button" aria-label="取消回复" onClick={() => m.setReplyTarget(null)}>×</button>
                  </span>}
                  {m.pendingQuotes.map((q, idx) => (
                    <span key={q.title} className="chat-quote-pill">
                      <span className={`card-compact-dot is-${q.kind}`} aria-hidden="true" />
                      <span>{q.title}</span>
                      <button
                        type="button"
                        aria-label="移除引用"
                        onClick={() => m.setPendingQuotes((prev) => prev.filter((_, i) => i !== idx))}
                      >
                        ×
                      </button>
                    </span>
                  ))}
                </div>
              ) : null}

              <div className="chat-composer-wrap">
              <button type="button" className="btn-ghost book-return" aria-label="返回上一页" onClick={closeBook}>返回</button>
              <div className="chat-composer-pill">
                <textarea
                  className="chat-input-area"
                  aria-label="对话草稿"
                  aria-describedby="book-local"
                  rows={m.chatInput.split("\n", 4).length}
                  placeholder={
                    m.replyTarget
                      ? "回复"
                      : m.pendingQuotes.length > 0
                        ? `聊聊「${m.pendingQuotes[0].title}」…`
                        : "写点什么…"
                  }
                  value={m.chatInput}
                  onChange={(e) => m.setChatInput(e.currentTarget.value)}
                  onKeyDown={(e) => {
                    if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing && e.keyCode !== 229) {
                      e.preventDefault();
                      m.sendChatMessage();
                    }
                  }}
                />
                {canTransfer && <button type="button" className="book-transfer" onClick={transfer}>
                  带到工作台
                </button>}
                <button
                  type="button"
                  aria-describedby="book-local"
                  className="chat-action-btn is-send"
                  aria-label="发送"
                  onClick={() => m.sendChatMessage()}
                >
                  ↑
                </button>
              </div>
              </div>
            </div>

            {/* Page 2: 脉络 */}
            {!m.personalSpace && <div className="book-page" style={{ padding: 20 }}>
              <div className="view-panel is-active">
                {m.deliverables.map((d) => (
                  <article key={d.id} className="card is-collapsed">
                    <div className="card-compact-row">
                      <span className="card-compact-title">{d.title}</span>
                    </div>
                  </article>
                ))}
              </div>
            </div>}
          </div>
        </section>
      ) : null}

    </>
  );
}
