// 同一标签页刷新可沿用未确认的编号。只在安全上下文保存摘要，绝不写入目标原文。
const prefix = "stage-e.pending-goal.";
const hex = (bytes: Uint8Array) => Array.from(bytes, (byte) => byte.toString(16).padStart(2, "0")).join("");

export class PendingGoals {
  private readonly memory = new Map<string, string>();

  async claim(text: string) {
    const digest = crypto.subtle && await crypto.subtle.digest("SHA-256", new TextEncoder().encode(text));
    const key = digest ? prefix + hex(new Uint8Array(digest)) : null;
    let id = this.memory.get(text);
    if (!id && key) {
      try {
        const saved = sessionStorage.getItem(key);
        if (saved && /^[a-f0-9]{32}$/.test(saved)) id = saved;
      } catch { /* 浏览器可能禁用存储，退回内存 */ }
    }
    const requestId = id ?? hex(crypto.getRandomValues(new Uint8Array(16)));
    this.memory.set(text, requestId);
    if (key) {
      try { sessionStorage.setItem(key, requestId); } catch { /* 已保留内存副本 */ }
    }
    return {
      requestId,
      release: () => {
        if (this.memory.get(text) !== requestId) return;
        this.memory.delete(text);
        if (key) {
          try { sessionStorage.removeItem(key); } catch { /* 存储不可用 */ }
        }
      },
    };
  }

  clear() {
    this.memory.clear();
    try {
      for (const key of Object.keys(sessionStorage)) {
        if (key.startsWith(prefix)) sessionStorage.removeItem(key);
      }
    } catch { /* 存储不可用 */ }
  }
}
