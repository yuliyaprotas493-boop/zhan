"""Explicitly authorized UI submission. Log status and id only. Never retry."""
from localui import connected, Path, urlsplit
import re, json, hashlib, subprocess, sys
here=Path(__file__).resolve().parent
def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()
def isgoal(req):
    return req.method=='POST' and urlsplit(req.url).path.endswith('/goals')
def matching(data,value):
    if isinstance(data,dict):
        return sum(matching(v,value) for v in data.values())
    if isinstance(data,list):
        return sum(matching(v,value) for v in data)
    return int(data==value)
def deliver():
    if len(sys.argv)!=4 or sys.argv[1]!='--dispatch' or sys.argv[3]!=digest(here/'SHA256SUMS'):
        raise ValueError
    scene=Path(sys.argv[2]).resolve(strict=True)
    if not scene.is_relative_to(here.parent) or scene.name[-2:]!=here.name[-2:]:
        raise ValueError
    for file in ('SHA256SUMS','SUBMIT_SHA256SUMS'):
        subprocess.run(['sha256sum','--check','--status',file],cwd=here,check=True)
    wish=(here/'wish.txt').read_text()
    url,=set(re.findall(r'http://127\.0\.0\.1:\d+/stage-e-genui\.html',scene.with_suffix('.log').read_text()))
    key=json.loads((scene/'work/.owner').read_bytes())
    sent=wish.removesuffix("\n")
    if sent!=wish.strip() or not sent or wish!=sent+"\n":
        raise ValueError
    record=dict(chromium=None,sent=hashlib.sha256(sent.encode()).hexdigest(),sha256=digest(here/'wish.txt'),posts=0,status=None,id=None,outside=0,blocked=0)
    def guard(route):
        req=route.request
        if urlsplit(req.url).netloc!=urlsplit(url).netloc:
            record['outside']+=1
            return route.abort()
        if req.method not in ('GET','HEAD','OPTIONS'):
            if not isgoal(req) or record['posts'] or matching(req.post_data_json,sent)!=1:
                record['blocked']+=1
                return route.abort()
            record['posts']+=1
        route.fallback()
    with (here/'dispatch.log').open('x') as log:
        try:
            with connected(url,key) as p:
                record['chromium']=p.context.browser.version
                p.route('**/*',guard)
                p.get_by_role('button',name='说说我的想法',exact=True).click()
                field=p.locator('textarea:visible')
                field.fill(wish)
                if field.input_value()!=wish:
                    raise ValueError
                with p.expect_response(lambda r:isgoal(r.request),timeout=45000) as future:
                    p.get_by_role('button',name='交给绽',exact=True).click()
                reply=future.value
                record['status']=reply.status
                ident,=set(re.findall(r'\bg-[0-9a-f]{10}\b',reply.text()))
                record['id']=ident
                if not reply.ok or record['posts']!=1 or record['outside'] or record['blocked']:
                    raise ValueError
        finally:
            print(json.dumps(record),file=log)
if __name__=='__main__':
    try:
        deliver()
    except Exception as err:
        print('STOP',type(err).__name__,file=sys.stderr)
        sys.exit(1)
