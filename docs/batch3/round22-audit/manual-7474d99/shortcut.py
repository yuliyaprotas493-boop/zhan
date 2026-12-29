"""Real local requests, no authorizations other than creation of one discussion per workspace."""
from pathlib import Path
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"blind14"))
from localui import session,expect,urlsplit
content="在家练字🙂\n写十分钟"
outputs=[]
for keyboard in (True,False):
    with session(sys.argv[1]) as p:
        writes=[]
        def log(route):
            req=route.request
            if req.method!="GET":
                endpoint=urlsplit(req.url).path
                writes.append((req.method,endpoint,req.post_data_json))
                if req.method!="POST" or endpoint!="/api/stage-e/deliberations":return route.abort()
            route.fallback()
        p.route("**/*",log)
        btn=lambda s:p.get_by_role("button",name=s,exact=True)
        btn("说说我的想法").click()
        box=p.get_by_role("textbox")
        for value in ("","   ","超"*1025):
            box.fill(value)
            expect(btn("仅讨论")).to_be_disabled()
            box.press("Control+Enter")
            p.wait_for_timeout(250)
            assert not writes,writes
            expect(box).to_be_visible()
        print("Keyboard" if keyboard else "Mouse","empty, whitespace and over-limit produce zero writes.")
        box.fill(content)
        btn("清空").click()
        expect(box).to_have_value("")
        btn("撤销清空").click()
        expect(box).to_have_value(content)
        with p.expect_response(lambda r:r.request.method=="POST" and r.url.endswith("/deliberations")) as response:
            if keyboard:box.press("Control+Enter")
            else:btn("仅讨论").click()
        expect(btn("修改想法")).to_be_visible()
        assert response.value.ok and len(writes)==1
        result=response.value.json()
        assert result["text"]==content==result["original"]==writes[0][2]["text"]
        assert result["actionAllowed"] is False
        outputs.append((result["original"],result["status"],result["revision"],result["actionAllowed"]))
        print("One write",writes[0][:2],outputs[-1])
        btn("返回").click()
        expect(p.get_by_role("main").get_by_role("button",name="在家练字")).to_have_count(1)
        assert len(writes)==1
assert outputs[0]==outputs[1]
print("PASS")
