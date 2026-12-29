export type Material = { name: string; lines: string[] };
export type Difference = { kind: "新增" | "删除" | "变更"; before?: number; after?: number };

export const materialTypes = ".txt,.md,.markdown,.csv";
export const sizeHint = "每份最多 256 KB、2000 行，每行最多 4096 个字符。";

function parseLines(file: File, bytes: ArrayBuffer) {
  let text: string;
  try {
    text = new TextDecoder("utf-8", { fatal: true }).decode(bytes);
  } catch {
    throw new Error(`「${file.name}」无法按 UTF-8 读取，请另存为 UTF-8 文本后重选。`);
  }
  if (/[\u0000-\u0008\u000b\u000c\u000e-\u001f]/.test(text))
    throw new Error(`「${file.name}」含有非文本内容，请另存为纯文本后重选。`);
  // Preserve spaces, blank lines and a final newline. CRLF and LF have the same meaning here.
  const lines = text === "" ? [] : text.split(/\r\n?|\n/, 2001);
  if (lines.length > 2000 || lines.some(line => [...line].length > 4096))
    throw new Error(`「${file.name}」太长，未进行截取。请分段对照。${sizeHint}`);
  return lines;
}

/** Decode one file after the caller has checked its type and size. */
export async function readMaterial(file: File): Promise<Material> {
  const bytes = await file.arrayBuffer().catch(() => {
    throw new Error(`无法读取「${file.name}」，请确认它仍在本机后重选。`);
  });
  const name = file.name.replace(/[\r\n\t]/g, " ");
  return { name, lines: parseLines(file, bytes) };
}

export async function readMaterials(files: File[]): Promise<Material[]> {
  if (files.length < 2 || files.length > 6) throw new Error("请一次选择 2 至 6 份材料。");
  // Validate the complete selection before reading any contents.
  for (const file of files) {
    if (!materialTypes.split(",").includes(file.name.slice(file.name.lastIndexOf(".")).toLowerCase()))
      throw new Error(`「${file.name}」格式不支持，请选择 TXT、Markdown 或 CSV 文件。`);
    if (file.size > 256 * 1024)
      throw new Error(`「${file.name}」太大，请分段对照。${sizeHint}`);
  }
  const materials: Material[] = [];
  for (const file of files) materials.push(await readMaterial(file));
  return materials.map(({ name, lines }, index) => ({
    name: materials.some((m, i) => i !== index && m.name === name) ? `${name}（第 ${index + 1} 份）` : name,
    lines,
  }));
}

/** Longest common subsequence of whole lines. Tie-breaking is stable for repeated lines.
 * The input bound caps each comparison at 2001² two-byte cells.
 * Between matches, pair lines by position without inferring a semantic relationship.
 */
export function compareLines(before: string[], after: string[]): Difference[] {
  let n = before.length, m = after.length, origin = 0;
  while (origin < n && origin < m && before[origin] === after[origin]) origin++;
  while (n > origin && m > origin && before[n - 1] === after[m - 1]) { n--; m--; }

  // Avoid comparing the same long lines millions of times.
  const ids = new Map<string, number>();
  const left = before.map(line => {
    if (!ids.has(line)) ids.set(line, ids.size + 1);
    return ids.get(line)!;
  });
  const right = after.map(line => ids.get(line) ?? 0);
  const width = m - origin + 1;
  const lcs = new Uint16Array((n - origin + 1) * width);
  if (right.some(id => id !== 0)) {
    for (let a = n - 1; a >= origin; a--) {
      let k = (a - origin + 1) * width - 2;
      for (let b = m - 1; b >= origin; b--, k--)
        lcs[k] = left[a] === right[b] ? 1 + lcs[k + width + 1] : Math.max(lcs[k + width], lcs[k + 1]);
    }
  }
  let i = origin, j = origin;
  const rows: Difference[] = [];
  while (i < n || j < m) {
    let a = i, b = j;
    while (i < n && j < m && left[i] !== right[j]) {
      const k = (i - origin) * width + j - origin;
      if (lcs[k + width] >= lcs[k + 1]) i++;
      else j++;
    }
    if (i === n) j = m;
    if (j === m) i = n;
    while (a < i && b < j) rows.push({ kind: "变更", before: a++, after: b++ });
    while (a < i) rows.push({ kind: "删除", before: a++ });
    while (b < j) rows.push({ kind: "新增", after: b++ });
    // The next two lines match, or both files are exhausted.
    i++; j++;
  }
  return rows;
}

export function formatComparison(base: Material, other: Material, rows: Difference[]) {
  const text = [`基准：${base.name}`, `对照：${other.name}`];
  if (!rows.length) text.push("逐行内容相同。");
  for (const { kind, before, after } of rows) {
    text.push(`【${kind}】`);
    if (before !== undefined) text.push(`基准 第 ${before + 1} 行：${base.lines[before]}`);
    if (after !== undefined) text.push(`对照 第 ${after + 1} 行：${other.lines[after]}`);
  }
  return text.join("\n");
}

/** Only match literal text on the two changed lines. Keep the original difference
 * numbers across searches so filtering can't move a checkbox to another row. */
export function searchDifferences(rows: Difference[], base: Material, other: Material, query: string) {
  const term = query.trim();
  const pattern = term ? new RegExp(term.replace(/[.*+?^${}()|[\]\\]/g, "\\$&"), "iu") : undefined;
  const numbers: number[] = [];
  rows.forEach(({ before, after }, i) => {
    if (!pattern || (before !== undefined && pattern.test(base.lines[before])) ||
        (after !== undefined && pattern.test(other.lines[after]))) numbers.push(i + 1);
  });
  return { pattern, numbers };
}

export type PickedDifference = { base: number; other: number; row: Difference };

export function selectedComparison(files: Material[], picked: Iterable<PickedDifference>) {
  const groups = new Map<string, { a: Material; b: Material; rows: Difference[] }>();
  for (const { base, other, row } of picked) {
    const key = base + "-" + other;
    if (!groups.has(key)) groups.set(key, { a: files[base], b: files[other], rows: [] });
    groups.get(key)!.rows.push(row);
  }
  if (!groups.size) return "";
  return "材料对照（所选字面差异）\n" +
    [...groups.values()].map(({ a, b, rows }) => formatComparison(a, b, rows)).join("\n\n");
}
