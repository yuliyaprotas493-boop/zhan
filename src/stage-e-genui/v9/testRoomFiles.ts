import { browseFiles, listFiles, previewFile, quoteLines, searchFiles } from "./roomFileIndex.ts";

function check(ok: boolean, reason: string) {
  if (!ok) throw new Error(reason);
}
async function rejects(action: () => unknown, reason: string) {
  try { await action(); } catch { return; }
  throw new Error(reason);
}
const opened: string[] = [];
function file(path: string, value: BlobPart = "", type = "") {
  const result = new File([value], path.split("/").at(-1)!, { type });
  if (path.includes("/")) Object.defineProperty(result, "webkitRelativePath", { value: path });
  const read = result.arrayBuffer.bind(result);
  result.arrayBuffer = () => { opened.push(path); return read(); };
  return result;
}

const a = file("材料/售后/说明.md", "\ufeff售后\r\n 7 天 \n\n方式 A");
const b = file("材料/售后/邮件/模板.txt", "方式 b");
const c = file("材料/售后补充/说明.md", "方式 c");
const d = file("材料/清单.CSV", "项目,数量", "text/csv");
const invalid = file("材料/售后/损坏.txt", Uint8Array.of(255));
const ignored = [
  file("材料/.env"), file("材料/.ssh/a.txt"), file("材料/secret.TXT"), file("材料/凭据/说明.md"),
  file("材料/程序.exe"), file("材料/图片.txt", "", "image/png"), file("材料/超大.md", "x".repeat(262145)),
  file("材料/../说明.md"), file("材料/文稿.env.txt"), file("材料/node_modules/包/readme.md"),
];
const { items, skipped } = listFiles([a, b, c, d, invalid, ...ignored]);
check(items.length === 5 && skipped === ignored.length && !opened.length, "目录元数据过滤不能读取内容");
check(items[0].name !== items[2].name && !items[0].name.includes("/"), "重名区分，不泄漏路径");
const root = browseFiles(items, "材料", "");
check(root.folders.join() === "售后,售后补充" && root.files[0].file === d, "目录层级");
const folder = browseFiles(items, "材料/售后", "模板.TXT");
check(folder.files.length === 1 && folder.files[0].file === b && folder.scope.length === 3 &&
  opened.length === 0, "按名查找覆盖子目录，不误查同前缀目录");
const matches = await searchFiles(folder.scope, "方式", new AbortController().signal);
check(matches.skipped === 1 && matches.results.size === 2 && matches.results.get(items[0])?.join() === "3" &&
  opened.length === 3 && !opened.includes(c.webkitRelativePath), "范围内全文搜索和编码失败");
const quote = quoteLines(items[0].name, await previewFile(items[0]), new Set([3, 0, 1]));
check(quote === "《说明.md（第 1 份）》第 1–2 行\n> 售后\n>  7 天 \n\n《说明.md（第 1 份）》第 4 行\n> 方式 A", "原始行号、空格和非连续引文");
const before = opened.length;
await rejects(() => searchFiles(root.scope, "方式", AbortSignal.abort()), "取消后应停止读取");
await rejects(() => listFiles(Array(401).fill(a)), "初始数量限制");
await rejects(() => listFiles(Array(121).fill(a)), "可浏览数量限制");
await rejects(() => listFiles(Array(25).fill(file("文.txt", "x".repeat(262144)))), "总量限制");
await rejects(() => listFiles(ignored), "无可读文件");
check(before === opened.length, "校验失败或取消后不读取内容");
await rejects(() => previewFile(listFiles([file("内容.md", "password=示意")]).items[0]), "跳过疑似凭据");
await rejects(() => previewFile(items[4]), "无效编码");
console.log("目录筛选、按名与正文查找、取消、引用、敏感项及规模限制通过。");
