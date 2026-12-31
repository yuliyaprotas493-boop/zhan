import { useEffect, useLayoutEffect, useRef, useState } from "react";
import { localTextProject, ProjectInputError, type CommissionOffer, type EngineeringOffer, type ProjectPreview, type ProjectShelf, type PublicPerson,
  type ShelfItems, type VersionOffer } from "../projectShelf";
import { CommissionChoices, CommissionPlan, commissionPreview, engineeringOffer, firstTextOffer, type Choices } from "./ProjectCommission";
import { sameVersion, VersionName } from "./ProjectVersion";
import { commissionedCost } from "../development";
import type { MuseV9Model } from "./shellModel";
import { ProjectForm } from "./ProjectForm";
import { ProjectRows, ReturnWithWork } from "./ProjectWatch";
import "./styles/projectShelf.css";

type Switching = { kind: "switching"; receive: boolean };

type Page =
  | { kind: "reading" }
  | { kind: "list"; data: ShelfItems }
  | { kind: "new" }
  | { kind: "review"; item: ProjectPreview; creating: boolean }
  | { kind: "version"; title?: string; error?: string }
  | { kind: "versionReview"; item: VersionOffer }
  | { kind: "choices"; data: Choices }
  | { kind: "commission"; item: CommissionOffer }
  | { kind: "newEngineering" | "newText" }
  | { kind: "engineering"; item: EngineeringOffer }
  | { kind: "return" }
  | Switching
  | { kind: "error"; message: string; uncertain: boolean };

function identity(role: string, person: PublicPerson) {
  return <article className="card">
    <h3 className="card-title">{role}　<bdi>{person.member}</bdi></h3>
    <p className="card-desc">家族　<bdi>{person.family}</bdi></p>
    <p className="card-desc">身份编号　<bdi>{person.instance}</bdi></p>
    <p className="card-desc">公钥　<bdi dir="ltr">{person.public_key}</bdi></p>
  </article>;
}

function ProjectReview({ item, creating, original, giving, canReceive }: {
  item: ProjectPreview; creating: boolean; original: boolean; giving?: boolean; canReceive?: boolean;
}) {
  const local = localTextProject(item);
  const source = item.basedOn;
  const engineering = giving && !local;
  const issued = item.orders - item.remaining;
  const [digests, showDigests] = useState(!!source);
  return <>
    <article className="card">
      <h2 className="card-title"><bdi>{item.title}</bdi></h2>
      {source && <>
        <p>来源工程　<bdi>{source.title}</bdi></p>
        <p className="card-desc">已签收原单　<bdi dir="ltr">{source.goal}</bdi></p>
        <p className="card-desc">完整试用副本 SHA-256　<bdi className="project-file-digest" dir="ltr">{source.trialArchiveSha256}</bdi></p>
      </>}
      {engineering ? <>
        <p>{creating ? "确认后新建工程，把以下源码副本保存到本机。" : "沿用已有授权。"}
          工单上限 {item.orders} 张，{!creating && <>当前可用 {item.remaining} 张，</>}新开时占用 1 张工单，剩余 {item.remaining - 1} 张。</p>
        <p>每单最多改 {Math.min(4, item.files.length)} 份源码副本，原件不变。
          {canReceive ? "工程作者须交回修改，独审员须独立交回审查意见。交办和接收都不调用模型。"
            : "工程作者须交回修改，独审员独立审查。交办不会自动调用模型。"}</p>
      </> : giving && creating ? <>
        <p>授权后新建工程，工单上限 {item.orders} 张。首单占用 1 张，剩余 {item.remaining - 1} 张。</p>
        <p>只改以下文件的副本，不覆盖原文件。取消不会新建工程或开单。</p>
      </> : <>
        <p>{giving ? "沿用已有授权。新开时占用 1 张工单，剩余 " + (item.remaining - 1) + " 张。"
        : creating && source ? "以上一版的完整副本开设独立续修工程，单独授权 1 张工单。原工程、签收版和剩余额度保持不变。"
        : creating ? "确认后把以下副本保存到本机工程。原文件不会改变。"
        : "重新打开会沿用原授权，之前交办的工作可能继续。工单额度不会重置。"}</p>
        <p className="card-desc">工单上限 {item.orders} 张，剩余 {item.remaining} 张。每版最多改 {Math.min(4, item.files.length)} 份副本。</p>
      </>}
      {local ? <>
        <p>本机文字修订只按原话逐字替换。每单从初始副本开始，原件只读。交办后，应用运行此工程时会自动施工和复核。</p>
        <p className="card-desc">只检查替换是否准确、其余内容是否保留，不含人工、模型或代码语义审查。全程不联网、不调用模型、不扣费。</p>
      </> : <p className="card-desc">{commissionedCost}</p>}
    </article>
    <article className="card">
      <div className="project-file-heading">
        <h3 className="card-title">{local ? "文字修订范围" : "源码范围"} · {item.files.length} 份</h3>
        <button type="button" aria-expanded={digests} onClick={() => showDigests(!digests)}>
          {digests ? "收起文件摘要" : "查看文件摘要"}
        </button>
      </div>
      {digests && <p className="card-desc">用每份文件的 SHA-256 核对内容是否一致。可选中下方摘要复制。</p>}
      <ul>{item.files.map(file => <li key={file.path}>
        <bdi>{file.path}</bdi><small>{file.size.toLocaleString("zh-CN")} 字节</small>
        {digests && <bdi dir="ltr" className="project-file-digest">{file.sha256}</bdi>}
      </li>)}</ul>
    </article>
    <p className="card-desc">{local
      ? "请核对两个程序各自的长期公开身份和完整公钥。签收和允许复用仍由你决定。"
      : "请对照双方各自提供的公开身份，核对成员、家族和完整公钥。"}</p>
    {identity(local ? "施工程序" : "工程作者", item.engineer)}
    {identity(local ? "独立复核程序" : "独审员", item.reviewer)}
    {creating && source && <p>原工程如有其他未完成的工单，离开后会暂停自动办理。重新打开原工程时可能继续。</p>}
    {giving && <p>办理中可在「任务详情」点「暂停派工」。已开始的步骤会先收尾，已占用的工单保留。点「继续办理」可恢复。</p>}
    {canReceive ? <article className="card">
      <h3 className="card-title">交办后要接收回件吗？</h3>
      <p>只交办会打开「<bdi>{item.title}</bdi>」。选择接收会返回个人空间，签收仍由你决定。</p>
      <p>本批已有 {issued} 张工单，算上这次最多共 {issued + 1} 张。只接收这批回件，不含以后新开的单。
        {!creating && "相同要求仍在办理时只关联原单，不重复扣单。打开工程后，之前授权的工作可能继续。"}
        {issued > 0 && "若之前停止过接收，这次选择接收也会恢复本批旧单的收件。"}</p>
      <p className="card-desc">仅在本机应用运行且授权有效时接收。退出应用会暂停，用同一版本重启可恢复。可在「工程项目」里点「停止续办」。</p>
    </article> : <p>{engineering ? <>确认后会打开「<bdi>{item.title}</bdi>」并交办。{!creating && "关联到仍在办理的相同要求时不重复扣单。其他已授权的工作也可能继续。"}本次只交办。若需要接收回件，请先在工程中核对原单和人员授权。签收仍由你决定。</>
      : giving && creating ? "授权后自动修订并独立复核。请在「任务」查看试用副本，由你本人签收。"
      : giving ? <>确认后会打开「<bdi>{item.title}</bdi>」并自动办理。如果关联到仍在办理的相同要求，不重复扣单。工程里其他已授权的工作也可能继续。</>
      : creating && source ? "开设不会交办。打开后，只需写下新的修订要求，再点「交给绽」。"
      : original ? "打开原单不会转交讨论、新增工单或替你签收。"
      : "打开工程不会转交讨论或新增工单。要交办一句原话，打开后点「＋」里的「从个人空间选择」。"}</p>}
    {!giving && !creating && <p>打开后由工程接手，原来的后台续办会停止。离开时如需继续，请选「{local ? "返回并继续办理" : "返回并接收回件"}」。</p>}
  </>;
}

const checkReceipt = "工单可能已发出。请先从原话核对原单，再到「工程项目」查看续办状态，不要重复交办。";
const recovery = "若未能确认切换，请重新打开应用，在「工程项目」里先查找原项目，不要重复新建。";

export function ProjectShelfSheet({m, client}: {m: MuseV9Model; client: ProjectShelf}) {
  const from = m.shelfOrder;
  const idea = m.shelfCommission;
  const engineering = idea?.target === "engineering";
  const commission = client.mode === "personal" && !engineering && client.commission;
  const delegate = client.mode === "personal" && engineering && client.delegate;
  const provider = delegate || commission;
  const source = m.shelfVersion;
  const version = client.mode === "project" && client.version;
  const [page, setPage] = useState<Page>({kind: source ? "version" : client.mode === "personal" ? "reading" : "return"});
  const body = useRef<HTMLDivElement>(null);
  const busy = useRef(false);
  const hasDraft = m.hasDraft;
  const expired = useRef(false);
  const giving = useRef(false);
  const filling = page.kind === "newEngineering" || page.kind === "newText";
  const canCreateText = !!commission && typeof commission.prepare === "function";
  const preparing = useRef(false);
  const checking = useRef(false);
  const editing = useRef<HTMLInputElement | null>(null);
  const [checkingNote, setCheckingNote] = useState(false);
  const expire = () => {
    if (expired.current || giving.current) return;
    expired.current = true;
    setCheckingNote(false);
    setPage({kind:"error", uncertain:false, message:"页面离开过或讨论有变，未交办。请返回原话重新核对。"});
  };
  useLayoutEffect(() => {
    if (!idea) return;
    const client = m.discussions;
    if (hasDraft || !provider || !client || checking.current) { expire(); return; }
    let disposed = false, again = false;
    // A "notes" event can describe the save that just opened this sheet.
    // It has no topic id. Hide the sheet and re-read only this discussion.
    // Native file pickers can hide the tab. Only the unconfirmed form
    // can survive that, and only before we start preparing a preview.
    const choosingFiles = () => filling && !preparing.current;
    const recheck = async () => {
      if (expired.current || giving.current || disposed) return;
      if (!choosingFiles() && (preparing.current || document.hidden || !document.hasFocus())) {
        expire();
        return;
      }
      if (checking.current) { again = true; return; }
      const field = document.activeElement;
      editing.current = field instanceof HTMLInputElement && field.type !== "file" &&
        body.current?.contains(field) ? field : null;
      checking.current = true;
      setCheckingNote(true);
      try {
        do {
          again = false;
          const note = await client.read(idea.topicId);
          if (disposed || expired.current) return;
          if (note.id !== idea.topicId || note.revision !== idea.revision || note.text !== idea.text ||
              note.status !== "open" || note.hidePreview || note.costSnapshot || note.actionAllowed !== false ||
              note.history[0]?.kind !== "create" || (!engineering && note.textRevisionReady !== true)) {
            expire();
            return;
          }
        } while (again);
      } catch {
        if (!disposed) expire();
      } finally {
        if (!disposed) {
          checking.current = false;
          setCheckingNote(false);
        }
      }
    };
    const forget = client.subscribe(expire, recheck);
    const leave = () => { if (!choosingFiles()) expire(); };
    window.addEventListener("blur", leave);
    window.addEventListener("pagehide", expire);
    document.addEventListener("visibilitychange", leave);
    return () => {
      disposed = true;
      forget();
      window.removeEventListener("blur", leave);
      window.removeEventListener("pagehide", expire);
      document.removeEventListener("visibilitychange", leave);
    };
  }, [idea, provider, m.discussions, hasDraft, filling]);
  useLayoutEffect(() => {
    if (document.hidden || !document.hasFocus()) { editing.current = null; return; }
    if (checkingNote) body.current?.focus({preventScroll:true});
    else if (editing.current) {
      const field = editing.current;
      editing.current = null;
      if (!expired.current && body.current?.contains(field)) field.focus({preventScroll:true});
    }
  }, [checkingNote]);
  const run = async (action: () => Promise<Page>, switching?: Switching) => {
    if (checking.current || busy.current || !body.current || hasDraft || expired.current || giving.current) return;
    if (idea && (document.hidden || !document.hasFocus())) { expire(); return; }
    if (idea && switching) giving.current = true;
    busy.current = true;
    // Unmount file controls immediately. A failed request must not restore its preview.
    setPage(switching ?? {kind:"reading"});
    try {
      const result = await action();
      if (body.current && !expired.current) setPage(result);
    } catch (error) {
      if (expired.current || !body.current) return;
      if (idea) {
        setPage({kind:"error", uncertain:false, message:error instanceof ProjectInputError ? error.message
          : switching?.receive ? checkReceipt
          : switching && page.kind === "commission" && page.item.creating
            ? "暂未确认交办结果。请先从原话核对原单，再查看「工程项目」，不要重复新建或交办。"
          : switching ? "暂未确认交办结果。请返回原话核对交办记录，或到「工程项目」查看，不要重复提交。"
          : "暂时无法核对原话或工程范围。未交办，请返回后重新查看。"});
        return;
      }
      if (body.current && page.kind === "versionReview" && error instanceof ProjectInputError) {
        setPage({kind:"version", title:page.item.title, error:error.message});
        return;
      }
      if (body.current) setPage({kind:"error", uncertain: !!switching,
        message: from ? "暂时无法核对原单，请返回讨论查看最新记录，避免重复交办。"
          : error instanceof Error ? error.message : "本次操作未能确认。"});
    } finally {
      busy.current = false;
    }
  };
  const list = () => {
    if (client.mode === "personal") void run(async (): Promise<Page> => ({kind:"list", data:await client.list()}));
  };
  useEffect(() => {
    if (idea) {
      if (provider) void run(async (): Promise<Page> => ({kind:"choices", data:await provider.list(idea)}));
      return;
    }
    if (!from || client.mode !== "personal") { list(); return; }
    if (!m.discussions || !client.followUps) { m.closeShelf(); return; }
    const forget = m.discussions.subscribe(m.closeShelf);
    void run(async (): Promise<Page> => {
      const item = await client.inspect(from.id);
      if (item.id !== from.id || item.title !== from.title) throw new Error("原工程信息已变化，请返回讨论重新核对。");
      return {kind:"review", item, creating:false};
    });
    return forget;
  }, []);
  useLayoutEffect(() => {
    if (!body.current) return;
    body.current.scrollTop = 0;
    body.current.focus({preventScroll:true});
  }, [page, hasDraft]);

  const cancel = () => {
    if (page.kind === "switching") return;
    if (!from && !hasDraft && (page.kind === "new" || page.kind === "review")) list();
    else m.closeShelf();
  };
  const handoff = (operation: () => Promise<void>, receive = false) => {
    const progress: Switching = {kind:"switching", receive};
    void run(async (): Promise<Page> => {
      await operation();
      // The launcher navigates this tab. A resolved command is not proof of arrival.
      return progress;
    }, progress);
  };
  const receive = delegate && page.kind === "engineering" && typeof delegate.receive === "function" &&
    typeof page.item.receivePreview === "string" && /^[0-9a-f]{64}$/.test(page.item.receivePreview) &&
    page.item.receivePreview !== page.item.preview ? delegate.receive.bind(delegate, page.item) : undefined;
  const pendingChat = m.org.rooms.find(r => r.jobs.some(j => j.state === "running" || j.state === "queued"));
  const heading = pendingChat ? "还有对话在进行" : hasDraft ? "先处理草稿"
    : engineering ? (page.kind === "engineering" ? "核对交办范围" : page.kind === "choices" ? "选择受托工程"
      : filling ? "新建受托工程" : "交给受托工程")
    : idea ? (page.kind === "commission" ? "核对交办范围" : page.kind === "choices" ? "选择本机文字工程"
      : filling ? "新建本机文字工程" : "交给工程")
    : source ? (page.kind === "version" ? "从签收版继续修订" : "核对续修范围")
    : client.mode === "project" ? "返回个人空间"
    : page.kind === "new" ? "新建工程" : page.kind === "review" ? "核对授权范围" : "工程项目";
  const exit = (label: string) => <button type="button" className="btn-ghost" onClick={cancel}>{label}</button>;
  return <section className="focus-sheet project-shelf" role="dialog" aria-modal="true" aria-label={heading}
    onKeyDown={e => {
      if (e.key === "Tab") {
        const controls = e.currentTarget.querySelectorAll<HTMLElement>(":is(button, input):enabled:not([inert] *)");
        const first = controls[0], last = controls[controls.length - 1];
        if (first && (e.shiftKey ? e.target === first || e.target === body.current : e.target === last)) {
          e.preventDefault();
          (e.shiftKey ? last : first).focus();
        }
        return;
      }
      if (e.key !== "Escape" || e.nativeEvent.isComposing) return;
      e.preventDefault();
      if (!e.repeat) cancel();
    }}>
    <div className="sheet-bar"><h2 className="sheet-title-mini">{heading}</h2></div>
    <div className="sheet-body" ref={body} tabIndex={-1}>
      {checkingNote && <div className="project-content"><p role="status">正在核对原话…</p>
        <div className="wish-actions">{exit("取消")}</div></div>}
      <div className="project-content" inert={checkingNote} style={checkingNote ? {display:"none"} : undefined}>
        {hasDraft ? <>
          {pendingChat ? <p>切换工作台会中断本机回复。等这一轮结束，或回到对话主动停止后再切换。</p> :
            <p>切换会关闭当前工作台。你还有未保存的{m.quickText ? "想法" : "对话草稿"}，请先保存或清空。</p>}
          <div className="wish-actions">
            {exit("取消")}
            <button type="button" className="btn-primary" onClick={() => {
              if (pendingChat) { m.org.select(pendingChat); m.enterAiBook(m.space); return; }
              if (m.quickText) { m.setMode("input"); return; }
              m.enterAiBook(m.space,m.org.resumeDraft());
            }}>
              {m.quickText && !pendingChat ? "继续编辑想法" : "回到对话"}
            </button>
          </div>
        </> : page.kind === "reading" ? <>
          <p role="status">正在核对工程信息…</p>
          <div className="wish-actions">{exit("取消")}</div>
        </> : page.kind === "switching" ? <>
          <p role="status">{page.receive ? "正在交办并安排接收回件，请稍候。" : idea ? "正在打开工程并交办，请不要重复提交。" : "正在切换工作台，请不要重复操作。"}</p>
          <p className="card-desc">{page.receive ? "若未能确认结果，" + checkReceipt : idea ? "若未能确认结果，请重新打开应用，先核对这条想法的交办记录。" : recovery}</p>
        </> : page.kind === "error" ? <>
          <p role="alert">{page.message}</p>
          {page.uncertain && <p className="card-desc">{recovery}</p>}
          <div className="wish-actions">{exit("返回")}</div>
        </> : idea && provider && page.kind === "choices" ? <>
          <CommissionChoices source={idea} choices={page.data} canCreateText={canCreateText} select={row => {
            if (row.assigned || row.remaining < 1) return;
            if (delegate) void run(async (): Promise<Page> => ({
              kind:"engineering", item:engineeringOffer(idea, await delegate.preview(idea, row), row),
            }));
            else if (commission) void run(async (): Promise<Page> => ({
              kind:"commission", item:await commissionPreview(commission, idea, row),
            }));
          }} />
          <div className="wish-actions">
            {exit("取消")}
            {canCreateText && <button type="button" className="btn-primary"
              onClick={() => setPage({kind:"newText"})}>选择文件新建工程</button>}
            {delegate && <button type="button" className="btn-primary"
              onClick={() => setPage({kind:"newEngineering"})}>新建工程</button>}
          </div>
        </> : idea && ((delegate && page.kind === "newEngineering") || (canCreateText && page.kind === "newText")) ?
          <ProjectForm<EngineeringOffer | CommissionOffer> engineering={engineering}
          textSource={engineering ? undefined : idea.text} cancel={cancel}
          prepare={async (input, signal) => {
            if (expired.current || checking.current || document.hidden || !document.hasFocus()) throw new Error();
            preparing.current = true;
            try {
              if (delegate && !input.localText)
                return engineeringOffer(idea, await delegate.prepare(idea, input, signal), input);
              if (commission && commission.prepare && input.localText === true)
                return firstTextOffer(idea, await commission.prepare(idea, input, signal), input);
              throw new Error();
            } finally {
              preparing.current = false;
            }
          }}
          review={item => {
            if (expired.current || document.hidden || !document.hasFocus()) { expire(); return; }
            setPage("textPlan" in item ? {kind:"commission", item} : {kind:"engineering", item});
          }}
          failure={() => setPage({kind:"error", uncertain:false,
            message:"暂时无法核对原话或授权范围。未交办，请返回原话重新核对。"})}
        /> : idea && delegate && page.kind === "engineering" ? <>
          <CommissionPlan item={page.item} />
          <ProjectReview item={page.item} creating={page.item.creating} original={false} giving canReceive={!!receive} />
          <div className="wish-actions">
            {exit("取消")}
            <button type="button" className="btn-primary"
              onClick={event => { if (event.detail <= 1) handoff(() => delegate.give(page.item)); }}>
              {page.item.creating ? "授权新建并交办" : "打开并交办"}
            </button>
            {receive && <button type="button" className="btn-primary"
              onClick={event => { if (event.detail <= 1) handoff(receive, true); }}>
              {page.item.creating ? "新建、交办并接收回件" : "交办并接收回件"}
            </button>}
          </div>
        </> : idea && commission && page.kind === "commission" ? <>
          <CommissionPlan item={page.item} />
          <ProjectReview item={page.item} creating={!!page.item.creating} original={false} giving />
          <div className="wish-actions">
            {exit("取消")}
            <button type="button" className="btn-primary"
              onClick={event => { if (event.detail <= 1) handoff(() => commission.give(page.item)); }}>
              {page.item.creating ? "授权新建并交办" : "打开并交办"}
            </button>
          </div>
        </> : source && version && client.mode === "project" && page.kind === "version" ?
          <VersionName source={client.title} name={page.title} error={page.error} cancel={cancel}
            preview={title => void run(async (): Promise<Page> => {
              try {
                const item = await version.preview(source, title);
                if (!sameVersion(source, item.basedOn) || item.basedOn.title !== client.title ||
                    item.title !== title || item.orders !== 1 || item.remaining !== 1 || !localTextProject(item))
                  throw new Error("签收版或续修范围已变化，请返回原单重新核对。");
                return {kind:"versionReview", item};
              } catch (error) {
                if (error instanceof ProjectInputError) return {kind:"version", title, error:error.message};
                throw error;
              }
            })} />
        : version && page.kind === "versionReview" ? <>
          <ProjectReview item={page.item} creating original={false} />
          <div className="wish-actions">
            {exit("取消")}
            <button type="button" className="btn-primary"
              onClick={event => { if (event.detail <= 1) handoff(() => version.open(page.item)); }}>授权并打开续修版</button>
          </div>
        </> : client.mode === "project" ? <>
          <article className="card">
            <h2 className="card-title"><bdi>{client.title}</bdi></h2>
            {client.continueWork && <h3 className="card-title">默认停止工程并返回</h3>}
            <p>返回后当前工程会停止运行。已交办的工作会保留，重新打开工程时可能继续。</p>
            <p className="card-desc">在个人空间的「工程项目」里可以再次打开。返回不会取消授权或签收交付。</p>
          </article>
          <div className="wish-actions">
            {exit("取消")}
            <button type="button" className="btn-primary" onClick={() => handoff(() => client.back())}>确认返回个人空间</button>
          </div>
          {client.continueWork && <ReturnWithWork work={client.continueWork} handoff={handoff} />}
        </> : page.kind === "list" ? <>
          {!!page.data.items.length && <p>选择工程核对原授权。打开后，之前交办的工作可能继续。</p>}
          <ProjectRows items={page.data.items} watch={client.watch} inspect={id =>
            void run(async (): Promise<Page> => ({kind:"review", item:await client.inspect(id), creating:false}))} />
          {!page.data.items.length && <article className="card">
            <h2 className="card-title">{page.data.blocked ? "暂无可打开的工程" : "还没有工程项目"}</h2>
            <details className="v9-fold"><summary>需要准备什么</summary><p>只想批量替换文字？新建工程时选「本机文字修订」，准备好文件副本即可。</p>
            <p className="card-desc">普通受托工程还需向工程作者和独审员分别索取公开身份。</p>
            </details>
          </article>}
          {page.data.blocked > 0 && <p role="alert">有 {page.data.blocked} 个工程未通过核对，暂时不能打开。请保留原工程。</p>}
          <div className="wish-actions">
            {exit("返回")}
            <button type="button" className="btn-primary" onClick={() => setPage({kind:"new"})}>新建工程</button>
          </div>
        </> : page.kind === "new" ? <ProjectForm cancel={cancel} prepare={client.prepare}
          review={item => setPage({kind:"review", item, creating:true})}
          failure={() => setPage({kind:"error", uncertain:false, message:"未能核对文件或授权，已清除选择。请检查应用和授权后再试。"})}
        /> : page.kind === "review" && <>
          {from?.changed && <p>原单对应改写前的想法。</p>}
          <ProjectReview item={page.item} creating={page.creating} original={!!from} />
          <div className="wish-actions">
            {exit("取消")}
            <button type="button" className="btn-primary" onClick={() => handoff(() =>
              page.creating ? client.create(page.item) : client.reopen(page.item, from))}>
              {page.creating ? "授权并新建工程" : from ? "打开原单" : "确认打开工程"}
            </button>
          </div>
        </>}
      </div>
    </div>
  </section>;
}
