import { useLayoutEffect, useRef, useState } from "react";
import { ProjectInputError, readIdentity, type NewProject, type ProjectPreview } from "../projectShelf";
import "./styles/projectForm.css";

export function ProjectForm<T extends ProjectPreview>({ prepare, review: showPreview, failure, cancel, engineering, textSource }: {
  engineering?: boolean;
  textSource?: string;
  prepare: (input: NewProject, signal: AbortSignal) => Promise<T>;
  review: (view: T) => void;
  failure: () => void;
  cancel: () => void;
}) {
  const request = useRef<AbortController | null>(null);
  const [checking, setChecking] = useState(false);
  const [localText, setLocalText] = useState(textSource !== undefined);
  useLayoutEffect(() => () => { request.current?.abort(); }, []);
  const title = useRef<HTMLInputElement>(null);
  const orders = useRef<HTMLInputElement>(null);
  const engineer = useRef<HTMLInputElement>(null);
  const reviewer = useRef<HTMLInputElement>(null);
  const files = useRef<HTMLInputElement>(null);
  const folder = useRef<HTMLInputElement>(null);
  const [selected, setSelected] = useState<{kind:"files"|"folder"; count:number}>();
  const [people, setPeople] = useState<Record<string,string>>({});
  const [error, setError] = useState("");
  const method = (local: boolean, label: string) => <button type="button"
    className={"btn-ghost" + (localText === local ? " is-active" : "")} aria-pressed={localText === local}
    disabled={checking} onClick={() => {
      if (localText === local) return;
      setLocalText(local);
      setPeople({});
      setError("");
    }}>{label}</button>;
  const chooseSources = (input: HTMLInputElement) => {
    const other = input === files.current ? folder.current : files.current;
    if (other) other.value = "";
    const sources = Array.from(input.files ?? []);
    const tooLarge = sources.length > 99 || sources.some(f => f.size > 2 * 1024 * 1024) ||
      sources.reduce((total, file) => total + file.size, 0) > 4 * 1024 * 1024;
    if (tooLarge) input.value = "";
    setSelected(tooLarge || !sources.length ? undefined :
      {kind:input === files.current ? "files" : "folder", count:sources.length});
    setError(tooLarge ? "文件数量或大小超过限制，请缩小范围再选。" : "");
  };
  const source = (kind: "files" | "folder", label: string) => <label>{label}
    <span className="project-file">
      <input disabled={checking} aria-label={label} type="file" multiple
        ref={kind === "folder" ? folder : files} {...(kind === "folder" ? {webkitdirectory:""} : {})}
        onChange={e => chooseSources(e.currentTarget)} />
      <span aria-hidden="true">{kind === "folder" ? "选目录" : "选文件"}</span>
      <small>{selected?.kind === kind ? "已选 " + selected.count + " 份" : "未选择"}</small>
    </span>
  </label>;
  const person = (name: string, ref: typeof engineer) => <label>{name}公开身份
    <span className="project-file">
      <input disabled={checking} type="file" ref={ref} accept=".json,application/json" required
        aria-label={name + "公开身份"} onChange={async e => {
          const input = e.currentTarget;
          const file = input.files?.[0];
          setPeople(previous => ({...previous, [name]:""}));
          setError("");
          if (!file) return;
          try {
            const identity = await readIdentity(file, name);
            if (ref.current === input && input.files?.[0] === file)
              setPeople(previous => ({...previous, [name]:identity.member + " · " + identity.family}));
          } catch {
            if (ref.current === input && input.files?.[0] === file) {
              input.value = "";
              setError("请向" + name + "索取公开身份 public.json。不要选择私钥。");
            }
          }
        }} />
      <span aria-hidden="true">{people[name] ? "更换" : "选文件"}</span>
      <small aria-live="polite">{people[name] || "未选择"}</small>
    </span>
  </label>;
  return <form autoComplete="off" noValidate className="project-form" onSubmit={async e => {
    e.preventDefault();
    if (request.current) return;
    const sources = Array.from((folder.current?.files?.length ? folder.current : files.current)?.files ?? []);
    const author = engineer.current?.files?.[0];
    const review = reviewer.current?.files?.[0];
    const name = title.current?.value.trim();
    if (!name || [...name].length > 40) { setError("请填写 1 至 40 个字的项目名称。"); title.current?.focus(); return; }
    if (!orders.current?.validity.valid) {
      setError("工单上限须为 1 至 64 的整数。");
      orders.current?.focus();
      return;
    }
    if (!sources.length) { setError(localText ? "请先选择要修订的文本文件或目录。" : "请先选择要交给工程的源码副本。"); files.current?.focus(); return; }
    if (!localText && (!author || !review)) {
      setError("请选择" + (author ? "独审员" : "工程作者") + "提供的公开身份 public.json。");
      (author ? reviewer : engineer).current?.focus();
      return;
    }
    const controller = request.current = new AbortController();
    setChecking(true);
    setError("");
    try {
      const project = {title:name, sources, orders:orders.current.valueAsNumber};
      const view = await prepare(localText ? {...project, localText:true}
        : {...project, engineer:author, reviewer:review}, controller.signal);
      if (!controller.signal.aborted) showPreview(view);
    } catch (error) {
      if (controller.signal.aborted) return;
      if (error instanceof ProjectInputError) setError(error.message);
      else failure();
    } finally {
      if (!controller.signal.aborted) {
        request.current = null;
        setChecking(false);
      }
    }
  }}>
    <article className="card">
      {textSource !== undefined ? <>
        <h3 className="card-title">本机文字修订</h3>
        <p><bdi>{textSource}</bdi></p>
        <p className="card-desc">按原话逐字替换全部匹配，每单最多改 4 份副本、4096 处。不联网，不调用模型，不扣费。</p>
      </> : engineering ? <>
        <h3 className="card-title">普通受托工程</h3>
        <p>核对后可授权新建，并把当前原话交给工程作者。首单占用 1 张工单。</p>
      </> : <>
        <h3 className="card-title">交办方式</h3>
        <div className="project-methods" role="group" aria-label="交办方式">
          {method(false, "普通受托工程")}
          {method(true, "本机文字修订")}
        </div>
        {localText ? <>
          <p>只做逐字替换，例如「把“旧称”全部改成“新称”」。每单从初始副本开始，最多改 4 份，共替换 1 至 4096 处。</p>
          <p className="card-desc">交办后，只要应用还在运行此工程，关掉网页也会自动处理。退出应用会暂停。原件只读，不联网、不调用模型、不扣费。</p>
        </> : <p className="card-desc">修改代码需要工程作者和独审员的公开身份。只想批量替换文字，可选「本机文字修订」，无需上传公钥。</p>}
      </>}
    </article>
    <article className="card">
      <label>项目名称
        <input disabled={checking} type="text" ref={title} required placeholder="起个好找的名字，最多 40 个字" />
      </label>
      <label>工单上限
        <input disabled={checking} type="number" ref={orders} required defaultValue={1} min={1} max={64} step={1} inputMode="numeric" />
      </label>
      <p className="card-desc">请指定整个项目允许交办的总数，1 至 64 张。重新打开不会补充额度。</p>
    </article>
    <article className="card">
      <h3 className="card-title">可以改哪些文件？</h3>
      {localText && <p>仅限 .txt、.md、.markdown、.rst 和 .json。JSON 只改字符串值，不能改字段名。</p>}
      <p className="card-desc">只选你有权交给工程的{localText ? "文件" : "源码副本"}。请移除密钥、私人资料、隐藏文件和构建产物。</p>
      <p className="card-desc">可选 1 至 99 份 UTF-8 文本，每份最多 2 MiB，共 4 MiB 以内。重新选择会替换上一批。</p>
      {source("files",localText ? "选择文本文件" : "选择源码文件")}
      {typeof HTMLInputElement !== "undefined" && "webkitdirectory" in HTMLInputElement.prototype &&
        source("folder",localText ? "选择文本目录" : "选择源码目录")}
      <p role="status" className="card-desc">{selected ? "核对范围时会逐一列出文件名。" : "多层目录请直接选文件夹，保留子目录结构。"}</p>
    </article>
    {localText ? <article className="card">
      <h3 className="card-title">两个本机程序分开工作</h3>
      <p>施工程序只改副本。独立复核程序逐字比对全部文件，只检查是否按原话替换、有无其他改动。</p>
      <p className="card-desc">两者各有长期身份和公钥，下一步可核对，无需上传。复核不含人工、模型或代码语义审查。签收和允许复用仍由你决定。</p>
    </article> : <article className="card">
      <h3 className="card-title">谁负责修改和独立审查？</h3>
      <p className="card-desc">分别向双方索取公开身份 public.json。只选公开文件，不要交出私钥。两人须相互独立、来自不同家族。</p>
      {person("工程作者", engineer)}
      {person("独审员", reviewer)}
    </article>}
    {textSource !== undefined ? <p>点「核对授权范围」后，才会把所选副本交给本机应用分析。首次核对会创建两个本机程序的长期身份。授权前不建工程、不占用工单，原文件始终不变。</p>
    : <p className="card-desc">{localText ? "下一步会在本机启用或核对两端的长期程序身份，列出文件名、大小和摘要。确认授权后才保存文件副本。" :
      "下一步只向本机核对项目设置、公开身份、文件名、大小和摘要。确认授权后才传送源码副本。"}</p>}
    {error && <p role="alert">{error}</p>}
    <div className="wish-actions">
      <button type="button" className="btn-ghost" onClick={cancel}>取消</button>
      <button type="submit" disabled={checking} className="btn-primary">{checking ? "核对中…" : "核对授权范围"}</button>
    </div>
  </form>;
}
