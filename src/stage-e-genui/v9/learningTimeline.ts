import type { Discussion, DiscussionClient, Topic } from "./discussions";
import { matchedChoice, plainLine, searchText } from "./plainText.ts";

const result = {confirmed:"符合预期",refuted:"与预期相反",unclear:"暂时看不出"};
export type Line = {revision:number; at:number; title:string; detail:string; reminder?:string};

function visible(t:Topic) {
  return t && /^d-[a-f0-9]{24}$/.test(t.id) && (t.status === "open" || t.status === "paused") &&
    (t.hidePreview === false || t.hidePreview === undefined) && typeof t.text === "string";
}

export function ideas(items:Topic[], query:string) {
  const term = searchText(query);
  return items.filter(t => visible(t) && (!term || searchText(plainLine(t.text)).includes(term) ||
    matchedChoice(t,term)));
}

function observations(note:Discussion):Line[] {
  // Only current pins grant an active trigger. Never resurrect forgotten words
  // from history, or borrow another idea's reminderMatches.
  const pins = new Map(note.pins?.map(p => [p.outcomeRevision,p.trigger]));
  const last = new Map<number,"remember"|"forget">();
  let direction = 0;
  for (const e of note.history) {
    if (e.kind === "revise") direction = e.revision;
    if (e.kind === "remember" || e.kind === "forget") last.set(e.outcomeRevision,e.kind);
  }
  return note.outcomes.map(o => {
    const entry = note.history[o.revision-1];
    if (o.verified !== false || entry?.kind !== "outcome" || entry.revision !== o.revision ||
        entry.text !== o.text || entry.impact !== o.impact || !Object.hasOwn(result,o.impact))
      throw new Error("无法核对这条观察的来源。");
    const trigger = pins.get(o.revision);
    const reminder = last.get(o.revision) === "forget" ? "提醒已停用" :
      o.revision < direction ? (last.has(o.revision) ? "已换方向，提醒已失效" : "原方向的记录") :
      trigger && last.get(o.revision) === "remember" ? (note.status === "paused" ?
        "讨论暂停，暂不提醒" : "已记住，提到「"+plainLine(trigger)+"」时提醒") :
      !note.pins || last.has(o.revision) ? "提醒状态待核对" : "未设提醒";
    return {revision:o.revision,at:o.at,title:"「"+plainLine(o.option)+"」"+result[o.impact],
      detail:plainLine(o.text),reminder};
  }).reverse();
}

function decisions(note:Discussion) {
  const lines:Line[] = [];
  let choice:string|null = null;
  for (const e of note.history) {
    const {revision,at} = e;
    if (e.kind === "choose") {
      choice = e.option;
      lines.push({revision,at,title:"选择「"+plainLine(choice)+"」",detail:plainLine(e.reason || "")});
    } else if (e.kind === "clear" || (e.kind === "removeOption" && e.option === choice)) {
      lines.push({revision,at,title:"取消选择「"+plainLine(choice || "")+"」",detail:""});
      choice = null;
    } else if (e.kind === "revise" && lines.length) {
      lines.push({revision,at,title:"换了方向",detail:plainLine(e.text)});
      choice = null;
    }
  }
  return lines.reverse();
}

export async function readLearning(client:Pick<DiscussionClient,"read">, item:Topic) {
  if (!visible(item)) return;
  const note = await client.read(item.id);
  if (!visible(note) || note.actionAllowed !== false || note.id !== item.id ||
      note.status !== item.status || note.revision !== item.revision || note.text !== item.text ||
      note.history.length !== note.revision || note.history.some(e => e.kind === "withdraw")) return;
  return {title:plainLine(note.text), observations:observations(note), decisions:decisions(note)};
}

export function findLines(lines:Line[], query:string) {
  const term = searchText(query);
  return !term ? lines : lines.filter(line =>
    [line.title,line.detail,line.reminder].some(s => s && searchText(s).includes(term)));
}
