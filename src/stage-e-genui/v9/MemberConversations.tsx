import { useEffect, useRef, useState } from "react";
import { Icon } from "./BotMark";
import { available } from "./conversationClient";
import { activeReplies } from "./roomRecipients";
import { moment } from "./OrganizationHome";
import { MemberPreferences } from "./MemberPreferences.tsx";
import { MemberOrders } from "./LocalGoals";
import { MemberHandoffs } from "./RoomHandoffs.tsx";
import { ReplyIncidents } from "./ReplyIncidents.tsx";
import { MemberRoutines } from "./MemberRoutines.tsx";
import { elapsedLabel, memberUsage } from "./RoomActivity";
import type { MuseV9Model } from "./shellModel";

type Props = {m:MuseV9Model;id:string};

function Contribution({m,id}:Props) {
  const [data,show] = useState<Awaited<ReturnType<typeof memberUsage>>|null>();
  const request = useRef(m.org.activity);
  request.current = m.org.activity;
  useEffect(()=>{
    let here = true;
    void memberUsage(id,request.current).then(value=>{if (here) show(value);},()=>{if(here) show(null);});
    return ()=>{here=false;};
  },[id]);
  if (!data) return <p role="status">{data===null ? "目前无法核对回复记录。" : "核对用量中…"}</p>;
  const count = data.measured;
  return <p>{data.turns ? "分配 "+data.turns+" 次，已回复 "+data.answered+" 次。" : "近七天没有分配给这位成员的模型回复。"}
    {!!data.unknown && "结果待核 "+data.unknown+" 次。"}
    {!!data.cancelled && "取消 "+data.cancelled+" 次。"}
    {!!count && data.elapsedMs != null && data.prompt != null && data.completion != null &&
      "其中 "+count+" 次有完整计量，输入 "+data.prompt+"、输出 "+data.completion+" 个词元，共 "+elapsedLabel(data.elapsedMs)+"。"}
  </p>;
}

export function MemberConversations({m,id}:Props) {
  const [stats,display] = useState(false);
  const [all,expand] = useState(false);
  const o = m.org;
  const person = o.bots.find(p=>p.id===id);
  if (!person) return null;
  const route = o.usage?.routes?.[id];
  const topics = o.rooms.filter(t=>t.people.includes(id));
  const pending=activeReplies(topics).filter(row=>row.actor===id);
  const running=pending.filter(row=>row.state==="running").length;
  const progress=new Map(pending.map(({room,state})=>[room,state==="running" ? "正在回复" : "排队中"]));
  const role = o.directory?.seats.find(s=>s.holder===id);
  const activity = () => {
    if (!o.current) return;
    o.setTool({room:o.current.id,name:"activity",actor:id});
    m.enterAiBook(m.space,2);
  };
  return <section className="member-conversations" aria-label="查看成员往来">
    {role?.incumbent && <p>现任{role.name}</p>}
    <p>{pending.length ? "正在回复 "+running+" 条，排队 "+(pending.length-running)+" 条。" :
      !available(person) ? "该成员暂不接受新提问。" :
      o.usage?.model && route && !route.model ? "这位成员指定的模型未启用，可调整工作偏好。" :
      o.usage?.model ? (route ? (route.backupUsed ? "此次可用备用模型 " : "本机模型 ")+route.model : "共用本机模型 "+o.usage.model)+(o.usage.remaining>0 ? "。" : "，当前没有可用次数。") : !o.usage?"正在核对本机模型…":
      o.usage.alternate?"可交办单次任务。聊天额度未开启，消息只记在本机。":
      o.usage.available?"本机模型已接入，开启聊天额度后可咨询。":"可先记笔记，连接本机模型后再咨询。"}</p>
    <div className="member-actions">
      <button type="button" aria-expanded={stats} onClick={()=>display(!stats)}>近七天用量</button>
      {o.current && <button type="button" onClick={()=>{
        o.setTool({room:o.current!.id,name:"skills",actor:id});m.enterAiBook(m.space,0);
      }}>查看技能</button>}
      {o.current && <button type="button" onClick={activity}>查看回复记录</button>}
      {topics.some(t=>t.todoCount) && <button type="button" onClick={()=>o.openTodos(id)}>相关待办</button>}
      {o.current && <button type="button" onClick={()=>{
        o.setTool({room:o.current!.id,name:"marks",actor:id});m.enterAiBook(m.space,2);
      }}>我的评价</button>}
      {topics.length>0 && available(person) && <button type="button" onClick={()=>{
        o.open(person.id,true);m.enterAiBook(m.space);
      }}>另开话题</button>}
    </div>
    {stats && <Contribution m={m} id={id}/>}
    {m.personalSpace && o.enabled && (o.directory?.bots.some(bot=>bot.id===id)
      ? <MemberOrders key={"orders-"+id} m={m} actor={id}/>
      : <p className="lg-muted">常驻职能保留各自的往来。单次办理与独审记录请看实际承办 BOT 的档案。</p>)}
    <MemberHandoffs key={"handoffs-"+id} m={m} actor={id}/>
    {m.personalSpace && m.members && <MemberPreferences key={"preferences-"+id} id={id} client={m.members} changed={o.refreshNow}/>}
    {m.personalSpace && m.org.enabled && <ReplyIncidents key={"incidents-"+id} m={m} lead={id}/>}
    {m.personalSpace && m.members && <MemberRoutines m={m} key={"routines-"+id} id={id} client={m.members}/>}
    {!!topics.length && <>
      <h3>与你的往来 · {topics.length} 个话题</h3>
      {(all ? topics : topics.slice(0,3)).map(t=>
        <button type="button" className="org-forward" key={t.id} onClick={()=>{
          o.select(t); m.enterAiBook(m.space);
        }}>
          <bdi>{t.branch && "另聊 · "}{t.alias || (t.goal ? "工单讨论 · "+(m.tasks.find(task=>task.remoteId===t.goal)?.title || "本单") :
            t.title || (t.mode==="note" ? "本机笔记" : t.topic || "单独对话"))}</bdi>
          <small>{progress.get(t) ?? moment(t.updated)}</small><Icon name="chevron" size={15}/>
        </button>)}
      {topics.length>3 && <button type="button" className="member-link" onClick={()=>expand(!all)}>
        {all ? "收起往来" : "查看全部往来"}
      </button>}
    </>}
  </section>;
}
