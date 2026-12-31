import "./scripts/check-v9-design.mjs";
// 第 4 路独立构建配置：只构建 stage-e-genui.html，不改动仓库既有 vite.config.ts。
import { defineConfig } from "vite";
import { resolve } from "path";

const stageEApiTarget = (globalThis as unknown as { process?: { env?: Record<string, string | undefined> } }).process?.env?.STAGE_E_API_TARGET || "http://127.0.0.1:18765";

const root = resolve(".");
export default defineConfig({
  root,
  base: "./",
  build: {
    outDir: resolve(root, "dist-stage-e-genui"),
    emptyOutDir: true,
    copyPublicDir: false,
    rollupOptions: { input: resolve(root, "stage-e-genui.html") },
  },
  // 本地联调：/api 同源转发到本机 Stage E/F 后端（默认 127.0.0.1:18765）。不改写 Host，保证同源校验与会话 cookie。
  server: { proxy: { "/api": { target: stageEApiTarget, changeOrigin: false } } },
  preview: { proxy: { "/api": { target: stageEApiTarget, changeOrigin: false } } },
});
