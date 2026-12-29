from localui import connected,expect,json,Path,urlsplit
import re,hashlib,subprocess
here=Path(__file__).resolve().parent
n=int(here.name[5:])
assert n in (18,19,20)
scene=here.parent/f'blind{n}'
frozen=Path('/opt/zhan-history/site-11/docs/batch3/round22/frozen/field18-20-precommit.log').read_text().splitlines()
def digest(path): return hashlib.sha256(path.read_bytes()).hexdigest()
for path in [here/'wish.txt',here/'SHA256SUMS']:
    assert f'{digest(path)}  {path}' in frozen
subprocess.run(['sha256sum','--check','--status','SHA256SUMS'],cwd=here,check=True)
wish=(here/'wish.txt').read_text()
url,=set(re.findall(r'http://127\.0\.0\.1:\d+/stage-e-genui\.html',scene.with_suffix('.log').read_text()))
key=json.loads((scene/'work/.owner').read_bytes())
record=dict(chromium=None,sha256=digest(here/'wish.txt'),posts=0,status=None,id=None,outside=0)
def isgoal(r): return r.method=='POST' and urlsplit(r.url).path.endswith('/goals')
def guard(route):
    req=route.request
    if urlsplit(req.url).netloc!=urlsplit(url).netloc:
        record['outside']+=1
        return route.abort()
    if isgoal(req):
        if record['posts'] or wish not in json.dumps(req.post_data_json,ensure_ascii=False): return route.abort()
        record['posts']+=1
    route.fallback()
with (here/'submit.log').open('x') as log:
    try:
        with connected(url,key) as p:
            record['chromium']=p.context.browser.version
            p.route("**/*",guard)
            p.get_by_role('button',name='说说我的想法',exact=True).click()
            field=p.locator('textarea:visible')
            field.fill(wish)
            expect(field).to_have_value(wish)
            with p.expect_response(lambda r:isgoal(r.request),timeout=45000) as future:
                p.get_by_role('button',name='交给绽',exact=True).click()
            reply=future.value
            record['status']=reply.status
            ident,=set(re.findall(r'\bg-[0-9a-f]{10}\b',reply.text()))
            record['id']=ident
            assert reply.ok and record['posts']==1 and not record['outside']
    finally:
        print(json.dumps(record),file=log)
