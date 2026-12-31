import {ReviewStrip} from "./ReviewStrip";
import { useEffect, useMemo, useRef, useState } from "react";
import {
  compareLines, formatComparison, materialTypes, readMaterials, searchDifferences, selectedComparison, sizeHint,
  type Material, type PickedDifference,
} from "./materialDiff";
import "./styles/materialCompare.css";

type Props = {
  back: () => void;
  insert: (text: string) => boolean;
  append?: (text: string) => boolean;
  initial?: File[];
};
const pageSize = 16;
const method = "只对照文字，不判断意思。换行格式已统一，保留空格和空行。重复行按顺序匹配，连续差异按顺序配对。";

function download(materials: Material[], base: number) {
  const source = materials[base];
  const parts = materials.filter(item => item !== source).map(item =>
    formatComparison(source, item, compareLines(source.lines, item.lines)));
  const file = new Blob([["材料对照", method, ...parts].join("\n\n")], { type: "text/plain;charset=utf-8" });
  const link = document.createElement("a");
  link.download = "绽-材料对照.txt";
  link.href = URL.createObjectURL(file);
  try { link.click(); }
  finally { setTimeout(() => URL.revokeObjectURL(link.href), 30000); }
}

function highlight(text: string, pattern?: RegExp) {
  const hit = pattern?.exec(text);
  if (!hit) return text;
  return <>{text.slice(0, hit.index)}<mark>{hit[0]}</mark>{text.slice(hit.index + hit[0].length)}</>;
}

function Passage({ file, index, open, toggle, pattern }: {
  file: Material; index: number; open: boolean; toggle: () => void; pattern?: RegExp;
}) {
  const start = open ? Math.max(0, index - 2) : index;
  return <button type="button" className="mc-passage" aria-expanded={open} onClick={toggle}>
    <small>{file.name}　第 {index + 1} 行</small>
    {file.lines.slice(start, index + (open ? 3 : 1)).map((text, offset) =>
      <span key={start + offset} className={start + offset === index ? "mc-focus" : ""}>
        {open && <small>{start + offset + 1}</small>}
        <span dir="auto">{!text ? <em>空行</em> : !text.trim() ? <em>仅有空白字符（{text.length} 个）</em> : highlight(text, start + offset === index ? pattern : undefined)}</span>
      </span>)}
  </button>;
}

export function MaterialCompare({ back, insert, append, initial }: Props) {
  const scroll = useRef<HTMLDivElement>(null);
  const [files, setFiles] = useState<Material[]>([]);
  const [base, setBase] = useState(0);
  const [other, setOther] = useState(1);
  const [page, setPage] = useState(0);
  const [query, setQuery] = useState("");
  const [expanded, expand] = useState("");
  const [selected, select] = useState(new Map<string, PickedDifference>());
  const [busy, setBusy] = useState(false);
  const [notice, tell] = useState("");
  const rows = useMemo(() => files.length ? compareLines(files[base].lines, files[other].lines) : [],
    [files, base, other]);
  const { pattern, numbers } = useMemo(() => files.length
    ? searchDifferences(rows, files[base], files[other], query)
    : { pattern: undefined, numbers: [] as number[] }, [rows, files, base, other, query]);

  function move(next: number) {
    expand("");
    setPage(next);
    tell("");
    if (scroll.current) scroll.current.scrollTop = 0;
  }

  async function load(picked: File[]) {
    if (!picked.length) return;
    tell("");
    setBusy(true);
    try {
      const next = await readMaterials(picked);
      setFiles(next);
      setQuery("");
      setBase(0);
      setOther(1);
      select(new Map());
      move(0);
    } catch (error) {
      tell((error instanceof Error ? error.message : "未能读取，请重选。") +
        (files.length ? "仍显示原来的对照。" : ""));
    } finally { setBusy(false); }
  }

  useEffect(() => { if (initial?.length) void load(initial); },[initial]);

  function take() {
    if (busy || !selected.size) return;
    const text = selectedComparison(files, selected.values());
    // Only the parent has the original question and can check the combined length.
    if (append && (text.length > 2400 || Array.from(text).length > 1200)) {
      tell("所选差异已超过草稿的 1200 字上限。请少选几处，原问题已保留。");
      return;
    }
    if ((append ?? insert)(text)) {
      select(new Map());
      tell(append ? "已追加到草稿，尚未发送。" : "已带回草稿，尚未发送。");
    } else tell(append ? "尚未追加，原问题和选择已保留。请检查草稿或少选几处。" :
      "未放入草稿。请减少所选内容，或下载对照留存。");
  }

  function version(label: string, current: number) {
    return <label>{label}
      <select aria-label={label + "材料"} value={current} disabled={busy}
        onChange={event => {
          const next = Number(event.target.value);
          if (current === base) {
            if (next === other) setOther(base);
            setBase(next);
          } else {
            if (next === base) setBase(other);
            setOther(next);
          }
          move(0);
        }}>
        {files.map((item, i) => <option key={i} value={i}>{item.name}</option>)}
      </select>
    </label>;
  }

  const hasFiles = files.length > 0;
  const pages = Math.ceil(numbers.length / pageSize);
  const onPage = numbers.slice(page * pageSize, (page + 1) * pageSize);
  const keyOf = (number: number) => [base, other, number].join("-");
  const elsewhere = selected.size - onPage.filter(n => selected.has(keyOf(n))).length;
  const foreign = [...selected.values()].some(s => s.base !== base || s.other !== other);
  const picker = <label className="org-upload mc-picker">
    {busy ? "正在读取…" : hasFiles ? "重选材料" : "选择材料"}
    <input type="file" multiple accept={materialTypes} disabled={busy} aria-label={hasFiles ? "重选材料" : "选择材料"}
      onChange={event => {
        const picked = Array.from(event.target.files ?? []);
        event.target.value = "";
        void load(picked);
      }} />
  </label>;

  return <section className="material-compare" aria-label="材料对照">
    <div className="mc-scroll" ref={scroll}>
      {!hasFiles ? <div className="mc-start">
        <h2 onDoubleClick={back}>材料对照</h2>
        <p>选 2 至 6 份材料，逐行查看哪里不同。<br/>只在本机读取，不上传，不改原件。</p>
        {picker}
        <p>支持 UTF-8 的 TXT、Markdown 和 CSV。<br/>{sizeHint}</p>
      </div> : <>
        <h2 onDoubleClick={back}>材料对照</h2>
        <div className="mc-versions">{version("基准", base)}{version("对照", other)}</div>
        {(rows.length > 0 || query) && <input type="search" className="mc-search" aria-label="查找差异"
          placeholder="在这两份材料的差异中查找" autoComplete="off" autoCapitalize="off" spellCheck={false}
          maxLength={120} value={query} disabled={busy} onChange={e => { setQuery(e.target.value); move(0); }}/>}
        <p role="status">{!rows.length ? "两份材料逐行相同，没有字面差异。"
          : !numbers.length ? "这两份材料的差异中没有找到关键词。"
          : pattern ? `找到 ${numbers.length} 处差异，点一行看前后原文。`
          : `共 ${rows.length} 处字面差异，点一行看前后原文。`}</p>
        <details>
          <summary>对照说明</summary>
          <p>{method} 下载包含所有材料与当前基准的对照。重选成功后清空原来的选择。</p>
        </details>
        {numbers.length>0 && <ReviewStrip key={base+"-"+other+"-"+onPage[0]}
          label="各份原文 · 本页首处差异所在行" pages={files.map(file=>{
            const row=rows[onPage[0]-1];
            const line=(file===files[other] ? row?.after : row?.before) ?? row?.before ?? row?.after ?? 0;
            const start=Math.max(0,line-2);
            return {title:file.name,body:file.lines.length<=line ? "此位置已超出原文" :
              file.lines.slice(start,line+3).map((text,i)=><div key={i}>{start+i+1}　{start+i===line ? <mark>{text}</mark> : text}</div>)};
          })}/>}
        {onPage.map(number => {
          const row = rows[number - 1];
          const key = keyOf(number);
          const open = expanded === key;
          const toggle = () => expand(open ? "" : key);
          return <div key={key} className="mc-difference">
            <label>
              <input type="checkbox" aria-label={`选择第 ${number} 处${row.kind}`} checked={selected.has(key)}
                onChange={event => {
                  const next = new Map(selected);
                  if (event.target.checked) next.set(key, { base, other, row });
                  else next.delete(key);
                  select(next);
                  tell("");
                }}/>
              <span data-kind={row.kind}>{row.kind}</span>
            </label>
            <div>
              {row.before !== undefined && <Passage file={files[base]} index={row.before} open={open} toggle={toggle} pattern={pattern}/>}
              {row.after !== undefined && <Passage file={files[other]} index={row.after} open={open} toggle={toggle} pattern={pattern}/>}
            </div>
          </div>;
        })}
        {pages > 1 && <div className="mc-actions">
          <button type="button" disabled={!page} onClick={() => move(page - 1)}>上一页</button>
          <span>{page + 1} / {pages}</span>
          <button type="button" disabled={page + 1 === pages} onClick={() => move(page + 1)}>下一页</button>
        </div>}
      </>}
    </div>
    {notice && <p role="alert">{notice}</p>}
    {hasFiles && <div className="mc-actions mc-tools">
      {picker}
      {selected.size > 0 && <button type="button" onClick={() => { select(new Map()); tell(""); }}>
        清空所选{foreign ? "（含其他版本）" : ""}
      </button>}
    </div>}
    {hasFiles && (append || elsewhere > 0) && <p className="mc-scope">
      {append && "保留原问题，只追加所选差异。"}
      {elsewhere > 0 && `所选中有 ${elsewhere} 处不在本页。`}
    </p>}
    <div className="mc-actions">
      <button type="button" onClick={back}>返回</button>
      {hasFiles && <>
        <button type="button" disabled={busy} onClick={() => {
          try { download(files, base); tell(""); }
          catch { tell("未能下载，请检查本机的下载设置。"); }
        }}>下载对照</button>
        <button className="mc-take" type="button" disabled={busy || !selected.size} onClick={take}>
          {append ? "追加到草稿" : "带回草稿"}{selected.size ? `（${selected.size}）` : ""}
        </button>
      </>}
    </div>
  </section>;
}
