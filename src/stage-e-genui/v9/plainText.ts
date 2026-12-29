import type { Topic } from "./discussions";

/** 菜单和列表共用同一套标题和当前选择的查找规则。 */
export const searchText = (title: string) => title.toLowerCase().replace(/\s+/g, "");

export function topicTitle(topic: Topic) {
  return topic.hidePreview ? "已隐藏的想法 · " + new Date(topic.updatedAt).toLocaleString("zh-CN", {hour12: false}) : topic.text;
}

export function matchedChoice(topic: Topic, term: string) {
  return term && !topic.hidePreview && (topic.status === "open" || topic.status === "paused") && topic.needsReview === false
    && typeof topic.selected === "string" && searchText(topic.selected).includes(term) ? topic.selected : null;
}

/** 把后端文字收成给人看的短句：去掉虚拟机路径、产物路径、字节数和原始日志痕迹。 */
export function plainLine(input: string): string {
  let text = input.replace(/\s+/g, " ").trim();
  text = text.replace(/\/workspace\/\S+/g, "");
  text = text.replace(/\bwork\/g-[A-Za-z0-9]+\/\S+/g, "");
  text = text.replace(/\bproject\/\s*/g, "");
  text = text.replace(/\bcwd=\S+/g, "");
  text = text.replace(/\brc=\d+/g, "");
  text = text.replace(/\d+\s*字节/g, "");
  text = text.replace(/\s{2,}/g, " ").replace(/^[·\s]+|[·\s]+$/g, "").trim();
  return text;
}
