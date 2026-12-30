import {duration,framePolicy,grant,mayDrive,publicAddress,remaining,projectLocal,readLocal,findText,scrollPosition,
  activityLimit,describe,recent,revocations,turnResult,type Activity} from "./webViewer.ts";

function check(ok:unknown) {if (!ok) throw Error("受限浏览验证未通过");}
const address=(s:string)=>publicAddress(s,"console.demo.com");
check(address("docs.demo.com/manual")?.href==="https://docs.demo.com/manual");
for (const s of ["","/path","//docs.demo.com","http://docs.demo.com","file:///tmp/file","javascript:alert(1)",
  "data:text/html,test","https://user:pass@docs.demo.com","127.0.0.1","https://2130706433","0x7f000001",
  "https://[::1]","localhost","desk.localhost","desk.local","desk.lan","desk.home.arpa","console.demo.com",
  "https://docs.demo.com:1234","https://docs.demo.com?token=test","https://docs.demo.com\\path"]) check(!address(s));
const permit={tab:7,operator:"owner" as const,until:duration,deadline:duration};
check(remaining(permit,7,0,0)===60 && remaining(permit,8,0,0)===0 && !remaining(undefined,7));
check(!remaining(permit,7,duration,0) && !remaining(permit,7,0,duration));
for (const who of ["reader","owner"] as const) {
  const live=grant(7,who);
  const other=who==="reader" ? "owner" : "reader";
  check(mayDrive(live,7,who) && !mayDrive(live,7,other));
  check(!mayDrive(live,8,who) && !mayDrive(undefined,7,who));
  check(!mayDrive(live,7,who,live.until,0) && !mayDrive(live,7,who,0,live.deadline));
}
check(scrollPosition(40,100,250)===100 && scrollPosition(-10,100,250)===0);
check(scrollPosition(110,100,250)===250 && scrollPosition(0,0,250)===0 && scrollPosition(40,100,0)===0);
let activity:Activity[]=[];
for (let i=1;i<=activityLimit+5;i++) activity=recent(activity,"reader","down",i);
check(activity.length===activityLimit && activity[0].at===activityLimit+5 && activity.at(-1)?.at===6);
check(Object.keys(activity[0]).sort().join()==="at,key,operator" && describe(activity[0])==="共读窗口 · 已下翻");
check(Object.keys(revocations).every(key=>describe({key:key as keyof typeof revocations,
  operator:"owner",at:2}).startsWith("主窗口 · ")));
check(turnResult(-1,10,0,20,100)==="up" && turnResult(1,10,30,20,100)==="down");
check(turnResult(1,80,80,20,100)==="bottom" && turnResult(-1,0,0,20,100)==="top");
check(turnResult(1,0,0,100,100)==="fits" && turnResult(1,5,5,100,200)==="failed");
check(turnResult(1,0,0,0,100)==="failed");
check(framePolicy.includes("default-src 'none'") && framePolicy.includes("script-src 'none'"));
for (const input of [new File(["abc"],"doc.js"),new File([],"doc.txt"),new File(["a\0b"],"doc.html")]) {
  let blocked=false;
  try {await readLocal(input);} catch {blocked=true;}
  check(blocked);
}
if (typeof document!=="undefined") {
  const page=projectLocal("qa.html",'<title>核对</title><style>body{display:none}</style><h1>标题</h1>'+
    '<a href="#total">看表格</a><ol><li onclick="alert()">文字 文字</li></ol><table id="total"><tr><td>30</td></tr></table>'+
    '<form><input value="秘密"></form><script>throw Error("脚本")</script><iframe></iframe>');
  check(page.title==="核对" && page.targets.get("total")?.tagName==="TABLE");
  check(!page.body.querySelector("iframe,style,script,[onclick],input,form,[href]"));
  check(page.body.querySelector("button")?.disabled && !!page.body.querySelector("ol li"));
  const first=findText(page.body,"文字"),second=findText(page.body,"文字",first);
  check(first?.startOffset===0 && second?.startOffset===3);
}
