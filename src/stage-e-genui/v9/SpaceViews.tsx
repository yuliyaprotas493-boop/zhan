import type { MuseV9Model } from "./shellModel";
import { WishList } from "./Wishes";
import { VersionSourceLine } from "./ProjectVersion";
import { months, yuan } from "../costs";
import { DecisionBody } from "./DecisionBody";
import { TaskNavigator } from "./TaskNavigator";
import { DeliveryLog } from "./OrganizationPanel";
import { LocalOrders } from "./LocalGoals";
import { PersonalJobs } from "./PersonalJobs";
import { ChannelDesk } from "./ChannelDesk.tsx";
import { ExternalIntake } from "./ExternalIntake.tsx";
import { OwnerInbox } from "./OwnerInbox";
import { OrcaEvidence } from "./OrcaEvidence";
import { deliveryStages, progressLine } from "./orderProgress";
import { OrganizationHome, PersonalReplyQueue } from "./OrganizationHome";
import { TodoLink } from "./RoomTodos";
import { RoutineIndex } from "./MemberRoutines";

export function SpaceViews({ m }: { m: MuseV9Model }) {
  const returnToTasks = () => {
    m.setSpace("tasks");
    m.setExpandedId(null);
  };
  const stages = m.view && deliveryStages(m.view);
  const project = m.projectShelf?.mode === "project" ? m.projectShelf : undefined;
  const deliveryHint = m.development?.commissioned
    ? m.development.localText
      ? <p className="card-desc">保持本机应用运行即可关页。重开原工程可接着办理。请在下载后核对含义和版式，签收由你决定。</p>
      : <p className="card-desc">双击任务看进度。收到签署的修改后，还需独立审查和交付核验。你可以下载对照，再决定是否签收。</p>
    : m.reviewObjective
    ? <p className="card-desc">仅限这次演练。独审员事先指定了核对范围，签名通过后自动交付。独审员离线或授权到期会停在待审。</p>
    : <p className="card-desc">双击任务看进度。独立审查和核验通过后，从左下角轮盘打开“成果”查看。</p>;
  return (

      <main className="view-scroll" ref={m.scrollRef} aria-hidden={m.isMainInert || undefined} inert={!!m.intakePicker || !!m.activeShelf}>
        {m.space === "decisions" ? (
          <>
            {!m.adapted.isLiveBackend && m.onConnect ? (
              <article className="card">
                <h3 className="card-title">想办件事，还没想好怎么做？</h3>
                <p className="card-desc" role={m.connectionNote ? "status" : undefined}>
                  {m.connectionNote || "先用连接密钥打开本机工作台，看看能做什么。连接不会启动任务。"}
                </p>
                <button className="btn-touch btn-primary" type="button" onClick={() => m.setMode("drawer")}>连接本机工作台</button>
              </article>
            ) : !m.decisions.length && m.discussions ? null : <div className="section-meta">
              <span>轻点展开 · 双击全屏 · 长按引用</span>
              <span className="v9-deck-pager-pos">
                {m.decisions.length ? m.frontIdx + 1 : 0} / {m.decisions.length}
              </span>
            </div>}
            {m.personalSpace && m.org.enabled ? <OwnerInbox m={m}/> : <WishList m={m}/>}
            <div id="v9GridDecisions" data-space="decisions" data-layout="flow" className={`v9-space-grid${m.decisions.length > 1 ? " is-deck-active" : ""}`}>
              {m.orderedDecisions.map((dec, idx) => {
                const isFront = idx === 0;
                const role = isFront ? "front" : idx === 1 ? "peek-1" : "peek-2";
                const isExpanded = isFront && m.expandedId === dec.id;
                const isBlooming = m.bloomId === dec.id;
                return (
                  <article
                    key={dec.id}
                    data-card-id={dec.id}
                    data-deck-role={m.decisions.length > 1 ? role : undefined}
                    className={`card${isExpanded ? "" : " is-collapsed"}${isBlooming ? " is-blooming" : ""}`}
                    onClick={() => {
                      if (!isFront) {
                        m.setDeckFrontId(dec.id);
                        m.setExpandedId(null);
                      } else {
                        m.handleCardTap("decision", dec.id);
                      }
                    }}
                    onTouchStart={(e) =>
                      m.startCardLongPress(e, {
                        kind: "decision",
                        id: dec.id,
                        title: dec.title,
                        sub: dec.summary,
                        inSheet: false,
                      })
                    }
                    onTouchMove={m.moveCardLongPress}
                    onTouchEnd={m.cancelPress}
                    onTouchCancel={m.cancelPress}
                    onContextMenu={(e) => {
                      e.preventDefault();
                      m.setCardCtx({
                        kind: "decision",
                        id: dec.id,
                        title: dec.title,
                        sub: dec.summary,
                        inSheet: false,
                      });
                    }}
                  >
                    {isExpanded ? (
                      <DecisionBody m={m} dec={dec} inSheet={false} />
                    ) : (
                      <div className="card-compact-row">
                        <div className="card-compact-left">
                          <span className="card-compact-dot is-decision" aria-hidden="true" />
                          <span className="card-compact-title">{dec.title}</span>
                        </div>
                      </div>
                    )}
                  </article>
                );
              })}
            </div>
          </>
        ) : null}

        {m.space === "tasks" ? (
          <div className="view-panel is-active">
            {m.personalSpace && m.org.enabled && m.taskMode==="队列" && <DeliveryLog m={m} initial/>}
            {m.personalSpace && m.org.enabled && m.taskMode==="清单" && <LocalOrders key={m.submittedOrder} m={m}/>}
            <PersonalJobs m={m}/>
            {m.taskMode==="清单" && <PersonalReplyQueue m={m}/>}
            {(!m.personalSpace || m.taskMode==="清单") && <TodoLink m={m}/>}
            {m.personalSpace && m.org.enabled && m.taskMode==="清单" && <RoutineIndex m={m}/>}
            {m.personalSpace && m.org.enabled && m.taskMode==="清单" && <ExternalIntake m={m}/>}
            {m.personalSpace && m.members && m.org.enabled && <ChannelDesk owner={m} attention={m.org.attention} client={m.members} mode={m.taskMode} changed={m.org.refreshNow}
              picker={{read:m.org.snapshots,changed:m.org.refreshNow}}/>}
            {project?.basedOn && <article className="card" style={{overflowWrap:"anywhere"}}>
              <h3 className="card-title"><bdi>{project.title}</bdi></h3>
              <VersionSourceLine client={project} />
              {!m.tasks.length && <p className="card-desc">新工程单独授权 1 张工单。写下新的修订要求，点「交给绽」才会交办。</p>}
            </article>}
            {m.approved && <div className="section-meta">{m.tasks.length ? "双击任务查看独审进度与交付" : "从你想解决的问题开始"}</div>}
            {!m.personalSpace && (m.discussions || m.development) && !m.tasks.length && !m.topics.items.length && <article className="card wish-welcome">
              <h3 className="card-title">你想办成什么？</h3>
              <p className="card-desc">{m.development?.commissioned
                ? m.development.localText
                  ? "写一句「把“原词”改成“新词”」，或从个人空间选择已有原话。程序会在开项副本上替换所有匹配，由另一程序逐字核对。"
                  : "可以提交这个项目的维护需求。说说哪里不方便、希望怎样改。受托工程作者负责修改副本，原项目保持不变。"
                : m.development ? "说说你使用这个项目时遇到的问题，或希望多一个什么功能。绽会在本机副本中试改，独审后交给你决定。" : "比如，周末想读书又想出门，怎么安排？先比较几种做法，记下你的选择。下次在右下角菜单搜几个字，就能接着想。"}</p>
              {m.development && !m.trialNoSigner && deliveryHint}
              <button type="button" className="btn-primary" onClick={() => m.setMode("input")}>说说我的想法</button>
              {m.personalIntake && m.mode === "idle" && <div className="wish-actions">
                <button type="button" className="btn-ghost" onClick={m.choosePersonal}>从个人空间选择</button>
              </div>}
            </article>}
            {(!m.personalSpace || m.taskMode==="清单") && <WishList m={m} recent />}
            {m.approved && m.remainingObjectives?.length === 0 && !m.development &&
              <p className="section-meta">这批材料已安排。换材料或重新办理，请用新的数据目录另开演练。</p>}
            {m.costScope && m.inventorySize && !m.tasks.length && <article className="card">
              <h3 className="card-title">这几种方案，哪种更省钱？</h3>
              <p className="card-desc">有 {m.inventorySize - 1} 份报价，总预算 {yuan(m.costScope.budgetFen)}。
                比较的是使用 {months(m.costScope.minMonths, m.costScope.maxMonths)} 的总成本，看看不同期限哪种方案最省钱。不会下单。</p>
              {m.trialNoSigner ? <p className="card-desc trial-note">本次演练没有独立签署人，核对后会停在待审。双击任务可看进度，无法生成比较报告。</p> : deliveryHint}
              <button type="button" className="btn-touch btn-ghost" onClick={() => {
                if (!m.quickText.trim()) m.setQuickText(m.approved ?? "");
                m.setMode("input");
              }}>看看怎么比</button>
            </article>}
            {Boolean(m.inventorySize) && !m.costScope && !m.tasks.length && <article className="card">
              <h3 className="card-title">{m.reviewObjective || (m.duplicateObjective ? "这些文件，想先弄清什么？" : "想知道文件以后有没有被改过？")}</h3>
              <p className="card-desc">{m.reviewObjective ? `本轮只读核对 ${m.inventorySize} 份文件。不会删除或发送原件。` : m.handoverObjective ? `通过独立审查后，才能帮你从 ${m.inventorySize} 份文件里找出重复项、生成校验清单。只在本机核对，不删除，也不发送。`
                : m.duplicateObjective ? `这 ${m.inventorySize} 份文件可以查重，也能留一份清单供以后对比。先看看用途，不会改动原件。` : `可以先给这 ${m.inventorySize} 份文件留个底，以后对比就能发现变化。原文件会保持不变。`}</p>
              {m.trialNoSigner ? <p className="card-desc trial-note">本次演练没有独立审查员，逐份核对后就会停下。双击任务能看进度，不能下载结果。</p> : deliveryHint}
              <button type="button" className="btn-touch btn-ghost" onClick={() => m.setMode("input")}>{m.discussions ? "查看文件核对选项" : "先看看能做什么"}</button>
              {m.trialNoSigner && <details className="wish-more">
                <summary>想比较报价或改软件？</summary>
                {m.discussions && <p className="card-desc">点「记一件事」里的「用表格试算费用」，就能粘贴报价或打开 CSV，直接看哪种更省。试算只留在这一页。</p>}
                <p className="card-desc">要正式核对报价并送独审，需另开报价演练。改软件需另开研发项目，指定本机模型或受托工程作者，并安排独立审查。</p>
              </details>}
            </article>}
            {m.view?.projectDelivery?.automatic && <div className={"section-meta order-progress" + (m.view.projectDelivery.trialNoSigner ? " trial-note" : "")} role="status">
              {m.tasks.length > 1 && (!m.view.development || m.view.development.commissioned) && <span>当前查看　<bdi>{m.view.text}</bdi></span>}
              <span>{progressLine(m.view)}</span>
              {stages && <strong>{stages.label}</strong>}
            </div>}
            {(m.view?.development || m.view?.projectDelivery?.work) && !m.view.projectDelivery?.verified &&
              <button type="button" className="btn-touch btn-ghost" onClick={() => {
                m.setSheetTarget({kind: "task", id: "live-ws-" + m.view!.id});
                m.setMode("sheet");
              }}>{m.view.development ? "查看分工与进度" : "查看办理进度"}</button>}
            {m.view?.projectDelivery?.automatic && m.view.projectDelivery.verified && !m.view.projectDelivery.accepted &&
              <button type="button" className="btn-touch btn-primary" onClick={() => {
                m.setSheetTarget({kind: "task", id: "live-ws-" + m.view!.id});
                m.setMode("sheet");
              }}>查看交付</button>}
            <TaskNavigator m={m} />
          </div>
        ) : null}

        {m.space === "global" && m.members && m.adapted.isLiveBackend ? (
          <OrganizationHome m={m} />
        ) : m.space === "global" && !m.deliverables.length ? (
          <div className="view-panel is-active global-empty">
            <p className="card-title">这里还没有可查看的成果</p>
            <button type="button" className="btn-touch btn-ghost" onClick={returnToTasks}>回到任务</button>
          </div>
        ) : m.space === "deliverables" || m.space === "global" ? (
          <div className="view-panel is-active">
            {m.personalSpace && m.org.enabled && m.space==="deliverables" && <LocalOrders m={m}/>}
            {m.personalSpace && m.space==="deliverables" && <OrcaEvidence read={m.org.evidence}/>}
            {m.personalSpace && !m.deliverables.length && <section className="empty-project-results">
              <h3 className="card-title">本空间还没有工程成果</h3>
              <p className="card-desc">聊天和保存想法不会自动启动工程。已有旧版目标的，可在上方核对授权导出的副本。</p>
              <button type="button" className="btn-touch btn-ghost" onClick={() => {
                m.setSpace("decisions");
                m.setExpandedId(null);
              }}>回到全部想法</button>
            </section>}
            {m.space === "deliverables" && m.adapted.isLiveBackend && (m.approved || m.development) &&
              (!m.deliverables.length ? <article className="card">
                <h3 className="card-title">当前没有可查看的成果</h3>
                <p className="card-desc">{m.trialNoSigner
                  ? "本次演练没有独立审查员，核对后会停在待审。要拿到报告，请在新建演练时指定审查员。"
                  : "独立审查和交付核验都通过后，才能查看成果。"}
                  {m.tasks.length > 0 && "回到任务，双击想看的那一项就能查看进度。"}</p>
                {m.discussions && <button type="button" className="btn-touch btn-ghost" onClick={() => {
                  m.setSpace("decisions");
                  m.setExpandedId(null);
                }}>查看全部想法</button>}
                <button type="button" className="btn-touch btn-ghost" onClick={returnToTasks}>回到任务</button>
              </article> : <div className="section-meta">双击成果查看详情</div>)}
            {m.deliverables.map((del) => {
              const isExpanded = m.expandedId === del.id;
              return (
                <article
                  key={del.id}
                  data-card-id={del.id}
                  className={`card${isExpanded ? "" : " is-collapsed"}${m.bloomId === del.id ? " is-blooming" : ""}`}
                  onClick={() => m.handleCardTap("deliverable", del.id)}
                  onTouchStart={(e) =>
                    m.startCardLongPress(e, { kind: "deliverable", id: del.id, title: del.title, sub: del.summary, inSheet: false })
                  }
                  onTouchMove={m.moveCardLongPress}
                  onTouchEnd={m.cancelPress}
                  onTouchCancel={m.cancelPress}
                  onContextMenu={(e) => {
                    e.preventDefault();
                    m.setCardCtx({ kind: "deliverable", id: del.id, title: del.title, sub: del.summary, inSheet: false });
                  }}
                >
                  {isExpanded ? (
                    <>
                      <div className="card-head">
                        <div>
                          <h3 className="card-title">{del.title}</h3>
                          {del.summary ? <p className="card-desc">{del.summary}</p> : null}
                        </div>
                      </div>
                    </>
                  ) : (
                    <div className="card-compact-row">
                      <div className="card-compact-left">
                        <span className="card-compact-dot is-deliverable" aria-hidden="true" />
                        <span className="card-compact-title">{del.title}</span>
                      </div>
                    </div>
                  )}
                </article>
              );
            })}
          </div>
        ) : null}
      </main>

  );
}
