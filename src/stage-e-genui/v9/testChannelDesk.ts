import { counts, groups, summary, taskTree, taskRelations, validLines, type Entry } from "./channelDesk.ts";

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
