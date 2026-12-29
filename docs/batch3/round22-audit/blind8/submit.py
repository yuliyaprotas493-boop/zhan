from localui import connected,Path,json,expect,urlsplit
import hashlib
url="http://127.0.0.1:37797/stage-e-genui.html"
key=json.loads(Path("/opt/zhan-history/site-09/blind8/work/.owner").read_bytes())
wish=Path("wish.txt").read_text()
assert hashlib.sha256(wish.encode()).hexdigest()=="561cc50c10e13c48a253d14bbdac435017ae7dcef72ab9b426c891bd1eb60dca"
posts=[]
responses=[]
def ids(x):
    if isinstance(x,dict):
        for k,v in x.items():
            if k.lower() in ("id","goalid","goal_id","gid","task_id") and isinstance(v,str):
                print(k,v.replace(key,"***"))
            ids(v)
    if isinstance(x,list):
        for obj in x:ids(obj)
def request(r):
    if r.method=="POST":
        data=r.post_data or ""
        match=wish in data or json.dumps(wish)[1:-1].lower() in data.lower()
        posts.append(match)
        print("POST",urlsplit(r.url).path.replace(key,"***"),"原话",match)
def response(r):
    if r.request.method=="POST":
        responses.append(r)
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
    for r in responses:
        if urlsplit(r.url).path.endswith("/goals"):
            obj=r.json()
            print("fields",list(obj.keys()))
            ids(obj)
