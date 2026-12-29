import type { V9IntentResult } from "./v9";

export type ChangeDownload = "archive" | "proof" | "trial-copy";

export async function downloadChange(
  gid: string, capsuleSha256: string, trial: string, credential: string, current: () => boolean,
  kind: ChangeDownload = "archive",
): Promise<V9IntentResult> {
  const controller = new AbortController();
  const timer = window.setTimeout(() => controller.abort(), 120000);
  try {
    const headers: Record<string, string> = { "Content-Type": "application/json" };
    if (credential) headers.Authorization = "Bearer " + credential;
    const response = await fetch("/api/stage-e/workspaces/" + encodeURIComponent(gid) + "/" + kind, {
      method: "POST", cache: "no-store", redirect: "error", credentials: "same-origin", headers,
      body: JSON.stringify({ capsuleSha256, trial }), signal: controller.signal,
    });
    if (!response.ok || response.headers.get("content-type") !== "application/zip") {
      return {status: "failed", message: "无法核对当前版本、文件或授权，请刷新后重试。"};
    }
    const data = await response.blob();
    if (!data.size || !current()) return {status: "failed", message: "当前交付已变化，请重新打开。"};
    const link = document.createElement("a");
    link.href = URL.createObjectURL(data);
    link.download = "zhan-" + trial.slice(0, 12) + (kind === "proof" ? "-proof.zip" : kind === "trial-copy" ? "-trial.zip" : ".zip");
    try { link.click(); } finally { window.setTimeout(() => URL.revokeObjectURL(link.href), 1000); }
    return {status: "confirmed", message: kind === "proof" ? "核对包已交给浏览器下载。请保留完整 ZIP，用独审公钥离线核对。" :
      kind === "trial-copy" ? "试用源码已交给浏览器下载。请解压到新目录，打开 project 文件夹。" :
      "已交给浏览器下载，请解压后先看《如何试用》。"};
  } catch {
    return {status: "failed", message: "下载中断，请检查连接后重试。"};
  } finally { window.clearTimeout(timer); }
}
