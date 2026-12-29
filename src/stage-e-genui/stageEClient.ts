// Stage E/F 后端只读客户端：同源请求、会话 cookie 复用、只读产物与执行器状态查看。
// 令牌只保存在内存；会话由后端以 HttpOnly cookie 保存，前端不读取、不存储会话号。
// 这里只发 GET 与 POST /api/stage-e/session（仅签发/复用会话，不调用模型）。

export type StageEBody = Record<string, unknown> & {
  id?: string;
  error?: string;
  workspaces?: { id: string; title: string; statusLabel: string; shape: string }[];
  declaration?: unknown;
  continuity?: { lastHandoffLabel?: string };
};
export type StageERes = { status: number | null; body: StageEBody | null };

/** 有令牌时带 Bearer；没有令牌时不带 Authorization，让浏览器自动携带同源会话 cookie。 */
export async function stageERequest(path: string, token: string, body?: unknown, timeoutMs = 120000, discussionView?:string): Promise<StageERes> {
  const c = new AbortController();
  const t = setTimeout(() => c.abort(), timeoutMs);
  try {
    const headers: Record<string, string> = {};
    if (token) headers.Authorization = "Bearer " + token;
    if (discussionView) headers["X-Zhan-Discussion-View"] = discussionView;
    if (body !== undefined) headers["Content-Type"] = "application/json";
    const r = await fetch(path, {
      method: body === undefined ? "GET" : "POST",
      cache: "no-store",
      credentials: "same-origin",
      signal: c.signal,
      headers,
      body: body === undefined ? undefined : JSON.stringify(body),
    });
    let parsed: StageEBody | null = null;
    try { parsed = await r.json(); } catch { parsed = null; }
    return { status: r.status, body: parsed };
  } catch {
    return { status: null, body: null };
  } finally {
    clearTimeout(t);
  }
}

/** 用已输入的连接密钥换取同源会话 cookie（POST /api/stage-e/session）。失败不影响已建立的 Bearer 连接。 */
export async function issueStageESession(token: string): Promise<boolean> {
  if (!token) return false;
  const r = await stageERequest("/api/stage-e/session", token, {}, 15000);
  return r.status === 200 && r.body?.session === "issued";
}

/** 注销当前同源会话（POST /api/stage-e/session {end:true}）。 */
export async function endStageESession(): Promise<boolean> {
  const r = await stageERequest("/api/stage-e/session", "", { end: true }, 15000);
  return r.status === 200;
}

/** 没有内存令牌时，尝试用同源会话 cookie 读取目标列表；成功说明此前已连接过。 */
export async function probeStageESession(): Promise<StageERes> {
  return stageERequest("/api/stage-e/workspaces", "", undefined, 15000);
}

// EventSource 只复用本机会话，连接密钥永远不写入浏览器请求网址。
export function stageEEventsUrl(): string {
  return "/api/stage-e/events";
}

export type ArtifactRead =
  | { ok: true; path: string; sizeBytes: number; truncated: boolean; content: string }
  | { ok: false; status: number | null; message: string };

/** 只读产物内容：GET /api/stage-e/goals/<goalId>/artifact?path=<相对路径>。 */
export async function readStageEArtifact(goalId: string, path: string, token: string): Promise<ArtifactRead> {
  const url = "/api/stage-e/goals/" + encodeURIComponent(goalId) + "/artifact?path=" + encodeURIComponent(path);
  const r = await stageERequest(url, token, undefined, 30000);
  if (r.status === 200 && r.body && typeof r.body.content === "string") {
    return {
      ok: true,
      path: String(r.body.path ?? path),
      sizeBytes: Number(r.body.sizeBytes ?? 0),
      truncated: Boolean(r.body.truncated),
      content: r.body.content,
    };
  }
  const reason = r.body?.error ? String(r.body.error) : r.status === null ? "连接中断" : "HTTP " + r.status;
  return { ok: false, status: r.status, message: reason };
}

export type ExecutorRunRead =
  | { ok: true; run: StageEBody }
  | { ok: false; status: number | null; message: string };

/** 正式执行器只读状态：GET /api/stage-e/executor/runs/<runId>。前端不从这里提交或继续执行。 */
export async function readExecutorRun(runId: string, token: string): Promise<ExecutorRunRead> {
  const r = await stageERequest("/api/stage-e/executor/runs/" + encodeURIComponent(runId), token, undefined, 30000);
  if (r.status === 200 && r.body) return { ok: true, run: r.body };
  const reason = r.status === 404 ? "没有找到这次执行" : r.body?.error ? String(r.body.error) : r.status === null ? "连接中断" : "HTTP " + r.status;
  return { ok: false, status: r.status, message: reason };
}
