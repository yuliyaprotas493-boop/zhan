import { agrees, channelUpdates, counts, groups, reconcileFocus, summary, taskTree, taskRelations, validLines,
  type Entry, type Issue, type Snapshot } from "./channelDesk.ts";

function check(pass:boolean, label:string) {
  if (!pass) throw new Error(label);
}
const task = (id:string, parent:string|null=null, state:Entry["state"]="queued"):Entry=>({
  id, parent, state, title:id, owner:"小夏", at:null,
});
const source = [
  task("孙","子"),task("根"),task("子","根"),task("其余"),
  task("缺","无"),task("环甲","环乙"),task("环乙","环甲"),task("保留","环乙"),task("自","自"),
];
const tree = taskTree(source);
check(tree.map(t=>t.row.id).join() === "根,子,孙,其余,缺,环甲,环乙,保留,自","按父项派生稳定顺序，孤立项与环没有吞掉子项");
check(tree.map(t=>t.depth).join() === "0,1,2,0,0,0,0,1,0","断开不可信边");
check(tree.filter(t=>t.missing).map(t=>t.row.id).join()==="缺,环甲,环乙,自","上级关系待核对");
const relation=taskRelations(source,"子")!;
check(relation.ancestors.map(b=>b.row.id).join()==="根" && relation.children.map(b=>b.row.id).join()==="孙","只按可信父子关系展示");
check(taskRelations(source,"环乙")!.ancestors.length===0 && taskRelations(source,"环乙")!.selected.missing,"循环关系不推断上级");
check(taskRelations(source,"不存在")===null,"未知任务不按名称猜测");
check(summary(source[0],true).includes("待核对"),"关系不明时如实标明");
const deep = Array.from({length:10000},(_,i)=>task(String(i),i?String(i-1):null)).reverse();
check(taskTree(deep).at(-1)?.depth===9999,"深链无需递归");
const rows = (["waiting","unknown","dead","running","failed","paused","queued","queued","delivered"] as const)
  .map((state,i)=>task(String(i),null,state));
check(groups(rows).slice(0,4).map(g=>g.title).join()==="在跑,排队中,已暂停,失败","四类先列");
check(groups(rows).reduce((n,g)=>n+g.rows.length,0)===rows.length,"未知与结束的事项也保留");
check(counts(rows).startsWith("在跑 1　排队中 2　已暂停 1　失败 1"),"排队和执行不混算");
check(counts(rows,true).includes("状态待核对 1"),"树总数与四类之外的未核对事项一致");
check(groups([]).length===0,"空分类不出现");
const line = {name:"主线", label:"处理中", at:null, detail:""};
const projection = {source:"orca-live.json",title:"六条线路",at:1800000000000,notice:"",note:"",rows:[line]};
check(validLines([projection]),"旧版本机线路");
check(!validLines(null) && !validLines([projection,projection]),"缺失或重复来源");
check(!validLines([{...projection,source:"unknown"}]),"拒绝未知来源");
check(!validLines([{...projection,rows:[{...line,at:"0"}]}]),"拒绝无效时间");
check(!validLines([{...projection,rows:[{...line,label:{}}]}]),"拒绝异常状态");
const water = {...projection,title:"旧版上下文用量",source:"context-live.json",seats:[line]};
check(validLines([projection,water]),"会话和席位共用原始投影");
check(!validLines([{...water,seats:[{...line,at:-1}]}]),"席位时间须为有效时间");
check(!validLines([{...projection,seats:[line]}]),"不将其他投影充作席位");
console.log("频道任务树、孤立项、循环、万级深链与队列分组通过。");

const issue:Issue={id:"一",title:"章节名是否沿用",at:1,kind:"question",detail:"",task:null,
  parts:[],actions:["answer","delegate"],targets:[],incomplete:false};
const next={...issue,id:"二"};
const initial:Snapshot={connected:true,queue:[],tasks:[],history:[],notices:[],attention:[issue]};
const resolved:Snapshot={...initial,attention:[],history:[{...issue,choice:"answer",note:"已处理"}]};
const other={...initial,attention:[next]};
const same=reconcileFocus(issue,{...initial,attention:[next,{...issue}]});
check(!!same && "actions" in same && same.id===issue.id,"保留未被更新的答复");
for (const state of [other,resolved,{...initial,attention:[{...issue,targets:["小夏"]}]},
  {...initial,attention:[{...issue,actions:["delegate"] as const}]} as Snapshot]) {
  const lost=reconcileFocus(issue,state);
  check(!!lost && "changed" in lost && !("title" in lost) && reconcileFocus(lost,initial)===lost,
    "同数换源、同编号处置、改派名单变化后不泄露原文或复活草稿");
}
const zero={linked:true,channels:0,partial:false};
check(!agrees(initial,zero) && agrees(resolved,zero),"分类和待定数必须一致");
check(agrees({...initial,attention:[{...issue,kind:"reply"}]},zero),"频道回复不计为待定");
check(!agrees(resolved,{...zero,linked:false}),"断开不能继续展示旧记录");

const pending:{body:unknown;resolve:(view:Snapshot)=>void;reject:(error:Error)=>void}[]=[];
const seen:string[]=[],errors:string[]=[];
const work=channelUpdates({channelDesk:body=>new Promise((resolve,reject)=>{
  pending.push({body,resolve:view=>resolve({version:1,liveDispatch:false,actionAllowed:false,...view}),reject});
})},{received:(view,saved)=>seen.push(saved?"保存":view.attention[0]?.id??"已空"),
  failed:message=>errors.push(message),phase:()=>{}});
const change={id:issue.id,choice:"answer" as const,note:"我的答案"};
const first=work.run();
void work.run();void work.run();
check(pending.length===1,"重叠的先后读取已合并");
pending[0].resolve(initial);
await first;
check(pending.length===2 && !seen.length,"旧请求晚到不会盖住已知变化");
const saving=work.run(change);
void work.run(change);void work.run();void work.run();
check(pending.length===3 && pending[2].body===change,"保存优先，重复提交不再写入");
pending[2].resolve(resolved);
await saving;
check(pending.length===4 && !pending[3].body,"保存期间收到变化只补读一次");
pending[3].resolve(other);pending[1].resolve(initial);
const flush=()=>new Promise<void>(resolve=>setTimeout(resolve,0));
await flush();
check(seen.join()==="保存,二","在途旧列表不能覆盖保存结果与更新后的列表");
const conflict=work.run(change);
pending[4].reject(Error("本机已记录其他决定，请刷新核对。"));
await conflict;
check(errors.length===1 && !pending[5].body,"保存冲突只回读，不自动提交");
pending[5].resolve(resolved);
await flush();
check(seen.at(-1)==="已空","冲突后按服务实际状态展示");
const revoked=work.run();void work.run();
pending[6].reject(Error("当前空间已停止提供频道记录。"));
await revoked;
check(errors.length===2 && pending.length===7,"授权撤销立即上报且不补读");
const late=work.run();
work.dispose();pending[7].resolve(initial);
await late;
check(seen.at(-1)==="已空","已切换空间的迟到回复不能再展示");
console.log("频道同数换源、冲突草稿、请求合并与撤权保护通过。");
