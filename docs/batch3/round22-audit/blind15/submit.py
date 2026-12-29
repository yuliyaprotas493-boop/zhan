from localui import connected,Path,json,expect,urlsplit
import hashlib,re,sys
if not __debug__ or len(sys.argv)!=3:raise SystemExit("usage: python -B submit.py URL DATA")
url=sys.argv[1]
data=Path(sys.argv[2])
if not re.fullmatch(r"http://127\.0\.0\.1:[1-9][0-9]{3,4}/stage-e-genui\.html",url) or not 1024<=urlsplit(url).port<=65535:
    raise SystemExit("invalid URL")
owner=data/"work/.owner"
if data!=Path("/opt/zhan-history/site-09/blind15") or owner.resolve(strict=True)!=owner or not owner.is_file():
    raise SystemExit("invalid data")
if Path.cwd()!=Path(__file__).resolve().parent:raise SystemExit("wrong cwd")
key=json.loads(owner.read_bytes())
if not isinstance(key,str) or not key:raise SystemExit("invalid local data")
sys.excepthook=lambda typ,value,tb:print("submit error",typ.__name__,file=sys.stderr)
wish=Path("wish.txt").read_text()
assert hashlib.sha256(wish.encode()).hexdigest()=="cce74e0463da1e540599aef534a2d1534543fa3fab93693a9ae960d2d29ce9ea"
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
    print("含原话 POST 数",sum(posts))
    assert sum(posts)==1
    for r in responses:
        if urlsplit(r.url).path.endswith("/goals"):
            obj=r.json()
            print("goal response")
            ids(obj)
