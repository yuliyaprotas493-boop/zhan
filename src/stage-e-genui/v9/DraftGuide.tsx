import { BotMark, shortName } from "./BotMark";
import { available } from "./conversationClient";
import type { MuseV9Model } from "./shellModel";
import { recipients, type Mention } from "./roomRecipients";

type Props = {m:MuseV9Model; mention?:Mention; literal:()=>void; focus:()=>void};

// Offer at most one local action. Text is never posted or read from disk here.
export function DraftGuide({m,mention,literal,focus}:Props) {
  const o=m.org, room=o.current;
  const text=o.draft.text ?? "";
  if (!room || !text.trim() || o.pending || o.saved?.archived || o.busy) return null;
  if (mention) {
    const people=o.bots.filter(p=>room.people.includes(p.id) && available(p));
    const {chosen,token,options}=recipients(mention,people);
    const accept=(ids:string[])=>{
      const textAfter=text.slice(mention.raw.length);
      o.edit(ids.length===1 ? {text:textAfter,mode:"ask",to:ids[0],follow:undefined}
        : {text:textAfter,mode:"named",named:ids,to:undefined,follow:undefined});
      focus();
    };
    return <div className="room-mentions" role="group" aria-label="点名回答">
      {mention.tokens.length>6 ? <span>一次最多点名六位，请检查名单</span> :
        chosen ? <button type="button" onClick={()=>accept(chosen.map(p=>p.id))}>
          请{chosen.map(shortName).join("、")}回答</button> :
        options.length ? options.map(p=><button type="button" key={p.id} onClick={()=>{
        if (mention.tokens.length===1) return accept([p.id]);
        o.edit({text:text.slice(0,token.start)+"@"+shortName(p)+text.slice(token.end)});
        focus();
      }}>
        <BotMark person={p} chief={p===o.bots[0]} size={26}/>{shortName(p)}
      </button>) : <span>群内找不到 @{token.key}</span>}
      <button type="button" onClick={()=>{literal();focus();}}>作为正文</button>
    </div>;
  }
  if (o.draft.quote || o.draft.titles?.length || o.draft.origin || text.includes("材料对照（所选字面差异）")) return null;
  const docs= /资料|文件|版本|文档|材料|合同|表格|文案|名单|政策|规定|原件/.test(text);
  if (docs && /比对|对[照比]|比较|差异|对一?下|不一致|哪里不同|区别/.test(text)) {
    return <div className="room-wait"><span>可以在本机逐行比较，原件不变。</span>
      <button type="button" onClick={()=>{
        o.setTool({room:room.id,name:"compare"});
        m.forceBookPage(0);
      }}>选文件对照</button></div>;
  }
  if (room.kind==="direct" && !o.saved?.goal && !o.assembly.goal && !o.assembly.title && !o.assembly.choice &&
    Array.from(text).length<=1200 && /蜂群|组队|召集|找几[个位]|请几[个位]|各自.{0,6}(?:建议|意见)|分工讨论|一起讨论/.test(text)) {
    return <div className="room-wait"><span>可以先按目标选人，不消耗次数。</span>
      <button type="button" onClick={()=>{o.assemble({goal:text});o.setPanel("swarm");}}>按这句话组队</button></div>;
  }
  return null;
}
