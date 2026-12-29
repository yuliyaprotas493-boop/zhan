from localui import connected,Path,json,expect,urlsplit
import hashlib
url="http://127.0.0.1:35271/stage-e-genui.html"
key=json.loads(Path("/opt/zhan-history/site-09/blind6/work/.owner").read_bytes())
wish=Path("wish.txt").read_text()
assert hashlib.sha256(wish.encode()).hexdigest()=="dc795f09242bf7715b09626c575c5485d1cfa797277c49d82c1cf1abafd41b7a"
posts=[]
def request(r):
    if r.method=="POST":
        data=r.post_data or ""
        match=wish in data or json.dumps(wish)[1:-1].lower() in data.lower()
        posts.append(match)
        print("POST",urlsplit(r.url).path.replace(key,"***"),"原话",match)
def response(r):
    if r.request.method=="POST":
        print("HTTP",r.status,urlsplit(r.url).path.replace(key,"***"))
with connected(url,key) as p:
    p.on("request",request)
    p.on("response",response)
    def show():print(p.locator("body").aria_snapshot().replace(key,"***"))
    show()
    p.get_by_role("button",name="说说我的想法").click()
    box=p.get_by_role("textbox")
    box.fill(wish)
    expect(box).to_have_value(wish)
    show()
    Path("once").touch(exist_ok=False)
    print("点击交给绽 1")
    p.get_by_role("button",name="交给绽",exact=True).click()
    p.wait_for_timeout(2000)
    show()
    p.wait_for_timeout(6500)
    show()
    print("含原话 POST 数",sum(posts))
    assert sum(posts)==1
