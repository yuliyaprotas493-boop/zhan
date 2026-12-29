import { useEffect, useId, useLayoutEffect, useState, type RefObject } from "react";
import { changeSentence, type Change, type Discussion, type Wording } from "./discussions";
import type { CommissionSource } from "../projectShelf";

const discardWords = () => window.confirm("改词还没保存。确定放弃填写的内容吗？");

export function savedWords(note: Discussion, words: Wording, original?: Discussion): CommissionSource | undefined {
  // A retry can return a newer journal head. Never open an unrelated edit or an old scope.
  if (note.status !== "open" || note.hidePreview || !note.textRevisionReady ||
      note.text !== changeSentence(words) || note.revision !== (original?.revision ?? 0) + 1 ||
      note.original !== (original?.original ?? note.text) || (original && note.id !== original.id)) return;
  return { topicId: note.id, revision: note.revision, text: note.text };
}

function invalid(value: string) {
  if (!value) return "";
  if (value !== value.trim()) return "请去掉开头和结尾的空格。";
  if ([...value].length > 96) return "每栏最多填写 96 个字。";
  if (/["“”「」\\\p{Cc}\p{Cf}\p{Cs}\p{Zl}\p{Zp}]/u.test(value)) return "请填一行文字，去掉双引号、直角引号、反斜线或不可见字符。";
  return "";
}

export function WordFields({ original, draft, busy, error, save, cancel }: {
  original?: string; draft?: RefObject<Change | null>; busy: boolean; error: string;
  save: (pair: Wording) => void; cancel: () => void;
}) {
  const id = useId();
  const [words, set] = useState<Wording>({ before: "", after: "" });
  const dirty = !!(words.before || words.after);
  const issue = invalid(words.before) || invalid(words.after) ||
    (dirty && words.before === words.after ? "新词和原词相同，不会改动文件。" : "");
  const ready = !issue && !!words.before && !!words.after;
  useLayoutEffect(() => {
    if (!draft) return;
    draft.current = dirty ? {kind:"revise", text:changeSentence(words)} : null;
    return () => { draft.current = null; };
  }, [draft, dirty, words]);
  useEffect(() => {
    if (draft) return; // The existing discussion editor handles closing and draft protection.
    const leaving = (event: BeforeUnloadEvent) => {
      if (dirty) { event.preventDefault(); event.returnValue = true; }
    };
    const escape = (event: KeyboardEvent) => {
      if (event.key !== "Escape" || event.isComposing || event.keyCode === 229) return;
      event.preventDefault();
      if (!busy && !event.repeat && (!dirty || discardWords())) cancel();
    };
    window.addEventListener("beforeunload", leaving);
    window.addEventListener("keydown", escape, true);
    return () => {
      window.removeEventListener("beforeunload", leaving);
      window.removeEventListener("keydown", escape, true);
    };
  }, [draft, dirty, busy, cancel]);
  const field = (key: keyof Wording, name: string, example: string) => <label>
    {name}
    <textarea rows={1} autoFocus={key === "before"} disabled={busy} autoComplete="off" spellCheck={false}
      value={words[key]} placeholder={example}
      aria-describedby={id} aria-invalid={!!invalid(words[key])}
      onChange={event => set({...words, [key]:event.currentTarget.value})} />
  </label>;
  return <section className="wish-editor word-fields" aria-label="本机改词" data-protect-draft>
    <h3 className="card-title">本机改词</h3>
    {original && <p className="card-desc">原话会保留在历史里。<bdi>{original}</bdi></p>}
    <p id={id}>只改文件副本，替换全部匹配的文字。不能只改某一行或排除个别位置。</p>
    {field("before", "原词", "例如，售后电话")}
    {field("after", "新词", "例如，服务热线")}
    {issue ? <p role="alert">{issue}</p> : ready &&
      <p role="status">本次要求　<bdi>{changeSentence(words)}</bdi></p>}
    <p className="card-desc">{original && "保存后以这条新要求为准，不沿用原话中的其他条件。"}选好文件后可以逐份核对，授权前不开工。</p>
    {error && <p role="alert">{error}</p>}
    <div className="wish-actions">
      <button type="button" className="btn-ghost" disabled={busy} onClick={() => {
        if (draft || !dirty || discardWords()) cancel();
      }}>取消改词</button>
      <button type="button" className="btn-primary" disabled={!ready || busy}
        onClick={() => save(words)}>{busy ? "正在保存…" : "保存要求并选文件"}</button>
    </div>
  </section>;
}
