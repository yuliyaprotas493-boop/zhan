import { WishComposer } from "./Wishes";
import { MemberDirectory } from "./MemberDirectory";
import { DeskTools } from "./DeskTools";
import { useEffect, useEffectEvent, useLayoutEffect, useRef, useState } from "react";
import type { MuseV9Model } from "./shellModel";
import type { V9Density, V9Space, V9Theme } from "./types";
import { SPACE_LABELS } from "./shellLabels";
import { defaultV9Prefs } from "./storage";

export function ShellChrome({ m }: { m: MuseV9Model }) {
  const [findCopies, setFindCopies] = useState(false);
  const [compare, setCompare] = useState(false);
  const [exploring, setExploring] = useState(false);
  const wheel = useRef<HTMLDivElement>(null);
  const opener = useRef<HTMLButtonElement>(null);
  const wasOpen = useRef(false);
  useLayoutEffect(() => {
    if (m.mode === "wheel") {
      wasOpen.current = true;
      wheel.current?.querySelector<HTMLButtonElement>('[aria-current="page"]')?.focus({preventScroll:true});
    } else if (wasOpen.current) {
      if (document.activeElement === document.body) opener.current?.focus({preventScroll:true});
      wasOpen.current = false;
    }
  }, [m.mode]);
  const choose = (copies: boolean) => {
    setFindCopies(copies);
    if (m.quickText === m.approved || m.quickText === m.duplicateObjective) {
      m.setQuickText((copies ? m.duplicateObjective : m.approved) ?? "");
    }
  };
  const search = useRef<HTMLInputElement>(null);
  const focusSearch = useRef(false);
  const onShortcut = useEffectEvent((event: KeyboardEvent) => {
    if (event.key !== "/" || event.defaultPrevented || event.isComposing || event.keyCode === 229 ||
        event.altKey || event.ctrlKey || event.metaKey || event.shiftKey || event.repeat ||
        m.isMainInert || m.msgCtx) return;
    const target = event.target;
    if (!(target instanceof HTMLElement) || target.isContentEditable ||
        target.closest('input, textarea, select, [role="textbox"], [role="searchbox"], [role="combobox"]') ||
        (target !== document.body && !m.menuButton.current?.closest(".mv9-app")?.contains(target))) return;
    event.preventDefault();
    focusSearch.current = true;
    m.openDockMenu();
  });
  useEffect(() => {
    window.addEventListener("keydown", onShortcut);
    return () => window.removeEventListener("keydown", onShortcut);
  }, []);
  useLayoutEffect(() => {
    if (focusSearch.current && m.mode === "drawer") search.current?.focus({preventScroll:true});
    focusSearch.current = false;
  }, [m.mode]);
  const [connectKey, setConnectKey] = useState("");
  const onlyIdeas = m.space === "decisions" && m.discussions && m.decisions.length === 0 && !m.waitingForOwner &&
    !m.org.attention?.partial && !m.personalSpace;
  return (
    <>
      <header className="app-header" aria-hidden={m.isMainInert || undefined}>
        <div className="header-left">
          <h1 className="header-title">{m.organization && m.members ? "我的组织" : onlyIdeas ? "全部想法" : SPACE_LABELS[m.space]}</h1>
          <span className="header-sub">
            {m.organization && m.members ? m.personalSpace ? "个人空间" : m.projectShelf?.mode === "project" ? m.projectShelf.title : "当前项目"
              : onlyIdeas ? m.mode !== "idle" || m.topics.error ? "" : m.topics.loading ? "正在读取" : `${m.topics.items.length} 条`
              : m.space === "decisions"
              ? m.personalSpace && (!m.org.attention || m.topics.loading) ? "正在核对" :
                m.org.attention?.partial || m.topics.error ? m.pendingCount ? `已核对 ${m.pendingCount} 项待定` : "部分未核对" : `${m.pendingCount} 项待定`
              : m.space === "tasks"
                ? m.personalSpace ? (m.org.todoCount ? "对话 · "+m.org.todoCount+" 项待办" : "")
                  : m.org.todoCount ? [m.tasks.length ? m.tasks.length+" 张工单" : "", m.org.todoCount+" 项待办"].filter(Boolean).join(" · ") : `${m.tasks.length} 项`
                : m.personalSpace ? "" : `${m.deliverables.length} 项`}
          </span>
        </div>
      </header>

      {/* Bottom dock: direct children so the left trigger can rise above the scrim */}
      {m.mode === "idle" || m.mode === "wheel" || (m.split && m.mode === "ai_book") ? (
        <>
          <button
            type="button"
            className="dock-item dock-left"
            ref={opener}
            aria-label="打开快捷轮盘"
            aria-expanded={m.mode === "wheel"}
            onClick={() => m.setMode(m.mode === "wheel" ? "idle" : "wheel")}
          >
            <span className="dock-left-icon">
              {m.mode === "wheel" ? (
                <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.2" strokeLinecap="round"><path d="M6 6l12 12" /><path d="M18 6L6 18" /></svg>
              ) : (
                <svg width="21" height="21" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.1" strokeLinecap="round" strokeLinejoin="round">
                  <circle cx="12" cy="12" r="8" /><circle cx="12" cy="12" r="2.2" fill="currentColor" stroke="none" />
                </svg>
              )}
            </span>
            <span className="dock-left-badge" aria-hidden="true" />
          </button>
          <button type="button" className="dock-item dock-center" aria-label="记一件事" onClick={() => m.setMode("input")}>
            <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.1" strokeLinecap="round" strokeLinejoin="round"><path d="M12 5v14" /><path d="M5 12h14" /></svg>
            <span>记一件事…</span>
          </button>
          <button
            type="button"
            className="dock-item dock-right"
            aria-label="菜单与对话"
            ref={m.menuButton}
            onClick={m.openDockMenu}
            onContextMenu={(e) => {
              e.preventDefault();
              m.enterAiBook(m.space);
            }}
          >
            <svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round"><path d="M4 7h16" /><path d="M4 12h12" /><path d="M4 17h16" /></svg>
          </button>
        </>
      ) : null}

      {/* Bottom-left 1/4 circle wheel */}
      {m.mode === "wheel" ? (
        <>
          <div className="scrim" onClick={() => m.setMode("idle")} />
          <div className="wheel-layer" ref={wheel} role="dialog" aria-modal="true" aria-label="快捷导航轮盘"
            onKeyDown={e => {
              if (e.defaultPrevented || e.nativeEvent.isComposing || e.altKey || e.metaKey || e.ctrlKey || e.shiftKey ||
                  (e.key !== "ArrowLeft" && e.key !== "ArrowRight")) return;
              const items = Array.from(e.currentTarget.querySelectorAll<HTMLButtonElement>("button:not(:disabled)"));
              const i = items.findIndex(el => el === e.target);
              if (i < 0) return;
              e.preventDefault();
              items[(i + (e.key === "ArrowRight" ? 1 : -1) + items.length) % items.length].focus({preventScroll:true});
            }}>
            <div className="wheel-arc" />
            {([
              ["decisions", 0],
              ["tasks", 1],
              ["deliverables", 2],
              ["global", 3],
            ] as [V9Space, number][]).map(([sKey, idx]) => (
              <button
                key={sKey}
                type="button"
                className={`wheel-node${m.space === sKey ? " is-current" : ""}`}
                data-idx={idx}
                aria-current={m.space === sKey ? "page" : undefined}
                onClick={() => {
                  m.setSurface("home");
                  m.setTaskMode("清单");
                  m.setSpace(sKey);
                  m.setExpandedId(null);
                  m.setMode("idle");
                }}
              >
                {sKey === "decisions" ? (
                  <svg width="17" height="17" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round"><path d="M12 3v18" /><path d="m5 8 7-5 7 5" /><path d="M4 14l3-6 3 6a3 3 0 0 1-6 0Z" /><path d="M14 14l3-6 3 6a3 3 0 0 1-6 0Z" /></svg>
                ) : sKey === "tasks" ? (
                  <svg width="17" height="17" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round"><rect x="4" y="4" width="16" height="16" rx="4" /><path d="m9 12 2 2 4-4" /></svg>
                ) : sKey === "deliverables" ? (
                  <svg width="17" height="17" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round"><path d="M14 3H7a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h10a2 2 0 0 0 2-2V8Z" /><path d="M14 3v5h5" /><path d="M9 13h6" /><path d="M9 17h4" /></svg>
                ) : (
                  <svg width="17" height="17" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round"><circle cx="12" cy="12" r="9" /><path d="M3 12h18" /><path d="M12 3a14 14 0 0 1 0 18" /><path d="M12 3a14 14 0 0 0 0 18" /></svg>
                )}
                <span>{SPACE_LABELS[sKey]}</span>
              </button>
            ))}
          </div>
        </>
      ) : null}

      {/* Quick Input Sheet */}
      {m.mode === "input" && (m.personalSpace || m.development || m.discussions || m.handoverObjective || m.costScope) ? <WishComposer m={m} /> : m.mode === "input" ? (
        <>
        <div className="scrim" onClick={() => m.setMode("idle")} />
          <form
            className="input-sheet"
            onClick={(e) => e.stopPropagation()}
            onSubmit={(e) => {
              e.preventDefault();
              if (m.inventorySize && /^(我)?(还)?(不知道|不确定|没想好|不清楚|先看看|能做什么|该怎么办)/.test(m.quickText.trim())) {
                setExploring(true);
                return;
              }
              setExploring(false);
              m.submitQuickInput();
            }}
          >
            {m.duplicateObjective && <div className="card-actions" role="group" aria-label="先了解用途">
              <button type="button" className={"btn-touch " + (!findCopies ? "btn-primary" : "btn-ghost")}
                aria-pressed={!findCopies} onClick={() => choose(false)}>以后对比变化</button>
              <button type="button" className={"btn-touch " + (findCopies ? "btn-primary" : "btn-ghost")}
                aria-pressed={findCopies} onClick={() => choose(true)}>现在找重复</button>
            </div>}
            {m.approved && <p className="card-desc">本项目已授权「{findCopies && m.duplicateObjective || m.approved}」</p>}
            {Boolean(m.inventorySize) && <>
              {exploring && <p role="status" className="card-desc">还没有开始。你可以先了解用途，也可以暂时不做。</p>}
              {findCopies && m.duplicateObjective ? <p className="card-desc">即使文件名不同，只要内容完全一样，就会列在同一组。只给你清单，不会删除任何文件。</p> : <>
              <p className="card-desc">以后对照这份清单，就能知道内容是否变过。它不能恢复丢失的文件。</p>
              <details onToggle={e => setCompare(e.currentTarget.open)}>
                <summary className="card-desc" style={{cursor: "pointer"}}>试试看，不动我的文件</summary>
                {compare && <ChangeExample />}
              </details></>}
              <button type="button" className="btn-touch btn-ghost" onClick={() => {
                m.setQuickText((findCopies && m.duplicateObjective) || m.approved || ""); setExploring(false);
              }}>填入这个目标</button>
            </>}
            <input
              type="text"
              autoFocus
              className="drawer-search"
              placeholder={(findCopies && m.duplicateObjective) || m.approved || "例如：明天下午 复核合同"}
              value={m.quickText}
              onChange={(e) => { setExploring(false); m.setQuickText(e.currentTarget.value); }}
            />
            <div className="card-actions" style={{ marginTop: 12 }}>
              <button type="button" className="btn-touch btn-ghost" onClick={() => m.setMode("idle")}>
                取消
              </button>
              <button type="submit" className="btn-touch btn-primary">
                {m.inventorySize && (m.quickText === m.approved || m.quickText === m.duplicateObjective) ? "开始办理" : "记下"}
              </button>
            </div>
          </form>
        </>
      ) : null}

      {/* Utility Drawer */}
      {m.mode === "drawer" ? (
        <div className="scrim" onClick={() => m.setMode(m.profileReturn ? "ai_book" : "idle")}>
          <aside className="drawer" onClick={(e) => e.stopPropagation()} aria-label="工具抽屉">
            {m.memberFocus !== null && m.members && m.adapted.isLiveBackend ?
              <MemberDirectory desk={m} initialId={m.memberFocus || undefined} client={m.members} lastRead={m.lastRead} back={() => m.setMemberFocus(null)}
                bots={m.org.bots} message={m.org.enabled ? id => {m.org.open(id);m.enterAiBook(m.space);} : undefined}
                open={gid => {
                  m.setSpace("tasks");
                  m.setSheetTarget({kind: "task", id: "live-ws-" + gid});
                  m.setMode("sheet");
                  void m.openGoal(gid);
                }} /> : <>
            <DeskTools m={m} search={search}/>
            <div className="v9-drawer-prefs" style={{ marginTop: "auto" }}>
              <div className="v9-pref-row">
              <span className="v9-pref-label">主题</span>
              <div className="v9-pref-pills v9-themes" role="group" aria-label="主题">
                {([[undefined, "跟随系统"], ["light", "浅色"], ["dark", "深色"], ["paper", "暖纸"]] as [V9Theme | undefined, string][]).map(([val, lbl]) => (
                  <button
                    key={val ?? "system"}
                    type="button"
                    aria-pressed={(m.prefs.followsSystem ? undefined : m.prefs.theme) === val}
                    className="v9-pref-btn"
                    onClick={() => m.setPrefs((p) => ({ ...p, theme: val }))}
                  >
                    {lbl}
                  </button>
                ))}
              </div>
              </div>
              <div className="v9-pref-row">
              <span className="v9-pref-label">密度</span>
              <div className="v9-pref-pills">
                {([["comfortable", "舒展"], ["compact", "紧凑"]] as [V9Density, string][]).map(([val, lbl]) => (
                  <button
                    key={val}
                    type="button"
                    aria-pressed={m.prefs.density === val}
                    className={`v9-pref-btn${m.prefs.density === val ? " is-active" : ""}`}
                    onClick={() => m.setPrefs((p) => ({ ...p, density: val }))}
                  >
                    {lbl}
                  </button>
                ))}
              </div>
              </div>
              </div>
              <div className="drawer-footer">
              <button
                type="button"
                className="v9-drawer-reset"
                onClick={() => {
                  m.setPrefs(defaultV9Prefs());
                  m.showToast("已重置外观偏好");
                }}
              >
                重置布局
              </button>
              {m.adapted.isLiveBackend ? (
                m.onDisconnect ? (
                  <button type="button" className="btn-touch btn-ghost" onClick={() => { void m.onDisconnect?.(); m.setMode("idle"); }}>
                    断开连接
                  </button>
                ) : null
              ) : m.onConnect ? (
                <form
                  onSubmit={(e) => {
                    e.preventDefault();
                    const key = connectKey.trim();
                    setConnectKey("");
                    if (key) void m.onConnect?.(key);
                  }}
                >
                  {m.connectionNote && <p role="alert" className="card-desc">{m.connectionNote}</p>}
                  <input
                    type="password"
                    autoComplete="off"
                    className="drawer-search"
                    placeholder="输入连接密钥"
                    value={connectKey}
                    onChange={(e) => setConnectKey(e.currentTarget.value)}
                  />
                  <button type="submit" className="btn-touch btn-ghost">连接</button>
                </form>
              ) : null}
              {m.onExitV9 ? (
                <button type="button" className="btn-touch btn-ghost" onClick={m.onExitV9}>
                  标准视图
                </button>
              ) : null}
              </div>
            </>}
          </aside>
        </div>
      ) : null}

    </>
  );
}

function ChangeExample() {
  const [edited, setEdited] = useState(false);
  const original = "周一见";
  const current = edited ? "周二见" : original;
  return <div>
    <p className="card-desc">示例文件「日程」原文是“周一见”。</p>
    <p role="status" className="card-desc">现在是“{current}”。对比结果为{current === original ? "内容一致" : "内容已改变"}。</p>
    <button className="btn-touch btn-ghost" type="button" onClick={() => setEdited(!edited)}>
      {edited ? "还原示例" : "把示例改成周二见"}
    </button>
  </div>;
}
