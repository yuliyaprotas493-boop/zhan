import {duration,framePolicy,publicAddress,remaining,projectLocal,readLocal,findText} from "./webViewer.ts";

function check(ok:unknown) {if (!ok) throw Error("受限浏览验证未通过");}
const address=(s:string)=>publicAddress(s,"console.demo.com");
check(address("docs.demo.com/manual")?.href==="https://docs.demo.com/manual");
for (const s of ["","/path","//docs.demo.com","http://docs.demo.com","file:///tmp/file","javascript:alert(1)",
  "data:text/html,test","https://user:pass@docs.demo.com","127.0.0.1","https://2130706433","0x7f000001",
  "https://[::1]","localhost","desk.localhost","desk.local","desk.lan","desk.home.arpa","console.demo.com",
  "https://docs.demo.com:1234","https://docs.demo.com?token=test","https://docs.demo.com\\path"]) check(!address(s));
const permit={tab:7,until:duration,deadline:duration};
check(remaining(permit,7,0,0)===60 && remaining(permit,8,0,0)===0 && !remaining(undefined,7));
check(!remaining(permit,7,duration,0) && !remaining(permit,7,0,duration));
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
