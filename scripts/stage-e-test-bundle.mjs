// 两组 Node 回归都从公开入口加载真实组件。临时产物与项目依赖、用户数据分开。
import { mkdtemp, readFile, rm } from "node:fs/promises";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { after } from "node:test";
import { pathToFileURL } from "node:url";
import { rolldown } from "rolldown";

const out = await mkdtemp(join(tmpdir(), "stage-e-test-"));
after(() => rm(out, { recursive: true, force: true }));

export async function stageETestModule(entry) {
  const file = join(out, entry + ".mjs");
  const external = entry === "renderer.tsx" ? ["react", "react/jsx-runtime"] : [];
  const bundle = await rolldown({
    input: join(import.meta.dirname, "../src/stage-e-genui", entry),
    platform: "node",
    // 服务端渲染与测试程序共用同一份 React。
    external,
    plugins: [{
      name: "stage-e-inline-css",
      async load(id) {
        // Vite 的 ?inline 导入返回样式文本。原件缺失时仍然让构建失败。
        if (id.endsWith(".css?inline")) {
          return { code: await readFile(id.slice(0, -"?inline".length), "utf8"), moduleType: "text" };
        }
      },
    }],
  });
  try {
    const paths = Object.fromEntries(external.map((id) => [id, import.meta.resolve(id)]));
    await bundle.write({ file, format: "esm", paths });
  } finally {
    await bundle.close();
  }
  return import(pathToFileURL(file).href);
}
