import { useRef, useState, type Dispatch, type SetStateAction, type ClipboardEvent } from "react";
import type { Inputs, Entry } from "../../../src/stage-e-genui/whatIf";
import { archive, reopen } from "../../../src/stage-e-genui/materialArchive";

export function save(file: Blob, name: string) {
  const link = document.createElement("a");
  link.href = URL.createObjectURL(file);
  link.download = name;
  document.body.append(link);
  link.click();
  link.remove();
  setTimeout(() => URL.revokeObjectURL(link.href), 2000);
}
export const blank = (): Entry => ({name:"", source:"", upfront:"0", monthly:"0", exit:"0"});
type Props = {value: Inputs; update: Dispatch<SetStateAction<Inputs>>; invalid: string; show: () => void};
const amounts = [["upfront","一次性费用"],["monthly","每月费用"],["exit","退出费用"]] as const;

export function Editor({value, update, invalid, show}: Props) {
  const {entries} = value;
  const picker = useRef<HTMLInputElement>(null);
  const [opening, setOpening] = useState(false);
  const [loaded, loadedAt] = useState<{before:Inputs; after:Inputs}>();
  const [last, message] = useState<{at:Inputs; text:string}>();
  const notice = last?.at === value ? last.text : "";
  const announce = (text:string) => message({at:value,text});
  const paste = (e:ClipboardEvent<HTMLInputElement>) => {
    if (/[\r\n]/.test(e.clipboardData.getData("text/plain"))) {
      e.preventDefault();
      announce("没有粘贴多行内容。请一次输入一个数值。");
    } else announce("");
  };
  const load = async (zip: File) => {
    setOpening(true);
    try {
      const next = await reopen(zip);
      // Opening the same file twice must not erase the owner's pre-import draft.
      if (loaded?.after === value && JSON.stringify(value) === JSON.stringify(next)) {
        announce("");
        return;
      }
      update(current => current === value ? next : current);
      loadedAt({before:value, after:next});
      announce("");
    } catch { announce("本次未载入，仍保留当前草稿。请选择本页下载的完整报价 ZIP 原件。"); }
    finally { setOpening(false); }
  };
  const change = (index: number, diff: Partial<Entry>) =>
    update(v => ({...v, entries:v.entries.map((o,i) => i===index ? {...o,...diff} : o)}));
  return <section className="block editor" aria-label="编辑报价">
    <div className="editor-intro">
      <div><h2>改成你的数字</h2>
        <p>以下为试算草稿。金额用元表示，最多两位小数。刷新即清空，可下载报价文件留存。</p></div>
      <span className="stage tag-draft">仅试算 · 未送独审</span>
    </div>
    <div className="action-row restore">
      <input ref={picker} hidden type="file" accept=".zip,application/zip" aria-label="选择报价文件"
        onChange={e => {const file = e.currentTarget.files?.[0]; e.currentTarget.value = ""; if (file) void load(file);}}/>
      <button type="button" disabled={opening} onClick={() => picker.current?.click()}>
        {opening ? "正在读取…" : "打开上次的报价文件"}</button>
      {loaded && loaded.after === value ? <>
        {!notice && <span role="status">已打开 {entries.length} 份报价，尚未独审。</span>}
        <button type="button" onClick={() => {update(loaded.before); loadedAt(undefined); announce("");}}>撤销打开</button>
      </> : <span>仅支持本页下载的 ZIP，打开后替换当前草稿。</span>}
    </div>
    {notice && <p className="error" role="alert">{notice}</p>}
    <div className="fields limits">
      {([["budget","总预算（元）"], ["min","最短月数"], ["max","最长月数"]] as const).map(([key,title]) =>
        <label key={key}>{title}<input autoComplete="off" spellCheck={false} inputMode={key==="budget"?"decimal":"numeric"}
          onPaste={paste} value={value[key]}
          onChange={e => update({...value, [key]:e.currentTarget.value})}/></label>)}
    </div>
    {entries.map((row, i) => <fieldset key={i} className="quote-row">
      <legend>方案 {i+1}</legend>
      <div className="fields">
        <label>方案名<input value={row.name} placeholder="给方案起个名字" autoComplete="off"
          onChange={e => change(i, {name:e.currentTarget.value})}/></label>
        {amounts.map(([id,title]) => <label key={id}>{title}<input inputMode="decimal" onPaste={paste}
          autoComplete="off" value={row[id]} onChange={e => change(i, {[id]:e.currentTarget.value})}/></label>)}
        <label>报价依据<input value={row.source} placeholder="例如，六月报价单" autoComplete="off"
          onChange={e => change(i, {source:e.currentTarget.value})}/></label>
        <button className="minor" aria-label={`移除方案 ${i+1}`} disabled={entries.length<=2} type="button"
          onClick={() => update({...value, entries:entries.filter((_,j) => j!==i)})}>移除</button>
      </div>
    </fieldset>)}
    {invalid && <p role="alert" className="error">{invalid}</p>}
    <div className="action-row">
      <button type="button" disabled={entries.length>=32} onClick={() => update({...value,entries:[...entries,blank()]})}>＋ 添加方案</button>
      <button type="button" disabled={!!invalid} onClick={() => save(archive(value), "绽-试算材料.zip")}>下载报价文件</button>
      <button type="button" className="primary" disabled={!!invalid} onClick={show}>看试算结果 ↓</button>
    </div>
    <details className="help"><summary>怎样把报价带回《绽》？</summary>
      <p>只使用本人准备的非敏感样例。下载的压缩包只含预算和报价，不附带批准、购买或签收。解压到独立的空目录，再到 Linux 本机包的 zhan-local 目录启动新的演练，替换其中两处路径。</p>
      <pre>python3 start.py --compare-costs --sample-dir "/报价目录" --data "/新的演练目录" --browser</pre>
      <p>可在 V9 输入“帮我比较这几种方案的总成本”。默认没有签署人，会停在待审。个人试算和已签的演练报告相互独立。</p>
    </details>
  </section>;
}
