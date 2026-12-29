export type V9Mode =
  | "idle"
  | "wheel"
  | "voice"
  | "drawer"
  | "input"
  | "sheet"
  | "ai_book";

export type V9Space = "decisions" | "tasks" | "deliverables" | "global";

/** 决策回执：后端确认 / 仅本机 / 失败 / 结果未知，四者不得混报。 */
export interface V9IntentResult {
  canDiscuss?: boolean;
  status: "confirmed" | "local-only" | "failed" | "unknown";
  message: string;
}
export type V9Theme = "light" | "dark" | "paper";
export type V9Density = "comfortable" | "compact";
export type V9Layout = "flow" | "bento" | "compact";
export type V9QuoteKind = "decision" | "task" | "deliverable" | "create";

export interface V9Clause {
  id: string;
  text: string;
  keep: boolean;
}

export interface V9DecisionOption {
  key: string;
  label: string;
  note: string;
}

export interface V9Decision {
  id: string;
  title: string;
  summary: string;
  options: V9DecisionOption[];
  selected: string;
  clauses: V9Clause[];
  committed: string | null;
  held?: boolean;
  /** Optional Stage E backend action prefix (e.g., decisionId from WorkbenchView) */
  remoteId?: string;
  kind?: "approval" | "question";
  prompt?: string;
}

export interface V9Task {
  id: string;
  title: string;
  summary: string;
  status: "doing" | "pending" | "done";
  /** 后端没给进度就不填，界面不猜百分比。 */
  progress?: number;
  statusLabel?: string;
  due?: string;
  steps?: string[];
  execution?: string[];
  remoteId?: string;
  backendStatus?: string;
}

export interface V9Deliverable {
  id: string;
  title: string;
  summary: string;
  metric: string;
  tag?: string;
  body?: string;
  sections?: { title: string; lines: string[] }[];
}

export interface V9QuoteAttachment {
  kind: V9QuoteKind;
  title: string;
}

export interface V9ChatMessage {
  id: string;
  role: "user" | "ai";
  text: string;
  time: string;
  attachments?: V9QuoteAttachment[];
  quote?: string | null;
  reactions?: string[];
}

export interface V9ChatThread {
  id: string;
  title: string;
  messages: V9ChatMessage[];
  updatedAt: number;
}

export interface V9Prefs {
  /** Only an explicit choice overrides the system appearance. */
  theme?: V9Theme;
  density: V9Density;
  layout: Record<V9Space, V9Layout>;
}

export interface V9ReturnOrigin {
  space: V9Space;
  scrollTop: number;
}

export interface V9SheetTarget {
  kind: V9QuoteKind | "discussion";
  id: string;
  costMonths?: number;
}
