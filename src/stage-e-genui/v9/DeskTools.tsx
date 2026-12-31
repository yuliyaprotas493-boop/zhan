import {useState,useRef, type RefObject} from "react";
import { Icon, shortName } from "./BotMark";
import { moment } from "./OrganizationHome";
import { titleOf } from "./conversationClient";
import { searchText } from "./plainText";
import type { MuseV9Model } from "./shellModel";
import type { V9Space } from "./types";
import { useMessageSearch } from "./useMessageSearch";
import { traceTool, type WritingTool } from "./useOrganization";
import "./styles/deskTools.css";
import {usePageTurn} from "./usePageTurn";

const sections=["找人","办事","资料","设置"] as const;
function sectionFor(item:Item) {
  if (/^(我的组织|成员名册|蜂群|历史对话|职能群|BOT 与当前回复|常驻职能|发起群聊|发起蜂群研讨)$/.test(item.name)) return 0;
  if (/^(本机模型与用量|活动与用量|设备与存储|额度与费用|实时搜查|接入旧版快照|数据新鲜度|外观设置|离线事件回放|事件流与记忆审计|上下文水位)$/.test(item.name)) return 3;
  if (/^(我的标记|选择与经验|本机文件|材料对照|任务模板|技能库|截图涂黑|浏览网页|设备互传|同区文件|创作文稿|脉络)$/.test(item.name)) return 2;
  return 1;
}

type Props = {m:MuseV9Model; search:RefObject<HTMLInputElement|null>};
type Item = {name:string; tags:string; run:()=>void; note?:string; project?:boolean};

export function DeskTools({m,search}:Props) {
  const results = useRef<HTMLDivElement>(null);
  const o = m.org;
  const term = m.normQuery;
  const [browsing,browse]=useState(false);
  const [group,choose]=useState(0);
  const turn=usePageTurn(step=>choose(i=>Math.max(0,Math.min(sections.length-1,i+step))));
  const messages = useMessageSearch(m,term ? m.drawerQuery : "");
  const match = (name:string) => searchText(name).includes(term);
  const go = (area:V9Space, surface:typeof m.surface="home") => {
    m.setSurface(surface);
    m.setSpace(area); m.setExpandedId(null); m.setMode("idle");
    requestAnimationFrame(() => m.scrollRef.current?.scrollTo(0,0));
  };
  const tasks = (mode:MuseV9Model["taskMode"]) => {
    go("tasks","dispatch");
    m.setTaskMode(mode);
    if (mode==="谁等谁" && m.view) {
      const current=m.tasks.find(t=>t.remoteId===m.view?.id);
      if (current) m.setExpandedId(current.id);
    }
    requestAnimationFrame(()=>m.scrollRef.current?.querySelector(".task-navigator")?.scrollIntoView({block:"start"}));
  };
  const preferences = () => {
    const controls=search.current?.closest("aside")?.querySelectorAll(".v9-pref-row");
    const row=controls?.[/密度|紧凑|舒展/.test(term) ? 1 : 0];
    m.setDrawerQuery("");
    requestAnimationFrame(()=>{
      row?.scrollIntoView({block:"center"});
      row?.querySelector<HTMLButtonElement>('button[aria-pressed="true"]')?.focus({preventScroll:true});
    });
  };
  const write = (name?:WritingTool["name"],section?:WritingTool["section"]) => {
    if (!o.current) { m.showToast("请等话题载入后再打开。"); o.refreshNow(); return; }
    o.setTool(name ? {name,section,room:o.current.id} : undefined);
    m.enterAiBook(m.space,traceTool(name) ? 2 : 0);
  };
  const speak = (id:string) => {o.open(id); m.enterAiBook(m.space);};
  const directory = m.members && m.adapted.isLiveBackend;
  const places:Item[] = [
    {name:m.personalSpace ? "打开对话" : "打开对话 · 创作 · 脉络", tags:"聊天 会话 发消息 发信息 私聊 和BOT说话",run:() => m.enterAiBook(m.space)},
  ];
  if (directory) places.push({name:"成员名册",tags:"BOT 三省六部 成员档案 查职责 找人 组织与职责 席位 任命",
    run:() => m.setMemberFocus(""),note:o.directory ? o.directory.bots.length+" BOT · "+o.directory.seats.length+" 席" : ""});
  if (directory) places.push({name:"我的组织",tags:"最近 工作会话 找人 成员",run:()=>{
    o.setQuery("");o.setLane("最近");go("global","organization");
  }});
  if (o.enabled) places.push({name:"蜂群",tags:"分工 协作 研讨 组队 成员全景 工程分工 蜂群进度 全景图",
    run:() => {o.setLane("蜂群");o.setQuery("");go("global","organization");}});
  if (m.projectShelf) places.push({name:m.personalSpace ? "工程项目" : "返回个人空间",tags:m.personalSpace ?
    "站点 工作区 委托 交付 任务树 任务队列 谁等谁 依赖 项目切换 源码维护 文字修订" : "工作区 切换空间",
    run:m.openShelf,project:true,note:m.projectShelf.mode === "personal" && m.projectShelf.watch ? "有续办记录" : ""});
  const tools:Item[] = o.enabled ? [
    {name:"本机模型与用量",tags:"连接 资源 平台 限额 预算",run:()=>o.setPanel("usage"),
      note:o.usage?.model ? "余 "+o.usage.remaining+" 次" : o.usage?.available ? "待启用" : "未连接"},
    {name:"历史对话",tags:"历史搜索 记录 单聊 群聊 往来 聊天 未读 群待办 话题待办 群约定 群交接 已归档 群设置 个人房间",run:()=>o.setPanel("history")},
    ...(term || o.rooms.some(r=>r.todoCount) ? [{name:"对话待办",tags:"按人查找 群待办 话题待办 备忘",run:()=>o.openTodos()}] : []),
    ...(o.directory?.groups?.length ? [{name:"职能群",tags:"按专长找人 "+o.directory.groups.map(t=>t.title+" "+t.purpose).join(" "),
      run:()=>o.setPanel("departments")}] : []),
    {name:"我的标记",tags:"收藏 评价 反馈 有帮助 待核实 往来",run:()=>write("marks")},
    {name:"活动与用量",tags:"动态 回放 以前的情况 回复记录 日报 每日清单 事件流 日志与索引 消耗 费用 成员贡献 奖惩榜 评价记录",run:()=>write("activity")},
    {name:"选择与经验",tags:"记忆时间线 经验复用 个人决策 记录 提醒 选择与取舍研究室",run:()=>write("learning")},
    {name:"本机文件",tags:"目录 附件 文稿 引用",run:()=>write("files")},
    {name:"材料对照",tags:"文件 差异 版本 对比",run:()=>write("compare")},
    {name:"任务模板",tags:"创作 模板库",run:()=>write("templates")},
    {name:"技能库",tags:"成员 方法库 技能索引 SKILL",run:()=>write("skills")},
    {name:"截图涂黑",tags:"附件 照片 图片 隐私 遮挡",run:()=>write("image")},
    ...(m.personalSpace ? [{name:"浏览网页",tags:"浏览器 多标签 操作授权 只看 HTML 只读",run:()=>write("browser")},
      {name:"设备互传",tags:"跨区文件 WebRTC 配对 同网直传",run:()=>write("pair")}] : []),
    {name:"设备与存储",tags:"接入旧版 选择快照 旧工作台 数据来源 资源 数据仪表盘 磁盘 内存 CPU 工作区 本机状态",run:()=>write("device")},
  ] : [];
  const extra:Item[] = [
    {name:"全部想法与裁决",tags:"待我定 决策 压缩审批 频道审批 本机审批 审批插件 hook",run:()=>go("decisions")},
    {name:"任务",tags:"清单 待办 工单 任务列表 任务详情 任务数",run:()=>tasks("清单")},
    {name:"成果",tags:"交付 验收 产出 版本详情 试用 下载 退回",run:()=>go("deliverables")},
    {name:"全局",tags:"总览",run:()=>go("global")},
  ];
  // Search-only shortcuts land on existing controls. Never change a preference,
  // grant access or send a message just because the user searched for it.
  const shortcuts:Item[]=[{name:"外观设置",tags:"主题 密度 浅色 深色 暖纸 跟随系统 舒展 紧凑 偏好 布局",run:preferences}];
  if (o.enabled) shortcuts.push({name:"BOT 与当前回复",tags:"谁在干 正在回复 回复中 排队中 联系人 动态 专业成员",
    run:()=>{o.setLane("BOT");o.setCore(false);o.setQuery("");go("global","organization");}},
    {name:"常驻职能",tags:"常驻成员 常驻七席 常驻7席 七席 七个席位 7席 组织成员 固定成员 核心成员 常驻BOT 组织架构 "+(o.directory?.seats.map(s=>s.name).join(" ")||""),
      run:()=>{o.setLane("BOT");o.setCore(true);o.setQuery("");go("global","organization");}});
  if (m.personalSpace && o.enabled) shortcuts.push(
    {name:"接入本机审批",tags:"权限申请 插件回执",run:()=>go("decisions","inbox")},
    {name:"定时例程",tags:"定时任务 例程总览",run:()=>{go("tasks","routine");m.setTaskMode("清单");}},
    {name:"同区文件",tags:"收件箱 转交 文件互发 下载",run:()=>write("transfers")},
    {name:"发件箱",tags:"投递记录 历史记录 送达 待核对 未确认 断线 重试",run:()=>o.setPanel("outgoing")},
    {name:"离线事件回放",tags:"Orca 手机断网 事件补齐 已看位置",run:()=>write("activity","replay")},
    {name:"事件流与记忆审计",tags:"谁改了什么 授权记录 成员偏好 例程变更",run:()=>write("activity","audit")},
    {name:"成员办理记录",tags:"工作记录 办理进度 本机交付 独审记录 待签收 我签收 已签收 办理历史 六线复核 常用写法 经验沉淀",run:()=>go("deliverables","records")},
    {name:"交办一件事",tags:"交给成员 下达任务 委派任务 提出愿望 记一件事 自动办理 核算预算 撰写文稿 行动计划 风险分析",run:m.openOrder},
    {name:"旧版目标与独审",tags:"Orca 交付 附件 预览 审查 回执",run:()=>go("deliverables","evidence")},
    {name:"外部工单",tags:"飞书 飞书绑定 撤销绑定 导入群消息 GitHub Issue 本机队列 Cloudflare 提醒 草稿",run:()=>{go("tasks","external");m.setTaskMode("清单");}},
    {name:"频道任务",tags:(o.attention?.linked ? "频道任务树 " : "")+"频道工作台 channel_tasks 频道待办 任务处置卡 异常处置",run:()=>tasks("谁等谁")},
    {name:"上下文水位",tags:"上下文占用 整理话题 自动压缩",run:()=>o.setPanel("water")},
    {name:"额度与费用",tags:"额度 账单 余额 消费 金额 成本 渠道",run:()=>write("activity","funding")},
    {name:"实时搜查",tags:"搜索源 监视变化 最新消息 搜查记录",run:()=>write("activity","search")},
    {name:"接入旧版快照",tags:"导入旧数据 选择快照文件 断开旧记录",run:()=>write("device","snapshots")},
    {name:"数据新鲜度",tags:"巡检 线路 SSE 推送连接 快照保鲜 最近采集",run:()=>write("device","health")},
  );
  if (m.personalSpace && o.enabled || !m.personalSpace && m.tasks.length) shortcuts.push(
    {name:"任务队列",tags:"队列四类 工作队列 任务状态",run:()=>tasks("队列")},
    {name:"谁等谁",tags:"任务树 前置条件 步骤依赖 任务依赖 上下游",run:()=>tasks("谁等谁")},
  );
  if (o.enabled) extra.push(
    {name:"发起群聊",tags:"新建群 讨论",run:()=>o.setPanel("group")},
    {name:"发起蜂群研讨",tags:"组织讨论",run:()=>o.setPanel("swarm")},
    {name:"创作文稿",tags:"文件 导入 导出 文本",run:()=>write()},
    {name:"脉络",tags:"分工 话题记录",run:()=>{o.setTool(undefined);m.enterAiBook(m.space,2);}},
  );
  const list = (item:Item) => <button type="button" key={item.name} aria-label={item.name}
    onClick={item.run} aria-haspopup={item.project ? "dialog":undefined} ref={item.project ? m.shelfButton : undefined}>
    <span>{item.name}</span>{item.note && <small>{item.note}</small>}<Icon name="chevron" size={14}/></button>;
  const directoryItems=[...places.slice(1),...tools,...extra,...shortcuts];
  const commands = term ? [...places,...tools,...extra,...shortcuts].filter(row=>match(row.name+" "+row.tags)) : [];
  const people = term && o.enabled ? o.bots.filter(b => match(b.name+" "+b.purpose)) : [];
  const rooms = term ? o.rooms.filter(r => (r.kind !== "direct" || !!r.alias) && match(r.alias+" "+r.title)) : [];
  const any = commands.length + people.length + rooms.length + m.searchMatches.length + messages.hits.length;
  return <>
    <div className="drawer-head"><span className="drawer-brand">Muse 工作台</span></div>
    <div className="drawer-search-wrap">
      <svg className="drawer-search-icon" width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.2" strokeLinecap="round"><circle cx="11" cy="11" r="7"/><path d="m20 20-3.5-3.5"/></svg>
      <input ref={search} type="search" className="drawer-search" aria-label="搜索工作台" aria-keyshortcuts="/"
        onFocus={()=>browse(true)} onClick={()=>browse(true)} title="在工作台按 / 搜索" autoComplete="off" value={m.drawerQuery}
        placeholder="搜索裁决、任务、成果…"
        onChange={e => m.setDrawerQuery(e.target.value)}
        onKeyDown={e => {
          if (e.nativeEvent.isComposing || e.keyCode===229) return;
          const first = results.current?.querySelector<HTMLButtonElement>("button[data-result]");
          if (e.key === "ArrowDown" && first) {e.preventDefault(); first.focus();}
          if (e.key === "Enter" && first && !m.topics.loading && any===1 && (!messages.loading || m.searchMatches.length===1)) {
            e.preventDefault(); first.click();
          }
        }}/>
    </div>
    {term ? <div className="drawer-results desk-matches message-results" role="group" aria-label="搜索结果" ref={results}>
      {m.searchMatches.map(item => <button type="button" key={item.kind+item.id} data-result="" onClick={() => {
        m.setSpace(item.space); m.setExpandedId(item.id);
        if (item.kind === "discussion") {
          m.setSheetTarget({kind:"discussion", id:item.id}); m.setMode("sheet");
        } else if (item.kind === "task" || item.kind === "deliverable") {
          const remote = item.kind === "task" ? m.tasks.find(t => t.id === item.id)?.remoteId : undefined;
          if (remote && remote !== m.view?.id) void m.openGoal(remote);
          m.setSheetTarget({kind:item.kind,id:item.id});m.setMode("sheet");
        } else {
          m.setDeckFrontId(item.id);m.setMode("idle");
          requestAnimationFrame(() => m.scrollRef.current?.querySelector("[data-deck-role=front]")?.scrollIntoView({block:"center"}));
        }
      }}><small>{{discussion:"想法",decision:"裁决",task:"任务",deliverable:"成果"}[item.kind]}</small>
        <span>{item.title}{item.kind === "discussion" && item.matchedChoice && <>　已选「{item.matchedChoice}」</>}</span></button>)}
      {people.map(b => <button type="button" key={b.id} data-result="" onClick={()=>speak(b.id)}>
        <small>BOT · {shortName(b)}</small><span>{b.purpose}</span></button>)}
      {rooms.map(r => <button key={r.id} type="button" data-result="" onClick={()=>{o.select(r);m.enterAiBook(m.space);}}>
        <small>{r.kind === "swarm" ? "蜂群" : r.kind === "direct" ? "单聊" : "群聊"}{r.archived && " · 归档"}</small><span>{r.alias || r.title}</span></button>)}
      {commands.map(item => <button type="button" data-result="" key={item.name} onClick={item.run}>
        <small>工具</small><span>{item.name}</span></button>)}
      {messages.hits.map(hit => {
        const r = o.rooms.find(room => room.id === hit.room);
        return <button type="button" key={hit.room+hit.turn} data-result=""
          onClick={() => {if (o.jump(hit.room,hit.turn)) m.enterAiBook(m.space);}}>
          <small>{r ? titleOf(r,o.bots) : "对话"} · {hit.author}　{moment(hit.at)}</small>
          <span>{hit.excerpt}</span></button>;
      })}
      {messages.more && <button type="button" onClick={messages.more}>更多消息</button>}
      {m.topics.error && m.discussions && <button type="button" onClick={m.topics.load}>暂时无法查看想法，重试</button>}
      {messages.error && <button type="button" onClick={messages.retry}>{messages.error}，重试</button>}
      {m.topics.loading || messages.loading ? <p role="status">正在查找…</p> :
        !any && !messages.error && <p role="status">无匹配项</p>}
      {o.enabled && m.drawerQuery.trim().length>96 && <p role="status">查对话记录时请用 96 字以内的关键词。</p>}
    </div> : <>
      <button type="button" className="btn-primary is-blue" style={{width:"100%",minHeight:42}}
        onClick={places[0].run}>打开对话 · 创作 · 脉络</button>
      {browsing && <section className="v9-directory" aria-label="更多入口" {...turn}>
        <div className="seg-control" role="group" aria-label="工具分类">
          {sections.map((label,i)=><button key={label} type="button" aria-pressed={group===i}
            className={"seg-btn"+(group===i?" is-active":"")} onClick={()=>choose(i)}>{label}</button>)}
        </div>
        <nav key={group} className="desk-list" aria-label={sections[group]}>
          {directoryItems.filter(item=>sectionFor(item)===group).map(list)}
        </nav>
      </section>}
    </>}
  </>;
}
