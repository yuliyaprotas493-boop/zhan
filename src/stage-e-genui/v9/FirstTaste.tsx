import { useState } from "react";

const samples = {
  quiet: {
    name: "看一小段安静的风景",
    start: "雨停了。屋檐下还挂着最后一滴水。水珠里有一棵倒过来的树，风吹过，树梢轻轻摇了摇。",
    next: "水珠落下去。小水洼里，圆圆的月亮晃了一下，又慢慢合拢了。",
  },
  story: {
    name: "读一段有悬念的故事",
    start: "爷爷的修表铺关了十年。今天，有人从门缝里递了一张取件单。日期写着明天，顾客签的是我的名字。",
    next: "抽屉里只剩一只怀表。表盖里面，刻着一句我小时候总对他说的话。「今天能不能再多五分钟？」",
  },
  company: {
    name: "看看有人相伴的日常片段",
    start: "一扇还亮着的窗里，有人端着一盘饺子。小孩数到第十个，发现第十一个正在狗嘴里。大人没忍住，笑出了声。",
    next: "狗伸出一只爪子。小孩郑重地跟它握了握手。「合作愉快，明天你负责数。」",
  },
  curious: {
    name: "试试从小事里找线索",
    start: "桌上有三张车票，从海边到山城，从山城到湖边，还有一张从湖边回海边。三张票的日期相同。有人说，这趟旅行走了一年。",
    next: "再看一眼日期。票上只有月和日，最后一张是第二年的。",
  },
  reset: {
    name: "离开屏幕，给自己一点空白",
    start: "可以先把屏幕放到一边。什么都不用选，也不需要计时。想回来时，再看看此刻最想做什么。",
  },
} satisfies Record<string, {name: string; start: string; next?: string}>;

// Choice of preview and reading position live only in this mounted discussion.
// Only a deliberate keep action adds an option. It never selects, dispatches or authorizes one.
export function FirstTaste({kinds, blocked, keep}: {
  kinds: string[]; blocked: boolean; keep: (option: string) => void;
}) {
  const [index,setIndex] = useState(0);
  const [extended,setExtended] = useState(false);
  const [stopped,setStopped] = useState(false);
  const ids = [...new Set(kinds)].filter((k): k is keyof typeof samples => Object.hasOwn(samples,k));
  if (!ids.length) return null;
  const id = ids[index % ids.length];
  const item = samples[id];
  if (stopped) return <div className="wish-actions">
    <button type="button" className="btn-ghost" disabled={blocked} onClick={() => setStopped(false)}>再看刚才的例子</button>
  </div>;
  return <article className="card sample-page" aria-label="先试一小段">
    <p className="card-desc">本机示例　·　先试一下，不用先做决定</p>
    <div aria-live="polite" aria-atomic="true">
      <h3 className="card-title">{item.name}</h3>
      <p>{item.start}</p>
      {extended && "next" in item && <p>{item.next}</p>}
    </div>
    <div className="wish-actions">
      {"next" in item && <button type="button" className="btn-ghost" disabled={blocked}
        onClick={() => setExtended(!extended)}>{extended ? "收起后半段" : "继续读"}</button>}
      {ids.length > 1 && <button type="button" className="btn-ghost" disabled={blocked} onClick={() => {
        setExtended(false);
        setIndex(i => (i+1)%ids.length);
      }}>换一种</button>}
      <button type="button" className="btn-ghost" disabled={blocked} onClick={() => setStopped(true)}>先停一下</button>
    </div>
    <button type="button" className="btn-primary" disabled={blocked} onClick={() => keep(item.name)}>留下这个做法</button>
    <p className="card-desc">仅加入本次比较。换一换或停下都不留记录。</p>
  </article>;
}
