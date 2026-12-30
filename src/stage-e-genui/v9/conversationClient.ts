import { stageERequest } from "../stageEClient";
import type { Department, Member } from "./membersClient";
import type { DocumentRef } from "./seatDocuments";
import type { LessonReference } from "./memberLessons";

export type Kind = "direct" | "group" | "swarm";
export type ReplyMode = "ask" | "roundtrip" | "named" | "each" | "relay" | "brief" | "note" | "lookup";
type Job = {actor:string; state:"queued"|"running"|"answered"|"unknown"|"cancelled"};
export type Reply = Job & {name:string; job:number; model:string; at:number|null; text?:string;unread?:boolean;
  assignment?:string; sameAs?:string; overLength?:string; conflicts?:string[];
  contextMeter?:{window:number; included:number; required:number; shortened:number; omitted:number;
    answerDepth?:"brief"|"detailed";answerDepthUsed?:boolean;answerDepthSkip?:"instruction"|"space";
    preferenceUsed?:boolean;lessonUsed?:boolean;excerptUsed?:boolean;excerptDeltaBytes?:number;excerptAdded?:number;
    excerptSkip?:"no_saving";replaced?:number;documentUsed?:boolean;document?:string;documentRevision?:number};
  calculation?:string;
  totals?:{calculation:string;note:string;attention:boolean;scope?:"final"|"balance";proposal?:string};
  prompt?:number; completion?:number; elapsedMs?:number; threads?:number};
export type Quote = {turn:string; actor:string; name:string; text:string};
export type MessageMark = {version:number; saved:boolean; rating:""|"useful"|"check"};
export type Origin = {room:string;turn:number;actor:string};
export type Turn = {id:string; turn:number; at:number; mode:ReplyMode; text:string; quote:Quote|null;
  record:string|null; replies:Reply[]; marks?:Record<string,MessageMark>; origin?:Origin; transfer?:true};
export type Topic = {id:string; kind:Kind; title:string; people:string[]; revision:number};
export type Room = Topic & {latest:string; updated:number; topic:string; preview:string; goal?:string|null;
  lead:string; boardVersion:number; todoCount:number;unread:number;firstUnread:number|null;
  plan?:string|null;groupKey?:string;branch?:true;
  alias:string; pinned:boolean; archived:boolean; labelVersion:number;
  by:string|null; mode:ReplyMode|"new"; jobs:Job[]};
export type LabelUpdate = Pick<Room,"alias"|"pinned"|"archived"|"labelVersion"|"revision"> & {room:string};
export function labels(room:Room, changes:Partial<Pick<Room,"alias"|"pinned"|"archived">>):LabelUpdate {
  return {room:room.id,revision:room.revision,labelVersion:room.labelVersion,
    alias:room.alias,pinned:room.pinned,archived:room.archived,...changes};
}
export type Usage = {alternate?:string; dual?:boolean; routes?:Record<string,{model:string|null; backupUsed:boolean}>;
  model:string|null; available:string|null; ceiling:number; revision:string; threads:number;
  limit:number; used:number; remaining:number; reserved:number;
  unknown:number; running:number; answered:number; prompt:number; completion:number};
export type Summary = {rooms:Room[]; usage:Usage};
export type Hit = {room:string; turn:number; at:number; author:string; excerpt:string};
export type Matches = {hits:Hit[];next:number|null};
type Transcript = {room:string; turns:Turn[]; usage:Usage};
export type Post = Omit<Topic,"id"> & {room:string; requestId:string; mode:ReplyMode; text:string; connection?:string; lead?:string;
  to:string|string[]|null; quote:Pick<Quote,"turn"|"actor">|null;origin?:Origin;planOnly?:true;document?:DocumentRef;lesson?:LessonReference};

export const active = (job: Job) => job.state === "queued" || job.state === "running";
export const available = (person:Member) => ["candidate", "active"].includes(person.status);
export function titleOf(room:Topic & {alias?:string}, people:Member[]) {
  return room.alias || (room.kind === "direct" ? people.find(p => p.id === room.people[0])?.name ?? "成员" : room.title);
}
export function asTopic(room:Topic):Topic {
  const {id, kind, title, people, revision} = room;
  return {id, kind, title, people, revision};
}
export function newTopic(people:string[], kind:Kind="direct", title=""):Topic {
  return {id:crypto.randomUUID(), kind, title, people, revision:0};
}
export class ConversationError extends Error {
  constructor(message:string, readonly denied=false, readonly uncertain=false, readonly conflict=false) { super(message); }
}

export type RoomTool = "templates"|"activity"|"device"|"skills"|"marks"|"board"|"seen"|"preferences"|"transfers"|"routines"|"funding"|"context"|"sources"|"feishu"|"issues"|"documents"|"handoffs"|"jobs"|"evidence"|"audit"|"replay"|"lessons"|"attention"|"incidents"|"approvals"|"snapshots"|"goals";
export function conversationClient(token: () => string, discussionView?:string) {
  const request=(path:string,auth:string,body?:unknown,ms?:number)=>stageERequest(path,auth,body,ms,discussionView);
  async function read<T>(suffix:string, body?:Post|LabelUpdate|{requestId:string}|{room:string;title:string;people:string[]}|
    Pick<Department,"groupKey"|"people">|{goal:string;actor:string}):Promise<T> {
    const r = await request("/api/stage-e/dialogue"+suffix, token(), body, 15000);
    if (r.status === 403 || r.status === 401)
      throw new ConversationError("当前空间的对话权限已失效。",true,!!body && "mode" in body);
    if (r.status === 409 && typeof r.body?.error === "string" && /[一-龥]/.test(r.body.error))
      throw new ConversationError(r.body.error);
    if (r.status !== 200 || r.body?.version !== 1 || r.body?.actionAllowed !== false || !r.body.usage ||
        (suffix && !["/stop","/group","/organize"].includes(suffix) || body && "mode" in body ? !Array.isArray(r.body.turns) : !Array.isArray(r.body.rooms)))
      throw new ConversationError(body ? "还不能确认结果，请核对原话题。" : "暂时读不到对话，请重新连接。",false,!!body);
    return r.body as T;
  }
  return {
    async search(query:string, before?:number, room?:string):Promise<Matches> {
      const r = await request("/api/stage-e/dialogue/search",token(),{query,before,room},15000);
      if (r.status === 200 && r.body?.version === 1 && r.body.actionAllowed === false &&
          Array.isArray(r.body.hits) && (r.body.next === null || typeof r.body.next === "number"))
        return {hits:r.body.hits,next:typeof r.body.next === "number" ? r.body.next : null};
      throw new ConversationError("暂时查不到对话记录，请重试。",r.status === 403 || r.status === 401);
    },
    async readTool(tool:RoomTool, body?:unknown) {
      const r = await request("/api/stage-e/dialogue/"+tool,token(),body,tool==="snapshots"?60000:tool==="goals"?30000:15000);
      if (r.status === 200 && r.body?.actionAllowed === false) return r.body;
      throw new ConversationError(r.status === 409 && r.body?.error && /[一-龥]/.test(r.body.error) ?
        r.body.error : "暂时无法核对记录，请刷新查看。",r.status === 403 || r.status === 401,false,r.status===409);
    },
    async connect(usage:Usage, limit:number) {
      const r = await request("/api/stage-e/dialogue/connection",token(),
        {model:usage.available,revision:usage.revision,limit,threads:usage.threads,
          ...(limit && usage.dual && usage.alternate ? {alternate:usage.alternate} : {})},30000);
      if (r.status !== 200 || !r.body?.usage || r.body.actionAllowed !== false)
        throw new ConversationError("连接设置未确认，请重新核对本机模型和可用额度。",r.status === 403);
      return r.body.usage as Usage;
    },
    async resolve(post:Post) {
      const r = await request("/api/stage-e/dialogue/resolve",token(),
        {requestId:post.requestId, room:post.room},15000);
      if (r.status !== 200 || typeof r.body?.registered !== "boolean" || r.body.actionAllowed !== false)
        throw new ConversationError("暂时无法核对，未重发。",r.status === 403);
      return r.body.registered;
    },
    list: () => read<Summary>(""),
    organize: (data:LabelUpdate) => read<Summary>("/organize",data),
    group: (topic:Topic|Department) => read<Summary>("/group","groupKey" in topic ?
      {groupKey:topic.groupKey,people:topic.people} : {room:topic.id,title:topic.title,people:topic.people}),
    work: (goal:string,actor:string) => read<Summary & Transcript>("/work",{goal,actor}),
    view: (room:string) => read<Summary & Transcript>("/view/"+encodeURIComponent(room)),
    open: (room:string, before?:number) => read<Transcript>("/"+encodeURIComponent(room)+(before ? "/"+before : "")),
    async registered(post:Post) {
      const r=await request("/api/stage-e/dialogue/request/"+encodeURIComponent(post.requestId),token(),undefined,6000);
      const body=r.body;
      if (r.status!==200 || body?.version!==1 || body.actionAllowed!==false)
        throw new ConversationError("未能核对原请求。",r.status===401 || r.status===403);
      if (body.room===null && body.turn===null) return false;
      if (body.room===post.room && body.turn===post.revision+1) return true;
      throw new ConversationError("这条回执与话题信息不一致。");
    },
    async post(body:Post) {
      const result=await read<Summary & Transcript & {receipt?:{room:string;requestId:string;turn:number}}>("",body);
      const registered=result.receipt;
      if (result.room!==body.room || (registered ?
          registered.requestId!==body.requestId || registered.room!==body.room || registered.turn!==body.revision+1 :
          !result.turns.some(item=>item.id===body.requestId && item.turn===body.revision+1)))
        throw new ConversationError("回执尚未核实，请核对原话题。",false,true);
      return result;
    },
    stop: (requestId:string) => read<Summary>("/stop",{requestId}),
  };
}
