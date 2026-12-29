"""An offline, script-free view of the actual unretouched Chromium captures from snapshots.py."""
from base64 import b64encode
from hashlib import sha256
import json
from pathlib import Path
import sys


def build(root):
    meta = {v:json.loads((root/v/"index.json").read_bytes()) for v in ("before","after")}
    def shot(v, name, alt):
        data=(root/v/(name+".png")).read_bytes()
        if sha256(data).hexdigest()!=meta[v]["images"][name]:
            raise ValueError("截图摘要与浏览器记录不符")
        return f'<img alt="{alt}" width="390" height="844" src="data:image/png;base64,{b64encode(data).decode()}">'
    def photo(v, name, alt):
        label = "之前" if v=="before" else "现在"
        return f'<figure><figcaption><b>{label}</b> {alt}</figcaption>{shot(v,name,alt)}</figure>'
    a,b=meta.values()
    assert (a["width"],a["height"],a["version"],a["inputLength"]) == (b["width"],b["height"],b["version"],26)
    assert not a["outside"] and not b["outside"] and a["expectedRemaining"]==b["expectedRemaining"]==998
    return """<!doctype html>
<html lang="zh-CN"><head><meta charset="utf-8">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; img-src data:; style-src 'unsafe-inline'">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>绽 · 我现在能做什么</title>
<style>
*{box-sizing:border-box}body{margin:0;background:#f7f7f3;color:#172f2c;font:16px/1.7 system-ui,"PingFang SC","Microsoft YaHei",sans-serif}
main{width:min(910px,100%);margin:auto;padding:26px clamp(16px,4vw,40px) 56px}strong{font-weight:650}header{display:flex;align-items:center;justify-content:space-between;gap:8px;padding-bottom:16px;border-bottom:1px solid #ccd5ce}
header b{font:600 23px serif;letter-spacing:.07em}small,footer{font-size:13px;color:#4c635f}h1{font:600 clamp(27px,4vw,38px)/1.35 Georgia,"Songti SC",serif;margin:26px 0 10px}
p{margin:0 0 18px}h2{font-size:21px;margin:12px 0 6px;letter-spacing:.005em}section{padding:22px 0;border-top:1px solid #ccd5ce}
.cards{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:clamp(8px,2.4vw,22px)}
figure{margin:0;max-width:390px}img{display:block;width:100%;height:auto;border-radius:16px;box-shadow:0 7px 23px #19333410;border:1px solid #d4dcd8}
figcaption{font-size:14px;min-height:42px}figcaption b{display:inline-block;background:#dfebe4;border-radius:6px;padding:2px 7px;color:#155d4d;margin-right:3px}
figure:first-child figcaption b{background:#e9e8e0;color:#655e59}label{cursor:pointer;display:block;font-size:15px;font-weight:600;border-radius:24px;padding:9px 16px;text-align:center;color:#365c54}
nav{display:flex;gap:3px;background:#e7ebe5;padding:4px;border-radius:26px;margin:23px 0}nav label{flex:1}
input{position:absolute;width:1px;height:1px;pointer-events:none;opacity:0}
#a:checked~nav [for=a],#b:checked~nav [for=b],#c:checked~nav [for=c]{color:white;background:#165948}
#a:focus-visible~nav [for=a],#b:focus-visible~nav [for=b],#c:focus-visible~nav [for=c]{outline:3px solid #ed9d61}
section{display:none}#a:checked~.a,#b:checked~.b,#c:checked~.c{display:block}
.c .cards{align-items:start}.notes{padding:6px 10px}.notes h2{margin-top:0}
footer{margin-top:20px;border-top:1px solid #ccd5ce;padding:18px 0}footer p{margin-bottom:8px}
@media(max-width:620px){main{padding-top:16px}header b{font-size:19px}header small{font-size:11px}label{font-size:14px;padding:9px 2px}
p{font-size:15px}section{padding-top:4px}.c .cards{grid-template-columns:1fr}figcaption{min-height:72px;font-size:13px}figcaption b{display:table;margin-bottom:4px}
img{border-radius:10px}.notes{padding:4px}.c img{margin:auto;width:min(100%,330px)}footer p{font-size:12px}}
@media print{nav{display:none}section{display:block;break-before:page}img{max-height:720px;object-fit:contain}}
</style></head><body><main>
<header><b>绽 · 版本对照</b><small>2026.12.26　/　本机试用实拍</small></header>
<h1>只记得“木棉”，也能接着上次办。</h1>
<p>同样的手机屏宽，同样的文字。这里展示实际浏览器画面，可以切换对照。所有内容都留在这个文件里。</p>
<input name="view" id="a" type="radio" checked><input name="view" id="b" type="radio"><input name="view" id="c" type="radio">
<nav aria-label="切换实拍"><label for="a">找回想法</label><label for="b">边写边看</label><label for="c">继续比较</label></nav>
<section class="a"><h2>从中间几个字，找回原话</h2><p>存下两条想法，关掉页面再回来。一条关于木棉树，另一条关于旧书。在菜单输入“木棉”，看搜索框下方。</p>
<div class="cards">""" + photo("before","menu","任务页有记录，菜单没找到") + photo("after","menu","点匹配的想法就能继续") + """</div></section>
<section class="b"><h2>还剩多少字，写的时候就知道</h2><p>看输入框右上角。这句话连同表情一共 26 个字。上限 1,024 字，还能写 998 字。超过上限时会告诉你要删多少字。</p>
<div class="cards">""" + photo("before","count","快到上限时没有提示") + photo("after","count","输入时能看到剩余字数") + """</div></section>
<section class="c"><div class="cards"><div class="notes"><h2>原来的做法还在</h2>
<p>之前打算从石桥出发。找到这条想法以后，又加上“从小码头出发”。等保存完成，关掉页面重开，再搜一次“木棉”。</p>
<p><strong>两条路线都在。</strong> 你可以继续补材料、比较，也可以先放下。</p>
<h2>你可以在本机试</h2><p>在“说说我的想法”里写下一个周末计划，选“仅讨论”。加两个做法，下次从右下角菜单搜几个字。</p>
<p>这个动作只保存讨论，不替你买票、订车或把内容发给别人。</p></div>""" + shot("after","continue","重新连接后，石桥和小码头两种做法都保留在同一讨论里") + """</div></section>
<footer><p>这是日常能用的界面变化。让组织自动修改软件还需要另配本地模型、授权源码和独立审查人。默认试用包没有这些配置。</p>
<p>""" + f'旧版 {a["revision"][:7]}　新版 {b["revision"][:7]}　Chromium {b["version"]}　390 × 844　演练数据</p>' + """</footer>
</main></body></html>"""


if __name__=="__main__":
    Path(sys.argv[2]).write_text(build(Path(sys.argv[1])),encoding="utf-8")
