// 独立入口：优先连接统一 Stage E 工作台服务；服务不存在时退回第 4 路 /api/goal-control 模式。
import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { stageERequest } from "./stageEClient";
import { StageEEntry } from "./WorkbenchApp";

async function start() {
  if (location.hash.startsWith("#launch=")) {
    const code = location.hash.slice(8);
    history.replaceState(null, "", location.pathname + location.search);
    if (location.hostname === "127.0.0.1" && /^[A-Za-z0-9_-]{43}$/.test(code))
      await stageERequest("/api/stage-e/launch", "", { code }, 10000);
  }
  createRoot(document.getElementById("root")!).render(<StrictMode><StageEEntry /></StrictMode>);
}
void start();
