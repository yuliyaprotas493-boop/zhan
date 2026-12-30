import { materialTypes, readMaterial } from "./materialDiff.ts";

export type RoomFile = { file: File; name: string; folder: string };
export type FileSearch = { results: Map<RoomFile, number[]>; skipped: number };
export const selectionHint = "一次最多选 400 项，其中可浏览的文本最多 120 份、合计不超过 6 MB。";
const restricted = /(?:node_modules|__MACOSX|private[ _-]?key|api[ _-]?key|access[ _-]?key|password|passwd|credential|secret|token|id_rsa|id_ed25519|\.env\b|私钥|密钥|密码|口令|凭据|令牌)/i;
const controls = /[\\:\u0000-\u001f\u007f\u202a-\u202e\u2066-\u2069]/;

export function canPreviewFile(file: File) {
  const path = file.webkitRelativePath || file.name;
  const parts = path.split("/");
  return path.length <= 500 && parts.length <= 16 && parts.at(-1) === file.name &&
    parts.every(p => p.trim() && !p.trim().startsWith(".") && !controls.test(p) && !restricted.test(p)) &&
    materialTypes.split(",").includes(file.name.slice(file.name.lastIndexOf(".")).toLowerCase()) &&
    // Browsers may label a Markdown or CSV upload as generic binary.
    // The extension, exact UTF-8 bytes and private fields are checked separately.
    (!file.type || /^(text\/|application\/(?:csv|vnd\.ms-excel|octet-stream)$)/i.test(file.type)) &&
    file.size <= 256 * 1024;
}

// FileList can be very large. Bound it before copying it or opening a single file.
export function listFiles(picked: ArrayLike<File>) {
  if (picked.length > 400) throw new Error(selectionHint + "请缩小选择范围。");
  const files = Array.from(picked).filter(canPreviewFile);
  if (files.length > 120 || files.reduce((n, f) => n + f.size, 0) > 6 * 1024 * 1024)
    throw new Error(selectionHint + "请缩小选择范围。");
  if (!files.length) throw new Error("没有可浏览的文本。已跳过隐藏项、疑似凭据、格式不符或过大的文件。");
  const items: RoomFile[] = files.map((file, i) => {
    const duplicate = files.some((f, n) => n !== i && f.name === file.name);
    const folder = (file.webkitRelativePath || "").split("/").slice(0, -1).join("/");
    return { file, folder, name: duplicate ? `${file.name}（第 ${i + 1} 份）` : file.name };
  });
  return { items, skipped: picked.length - items.length };
}

export function browseFiles(items: RoomFile[], folder: string, query: string) {
  const term = query.trim().toLowerCase();
  const prefix = folder ? folder + "/" : "";
  const folders = new Set<string>();
  const files: RoomFile[] = [], scope: RoomFile[] = [];
  for (const item of items) {
    if (item.folder !== folder && !item.folder.startsWith(prefix)) continue;
    scope.push(item);
    if (term) {
      if (item.file.name.toLowerCase().includes(term)) files.push(item);
    } else if (item.folder === folder) files.push(item);
    else folders.add(item.folder.slice(prefix.length).split("/")[0]);
  }
  return { scope, files, folders: [...folders] };
}

export async function previewFile(item: RoomFile) {
  if (!canPreviewFile(item.file)) throw new Error("请另选可浏览的文本文件。");
  const { lines } = await readMaterial(item.file);
  if (lines.some(line => /-----BEGIN [\w ]*PRIVATE KEY-----|["']?(?:password|api[_-]?key|access[_-]?token|secret)["']?\s*[:=]\s*\S+/i.test(line)))
    throw new Error("文件可能包含凭据，已跳过。请先移除敏感内容。");
  return lines;
}

// Search only on explicit request. Keep line numbers rather than a second copy of each file.
export async function searchFiles(scope: RoomFile[], query: string, signal: AbortSignal): Promise<FileSearch> {
  const results = new Map<RoomFile, number[]>();
  const term = query.trim().toLowerCase();
  let skipped = 0;
  if (term) for (const item of scope) {
    if (signal.aborted) throw new Error("已停止读取。");
    try {
      const lines = await previewFile(item);
      const hits = lines.flatMap((line, i) => line.toLowerCase().includes(term) ? [i] : []);
      if (hits.length) results.set(item, hits);
    } catch { skipped++; }
  }
  if (signal.aborted) throw new Error("已停止读取。");
  return { results, skipped };
}

/** Keep the original order and spacing, cite discontiguous excerpts separately. */
export function quoteLines(name: string, lines: string[], selected: Set<number>) {
  const excerpts: string[] = [];
  for (let i = 0; i < lines.length; i++) {
    if (!selected.has(i)) continue;
    const start = i;
    while (selected.has(i + 1) && i + 1 < lines.length) i++;
    const range = start === i ? String(i + 1) : `${start + 1}–${i + 1}`;
    excerpts.push(`《${name}》第 ${range} 行\n` + lines.slice(start, i + 1).map(line => "> " + line).join("\n"));
  }
  return excerpts.join("\n\n");
}
