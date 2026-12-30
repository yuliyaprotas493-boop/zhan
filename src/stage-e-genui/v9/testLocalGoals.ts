import {checksum,suggestKind,summary,validated,type LocalOrder} from "./localGoals.ts";
function check(pass:unknown,message:string):asserts pass{
  if(!pass)throw Error(message);
}
async function refuse(value:unknown,key?:string){
  try{await validated(value,key)}catch{return}
  throw Error("未经核对的数据未被拦下");
}
async function main(){
  for(const [question,kind] of [
    ["核算这次支出和余额","budget"],["假期用电有什么风险","risk_report"],
    ["周末帮忙写一封邀请信","document"],["把下周工作分三步","plan"]]){
    check(suggestKind(question)===kind,"建议的办理内容有误");
  }
  const id=crypto.randomUUID(),revision=crypto.randomUUID();
  const models={author:"测试资源一",review:"测试资源二"};
  const team={author:{id:"mem_"+"a".repeat(24),name:"起草成员"},review:{id:"mem_"+"b".repeat(24),name:"复核成员"}};
  const item:LocalOrder={id,kind:"budget",team,models,at:1,text:"核算这次费用",maxCalls:4,state:"interrupted",accepted:null,
    meter:{calls:1,measured:0,completed:0,prompt:0,completion:0,phase:"checking"}};
  const page={version:1,liveDispatch:false,actionAllowed:false,revision,enabled:true,models,rows:[item],more:false};
  await validated(page);
  await validated({...page,item},id);
  check(summary(item)==="办理中断","中断不可作交付");
  for(const changed of [{liveDispatch:true},{actionAllowed:true},{models:{...models,author:models.review}},
      {preferences:{other:id}},{preferences:{plan:"bad"}},{rows:[item,item]}]){
    await refuse({...page,...changed});
  }
  const seal=await checksum("仅用于拒绝测试");
  await validated({...page,preferences:{budget:id},resetSeals:{budget:seal}});
  for(const resetSeals of [{},null,{plan:seal},{budget:"bad"},{budget:seal,plan:seal}]){
    await refuse({...page,preferences:{budget:id},resetSeals});
  }
  for(const changed of [{learnOffer:{maxCalls:1,seal,text:"不应出现",model:"other",role:"xingbu"}},{state:"ready"},{state:"accepted",accepted:5},{state:"checking"},
    {state:"stopped",seal},{kind:"other"},{maxCalls:8},{team:{author:team.author,review:team.author}},
    {team:{author:team.review,review:team.author}},{origin:id},{origin:crypto.randomUUID()},
    {formatMatched:true},{method:{formal:true}},{meter:{...item.meter,measured:2}},{meter:{...item.meter,calls:5}},
    {proof:{step:{action:item.kind,revision:3},snapshot:seal,text:"未核原文"}}]){
    await refuse({...page,item:{...item,...changed}},id);
  }
}
void main().then(()=>console.log("本机任务分类、身份、权限、登记与原件缺失的拒绝检查通过。"));
