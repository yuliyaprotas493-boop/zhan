import { stageERequest } from "../stageEClient";
import { conversationClient } from "./conversationClient";

export type Member = { id: string; name: string; purpose: string; status: string; receipts?: number };
type Seat = Member & { available?: boolean; founder: string; founderName: string; holder: string | null; reserved: string | null; incumbent: string | null };
type Position = Pick<Seat, "id" | "name">;
export type Department = {groupKey:string;people:string[];title:string;purpose:string};
export type Directory = { development?: boolean; bots: Member[]; operators: Member[]; seats: Seat[]; principles: string[]; groups?:Department[] };

// Filter the public row titles only. Names are not unique, even within a group.
export function filterDirectory(directory: Directory, query: string): Directory {
  const term = query.trim();
  if (!term) return directory;
  const matches = (member: Member) => member.name.includes(term);
  return {
    ...directory,
    seats: directory.seats.filter(matches),
    bots: directory.bots.filter(matches),
    operators: directory.operators.filter(matches),
  };
}

export type Activity = {
  goalId: string; title: string; role: string; reason: string; state: string;
  proposal?: {model: string | null; tokens: number | null; durationMs: number | null; unsettled: number};
  collaborators: string[]; receipts: number; errors: number; steps: number | null; lastReceiptAt: string | null;
};
export type Action = "appoint" | "move" | "pause" | "resume" | "release" | "rename";
export type Office = {
  version: string; status: string; current: Position | null; choices: Position[]; actions: Action[];
  history: {action: Action; at: string; seat: Position | null; previous: Position | null}[];
};
export type Profile = Member & {
  development?: boolean; roles?: string[]; identity?: string;
  current: Activity[]; history: Activity[]; steps: number | null;
  experienceReviews?: { goalId: string; count: number }[];
  experiences: {candidate: number; confirmed: number}; office: Office | null;
};

const base = "/api/stage-e/members";

export function membersClient(token: () => string, discussionView?:string) {
  return {
    rooms: conversationClient(token,discussionView),
    async crew(body?:unknown) {
      return stageERequest("/api/stage-e/dialogue/crew",token(),body,30000,discussionView);
    },
    async orcaLanes(body:unknown) {
      return stageERequest("/api/stage-e/dialogue/lanes",token(),body,30000,discussionView);
    },
    async channelDesk(body?:unknown) {
      const path = "/api/stage-e/channel-desk" + (body === undefined ? "" : "/decide");
      const r = await stageERequest(path, token(), body, 15000);
      if (r.status===200 && r.body?.version===1 && r.body.actionAllowed===false && r.body.liveDispatch===false)
        return r.body;
      if (r.status===401 || r.status===403) throw new Error("当前空间已停止提供频道记录。");
      throw new Error(r.status===409 && typeof r.body?.error==="string" && /[一-龥]/.test(r.body.error)
        ? r.body.error : "频道记录暂时读不到，请重新核对。");
    },
    async directory(): Promise<Directory | null> {
      const {body, status} = await stageERequest("/api/stage-e/directory", token());
      if (status !== 200 || !Array.isArray(body?.bots) || !Array.isArray(body?.operators)
          || !Array.isArray(body?.seats) || !Array.isArray(body?.principles)) return null;
      return { bots: body.bots, operators: body.operators, seats: body.seats, principles: body.principles,
        ...(Array.isArray(body.groups) ? {groups:body.groups} : {}),
        ...(body.development === true ? {development: true} : {}) };
    },
    async profile(id: string): Promise<Profile | null> {
      const {status, body} = await stageERequest(base + "/" + encodeURIComponent(id), token());
      if (status !== 200 || body?.id !== id || !Array.isArray(body.current) || !Array.isArray(body.history)
          || !body.experiences) return null;
      return body as Profile;
    },
    async change(id: string, version: string, action: Action, seatId?: string, name?: string) {
      const {status, body} = await stageERequest(base + "/" + encodeURIComponent(id) + "/office", token(),
        { version, action, seatId, name, requestId: crypto.randomUUID() });
      if (status === 200 && body?.applied === true) return "变更已记录。";
      if (status === null || status === 503) return "结果待核对，请先刷新任期记录。";
      if (status === 403) return "管理授权已失效。";
      if (action === "rename") return "请检查当前档案，并使用与其他成员不同的名字。";
      return "任期或可选席位已变更，请核对最新记录。";
    },
  };
}

export type MembersClient = ReturnType<typeof membersClient>;
