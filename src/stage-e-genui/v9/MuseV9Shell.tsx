// V9 界面规范：改动前先读 src/stage-e-genui/v9/UI_PRINCIPLES.md
import { useMuseV9State } from "./useMuseV9State";
import type { MuseV9Model } from "./shellModel";
import type { MuseV9ShellProps } from "./shellProps";
import { ShellChrome } from "./ShellChrome";
import { SpaceViews } from "./SpaceViews";
import { DetailSheet } from "./DetailSheet";
import { ProjectShelfSheet } from "./ProjectShelfSheet";
import { AiBook } from "./AiBook";
import { ContextMenus } from "./ContextMenus";
import "./styles/prototype-v9.css";
import "./styles/wishes.css";
import "./styles/organization.css";
import { OrganizationBook } from "./OrganizationBook";
import { OrganizationPanel } from "./OrganizationPanel";
import "./styles/addedSurfaces.css";

export type { MuseV9ShellProps } from "./shellProps";

export function MuseV9Shell(props: MuseV9ShellProps) {
  const { onExitV9, onConnect, onDisconnect } = props;
  const state = useMuseV9State(props);
  const isMainInert = (state.mode !== "idle" && !(state.split && state.mode === "ai_book")) || Boolean(state.cardCtx);
  const m: MuseV9Model = { ...state, onExitV9, onConnect, onDisconnect, isMainInert };

  return (
    <div
      className="mv9-app"
      data-editing="false"
      data-mode={state.mode}
      data-theme={state.prefs.theme}
      data-density={state.prefs.density}
      data-space={state.space}
      data-split={m.split ? "true" : undefined}
    >
      <ShellChrome m={m} />
      <SpaceViews m={m} />
      <DetailSheet m={m} />
      {m.activeShelf && <ProjectShelfSheet m={m} client={m.activeShelf} />}
      {m.org.enabled ? (m.profileReturn || m.mode === "ai_book" || (m.split && m.mode === "idle")) && <OrganizationBook m={m} />
        : m.registeredBook ? m.mode === "ai_book" &&
          <section className="ai-book org-book" aria-label="对话空间">
            <div className="room-paper"><p role="status" className="org-hint">{m.org.error || "正在核对对话权限，暂时隐藏私人内容。"}</p>
              {m.org.recovery==="failed" ?
                <button type="button" className="org-link" onClick={m.org.retryRecovery}>重试恢复草稿</button> :
                <button type="button" className="org-link" onClick={m.org.refreshNow}>重新核对</button>}
              <button type="button" className="org-link" onClick={() => m.setMode("idle")}>返回</button></div>
          </section>
        : <AiBook m={m} />}
      {m.split && m.org.enabled && <div ref={m.setCrewSlot} className="crew-slot"/>}
      <ContextMenus m={m} />
      {m.org.enabled && m.org.panel && <OrganizationPanel m={m} />}
    </div>
  );
}
