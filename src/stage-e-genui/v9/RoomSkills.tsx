import {useEffect, useRef, useState} from "react";
import {Icon, shortName} from "./BotMark";
import {available} from "./conversationClient";
import {searchText} from "./plainText";
import type {MuseV9Model} from "./shellModel";
import "./styles/roomSkills.css";

type Entry = {key:string; source:string; description:string; actors:string[]};
type Catalog = {version:number; actionAllowed:boolean; entries:Entry[]};

// Plain draft text for the published seat bindings. The inventory supplies the
// identity mapping. No downloaded code or hidden model instructions.
const methods:Record<string,[string,string]> = {
  "bingbu-research":["前沿调研","比较可行方向，说明各自依据和局限。列出能推翻推荐的反例，区分已验证和待查证的部分。"],
  "gongbu-build-deploy":["构建与部署","先核对运行条件和影响范围，分别列出本机验证、发布前检查和回退步骤，不执行发布。"],
  "gongbu-interface-visual":["界面与交互","从第一次使用者的角度按操作顺序走查，找出看不清、点不到或回不去的地方，并给出最小改法。"],
  "gongbu-real-device":["真机验证","按设备列出可重复的操作、预期结果和要保留的证据，分开说明真机、模拟器和浏览器视口。"],
  "hubu-ledger":["账本核对","逐项核对预算、预留、已用和待核金额，写出算式与差额来源。未知金额单列，互斥的方案分开计算。"],
  "libu-li-skill-eval":["技能评测","设计可重复的对照题目和评分依据，拆开速度、成本、质量。说明还缺什么证据才能推荐使用。"],
  "libu-li2-writing":["文案与口径","先确定读者需要做什么，再写一版能直接读懂的文字。保留限制、例外和需要确认的用词。"],
  "menxia-review":["独立审查方法","分别按交付要求和实现质量检查，列出问题、复现方法和复测条件。只给审查建议，不签发验收结果。"],
  "muse-team-command":["组织与分工","按目标和约束推荐负责人、协作关系和独立复核人，指出并行和等待点。列出需要本人决定的事。"],
  "muse-verification":["交付证据","把每一项原始要求与能证明它的结果对应起来，明确缺失的证据和最小补测步骤。"],
  "shangshu-dispatch":["执行调度","按依赖列出下一批可开始的任务、负责人和结束条件，标出资源不足或结果不明时应在哪里停下。"],
  "taizi-communication":["沟通与日常事务","先复述我的意图，给出最省事的可逆做法和保持现状的理由。只问会改变决策的问题。"],
  "xingbu-audit":["争议核查","区分已证实的事实和推测，列出适用依据、争议点、补证和纠正途径。"],
  "zhongshu-planning":["目标拆解","从期望结果倒推可验收的交付，分清关键路径和可并行部分，给出第一步和暂停条件。"],
};

const title = (item:Entry) => methods[item.key]?.[0] ?? item.key;
export function RoomSkills({m,back}:{m:MuseV9Model;back:()=>void}) {
  const o = m.org;
  const [rows,set] = useState<Entry[]|null>();
  const [term,search] = useState("");
  const [actor,filter] = useState(o.tool?.actor ?? "");
  const [entry,select] = useState<Entry>();
  const [revision,retry] = useState(0);
  const [target,choose] = useState("");
  const request = useRef(o.skills);
  request.current = o.skills;
  const list = useRef<HTMLDivElement>(null);
  const scroll = useRef(0);
  useEffect(()=>{
    let live=true;
    void request.current().then(raw=>{
      const catalog = raw as Catalog;
      if (catalog?.version !== 1 || catalog.actionAllowed !== false || !Array.isArray(catalog.entries)
        || !catalog.entries.every(i=>typeof i?.key==="string" && typeof i.source==="string"
          && typeof i.description==="string" && Array.isArray(i.actors))) throw Error();
      if (live) set(catalog.entries);
    }).catch(()=>{if(live)set(null);});
    return ()=>{live=false;};
  },[revision]);
  const people = (i:Entry) => o.bots.filter(p=>i.actors.includes(p.id));
  const method = entry && methods[entry.key]?.[1];
  const recipient = entry && people(entry).find(p=>p.id===target && available(p));
  const q = searchText(term);
  const items = rows?.filter(i=>(!actor || i.actors.includes(actor)) &&
    searchText([title(i),i.key,i.description,...people(i).map(p=>p.name)].join(" ")).includes(q));
  const begin = () => {
    if (!method || !recipient || !o.usage) return;
    // Always create a separate, editable draft. No message goes out here.
    const topic=o.open(recipient.id,true);
    o.put(topic,{text:method+"\n\n我这次要处理的事是",connection:o.usage.model ? o.usage.revision : null});
    m.forceBookPage(1);
  };
  const stepBack = () => {
    if (!entry) return back();
    select(undefined);
    requestAnimationFrame(()=>list.current?.scrollTo(0,scroll.current));
  };
  return <section aria-label="技能库" className="room-paper room-skills">
    <div className="rs-list" ref={list}>
      {entry ? <>
        <h3>{title(entry)}</h3>
        {!!entry.actors.length && <p className="org-hint">原登记成员　{people(entry).map(shortName).join("、") || "当前不可见"}</p>}
        {method && <><h4>提问时可以这样写</h4><p>{method}</p></>}
        {method && people(entry).length>1 && <select className="org-field" aria-label="选择咨询成员"
          value={target} onChange={e=>choose(e.target.value)}>
          {people(entry).map(p=><option key={p.id} disabled={!available(p)} value={p.id}>{p.name}</option>)}
        </select>}
        <h4>原目录说明</h4>
        <p>{entry.description || "此条只登记了名称和来源。"}</p>
        <small>{entry.source}</small>
        <p className="org-hint">{method ? "可带入新话题继续编辑，原对话和私有文件不会跟过去。"
          : "仅供查阅，未装入本机执行。"}目录记录不授予权限，也不能证明成员已通过实测。</p>
      </> : <>
        <h3>技能库</h3>
        <input className="org-field" type="search" aria-label="查找技能" placeholder="名称、用途或成员"
          value={term} onChange={e=>search(e.target.value)}/>
        <div className="rs-filter">
          <select aria-label="筛选技能成员" value={actor} onChange={e=>filter(e.target.value)}>
            <option value="">全部成员</option>
            {o.bots.map(p=><option value={p.id} key={p.id}>{shortName(p)}</option>)}
          </select>
          {items && <small>{items.length} 项</small>}
        </div>
        {rows===undefined ? <p role="status">正在读取技能目录…</p> : rows===null ?
          <button className="org-link" type="button" onClick={()=>{set(undefined);retry(n=>n+1);}}>未能读取，重新加载</button> :
          !items?.length && <p className="org-hint">{actor ? "原目录没有登记对应技能。可改查全部成员。" : "没有匹配的技能。"}</p>}
        {!!items && [true,false].map(bound=>{
          const group=items.filter(i=>!!i.actors.length===bound);
          return group.length ? <div key={String(bound)}>
            <h4>{bound ? "有成员分工的工作方法" : "其他目录记录 · 仅供查阅"}</h4>
            {group.map(i=><button className="org-forward" type="button" key={i.key} onClick={()=>{
              scroll.current=list.current?.scrollTop ?? 0;
              select(i);
              choose(people(i).find(p=>p.id===actor && available(p))?.id ?? people(i).find(available)?.id ?? "");
              list.current?.scrollTo(0,0);
            }}><span>{title(i)}</span><small>{people(i).map(shortName).join("、")}</small><Icon name="chevron" size={14}/></button>)}
          </div> : null;
        })}
      </>}
    </div>
    <div className="room-actions">
      <button type="button" onClick={stepBack}>{entry?"返回列表":"返回"}</button>
      {method && o.current && <button type="button" onClick={()=>o.setTool({name:"templates",room:o.current!.id,initial:method+"\n\n{{这次的具体问题}}"})}>写成模板</button>}
      {method && recipient && <button className="btn-primary" type="button" disabled={o.busy}
        onClick={begin}>向{shortName(recipient)}起草</button>}
    </div>
  </section>;
}
