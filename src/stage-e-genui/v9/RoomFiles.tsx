import { useLayoutEffect, useRef, useState } from "react";
import { materialTypes, sizeHint } from "./materialDiff";
import {
  browseFiles, listFiles, previewFile, quoteLines, searchFiles, selectionHint,
  type FileSearch, type RoomFile,
} from "./roomFileIndex";
import "./styles/roomFiles.css";

type Props = {
  back: () => void;
  insert: (text: string) => boolean;
  write: (text: string) => boolean;
  compare: (files: File[]) => void;
  transfer?: (file: File) => void;
};
type Preview = { item: RoomFile; lines: string[]; hits: number[] };
const pageSize = 20;

type PreviewProps = Preview & Pick<Props,"back"|"insert"|"transfer"> & {write?:Props["write"]};
export function FilePreview({ item, lines, hits, back, insert, write, transfer }: PreviewProps) {
  const [selected, setSelected] = useState(new Set<number>());
  const [page, setPage] = useState(Math.floor((hits[0] ?? 0) / pageSize));
  const [notice, tell] = useState("");
  const scroll = useRef<HTMLDivElement>(null);
  const start = page * pageSize;
  const pages = Math.ceil(lines.length / pageSize);
  const hitsOnPage = hits.filter(i => i >= start && i < start + pageSize);
  const nextHit = hits.find(i => i >= start + pageSize) ?? hits[0];

  useLayoutEffect(() => {
    const list = scroll.current;
    if (!list) return;
    list.scrollTop = list.querySelector<HTMLElement>(".rf-hit")?.offsetTop ?? 0;
  }, [page]);

  function take(toDraft: boolean) {
    const quote = quoteLines(item.name, lines, selected);
    if (!quote) return;
    const ok = toDraft ? insert(quote) : write?.(quote);
    if (ok) {
      setSelected(new Set());
      tell(toDraft ? "已放入草稿，尚未发送。" : "已加入文稿。");
    } else tell(toDraft ? "未放入草稿。请检查原有草稿和引用，或减少所选行数。" : "未加入文稿。请检查剩余篇幅或减少所选行数。");
  }

  return <section className="room-files" aria-label="文件预览">
    <h2 onDoubleClick={back}><bdi>{item.name}</bdi></h2>
    <div className="rf-bar">
      <small>{lines.length} 行{hits.length > 0 && `，命中 ${hits.length} 行`}</small>
      {hits.length > hitsOnPage.length && <button type="button"
        onClick={() => setPage(Math.floor(nextHit / pageSize))}>下一页匹配</button>}
      {!!selected.size && <button type="button" onClick={() => {setSelected(new Set()); tell("");}}>清空所选</button>}
    </div>
    <div className="rf-scroll" ref={scroll}>
      {!lines.length && <p role="status">这份文件没有文字。</p>}
      {lines.slice(start, start + pageSize).map((line, i) => {
        const index = start + i;
        return <label key={index} className={"rf-line" + (hitsOnPage.includes(index) ? " rf-hit" : "")}>
          <input type="checkbox" aria-label={`选择第 ${index + 1} 行`} checked={selected.has(index)}
            onChange={event => {
              const next = new Set(selected);
              if (event.target.checked) next.add(index);
              else next.delete(index);
              setSelected(next);
              tell("");
            }}/>
          <small>{index + 1}</small>
          <span dir="auto">{line || <small>空行</small>}</span>
        </label>;
      })}
    </div>
    {pages > 1 && <div className="rf-bar">
      <button type="button" onClick={() => setPage(page - 1)} disabled={page === 0}>上一页</button>
      <small>{page + 1} / {pages}</small>
      <button type="button" onClick={() => setPage(page + 1)} disabled={page + 1 === pages}>下一页</button>
    </div>}
    <p role="status">{notice || (selected.size ? `已选 ${selected.size} 行，引文会注明文件名和行号。` : "点选需要引用的行，原件保持不变。")}</p>
    <div className="rf-bar">
      <button type="button" onClick={back}>{write?"返回文件":"收起预览"}</button>
      {transfer && <button type="button" onClick={() => transfer(item.file)}>发送原件</button>}
      {write && <button type="button" disabled={!selected.size} onClick={() => take(false)}>加入文稿</button>}
      <button type="button" className="rf-primary" disabled={!selected.size} onClick={() => take(true)}>带回草稿</button>
    </div>
  </section>;
}

export function RoomFiles({ back, insert, write, compare, transfer }: Props) {
  const [selection, setSelection] = useState<ReturnType<typeof listFiles>>();
  const [folder, setFolder] = useState("");
  const [query, setQuery] = useState("");
  const [matches, setMatches] = useState<FileSearch>();
  const [picked, pick] = useState<RoomFile[]>([]);
  const [preview, show] = useState<Preview>();
  const [notice, tell] = useState("");
  const [busy, wait] = useState(false);
  const request = useRef<AbortController | null>(null);
  const scroll = useRef<HTMLDivElement>(null);
  const position = useRef(0);
  const directory = typeof HTMLInputElement !== "undefined" && "webkitdirectory" in HTMLInputElement.prototype;
  const { scope, files, folders } = browseFiles(selection?.items ?? [], folder, query);
  const visible = matches ? [...matches.results.keys()] : files;
  useLayoutEffect(() => () => request.current?.abort(), []);
  useLayoutEffect(() => {
    if (!preview && scroll.current) scroll.current.scrollTop = position.current;
  }, [preview]);

  async function run(action: (signal: AbortSignal) => Promise<void>) {
    if (request.current) return;
    const next = new AbortController();
    request.current = next;
    wait(true);
    tell("");
    try { await action(next.signal); }
    catch (e) {
      if (!next.signal.aborted) tell(e instanceof Error ? e.message : "无法读取，请重新选择。");
    } finally {
      if (request.current === next) { request.current = null; wait(false); }
    }
  }

  function browse(path: string, value = "") {
    setFolder(path);
    setQuery(value);
    setMatches(undefined);
    tell("");
    if (scroll.current) scroll.current.scrollTop = 0;
  }

  function picker(isFolder: boolean) {
    const label = isFolder ? "选择目录" : "选择文件";
    return <label className="org-upload rf-picker">{label}
      <input type="file" multiple disabled={busy} aria-label={label}
        {...(isFolder ? { webkitdirectory: "" } : { accept: materialTypes })}
        onChange={event => {
          const input = event.currentTarget;
          if (!input.files?.length) return;
          try {
            const next = listFiles(input.files);
            setSelection(next);
            pick([]);
            browse(isFolder ? next.items[0].folder.split("/")[0] : "");
          } catch (error) {
            tell((error instanceof Error ? error.message : "未能选择文件。") + (selection ? "仍显示上次选择。" : ""));
          } finally { input.value = ""; }
        }}/>
    </label>;
  }

  const controls = <div className="rf-pickers">{picker(false)}{directory && picker(true)}</div>;
  if (preview) return <FilePreview {...preview} back={() => show(undefined)} insert={insert} write={write} transfer={transfer}/>;
  return <section className="room-files" aria-label="本机文件">
    <div className="rf-scroll" ref={scroll}>
      <div className={selection ? "" : "rf-start"}>
        <h2 onDoubleClick={back}>本机文件</h2>
        {!selection && <>
          <p>浏览 UTF-8 的 TXT、Markdown 或 CSV。<br/>只在本机读取，不上传，不修改原件。</p>
          {controls}
          <p>{sizeHint}<br/>{selectionHint}</p>
          {!directory && <p>当前浏览器不支持选目录，可以一次选择多个文件。</p>}
        </>}
      </div>
      {selection && <>
        <div className="rf-bar">
          <small>{selection.items.length} 份文本{selection.skipped > 0 && `，跳过 ${selection.skipped} 项`}</small>
          {controls}
        </div>
        <details>
          <summary>读取范围</summary>
          <p>只在预览、搜正文或对照时读取内容。隐藏项、疑似凭据、格式不符或过大的文件会跳过。重新选择将替换当前列表。</p>
          <p>{sizeHint}{selectionHint}</p>
        </details>
        {folder && <div className="rf-bar">
          <span className="rf-path">{folder.split("/").join(" › ")}</span>
          {folder.includes("/") && <button type="button" disabled={busy}
            onClick={() => browse(folder.slice(0, folder.lastIndexOf("/")))}>上一级</button>}
        </div>}
        <div className="rf-bar rf-search">
          <input type="search" value={query} disabled={busy} maxLength={120} aria-label="搜索文件名"
            placeholder="输入文件名或正文" onChange={e => browse(folder, e.target.value)}/>
          <button type="button" disabled={busy || !query.trim()} onClick={() => {
            if (matches) { setMatches(undefined); return; }
            void run(async signal => {
              const result = await searchFiles(scope, query, signal);
              if (!signal.aborted) setMatches(result);
            });
          }}>{matches ? "搜文件名" : "搜正文"}</button>
        </div>
        {matches && <p role="status">搜到 {visible.length} 份文件。
          {!!matches.skipped && `${matches.skipped} 份无法读取、超限或可能含凭据，已跳过。`}</p>}
        {!matches && !visible.length && !folders.length && <p>没有同名文件，可以改搜正文。</p>}
        {folders.map(name => <button key={name} type="button" className="rf-folder" disabled={busy}
          onClick={() => browse(folder ? folder + "/" + name : name)}>
          <span>{name}</span><span aria-hidden="true">›</span>
        </button>)}
        {visible.map(item => <div className="rf-file" key={item.name}>
          <label>
            <input type="checkbox" aria-label={"对照 " + item.name} checked={picked.includes(item)}
              disabled={busy || (picked.length >= 6 && !picked.includes(item))}
              onChange={e => {
                pick(e.target.checked ? [...picked, item] : picked.filter(other => other !== item));
                tell("");
              }}/>
          </label>
          <button type="button" disabled={busy} onClick={() => void run(async signal => {
            const lines = await previewFile(item);
            if (signal.aborted) return;
            position.current = scroll.current?.scrollTop ?? 0;
            show({ item, lines, hits: matches?.results.get(item) ?? [] });
          })}><bdi>{item.name}</bdi></button>
        </div>)}
      </>}
    </div>
    {busy ? <div className="rf-bar">
      <small role="status">正在本机读取…</small>
      <button type="button" onClick={() => request.current?.abort()}>停止读取</button>
    </div> : notice ? <p role="alert">{notice}</p> : selection && <p>点文件名预览，勾选 2 至 6 份可逐行对照。</p>}
    <div className="rf-bar">
      <button type="button" onClick={back}>返回</button>
      {!!picked.length && <button type="button" disabled={busy} onClick={() => { pick([]); tell(""); }}>清空所选</button>}
      {selection && <button type="button" className="rf-primary" disabled={busy || picked.length < 2}
        onClick={() => void run(async signal => {
          for (const item of picked) {
            await previewFile(item);
            if (signal.aborted) return;
          }
          compare(picked.map(item => item.file));
        })}>材料对照{picked.length ? `（${picked.length}）` : ""}</button>}
    </div>
  </section>;
}
