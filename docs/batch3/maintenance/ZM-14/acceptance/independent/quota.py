"""A disposable project with one commissioned order must remain full after the statement."""
from independent import Independent, cli
t=Independent()
try:
    t.setUp()
    t.interrupted()
    f=t.f
    def probe(phase):
        code,body,_=f.send(requestId="fixture:quota:"+phase,text="夹具额度检查，不应创建工单。")
        t.assertEqual((code,body.get("orderLimitReached")),(409,True))
        t.assertEqual([p.name for p in (f.work/"goals").glob("g-*")],[f.goal])
        orders=cli.orders(f.data)
        t.assertEqual((orders["limit"],len(orders["goals"])),(1,1))
        print(phase,code,"orderLimitReached",body.get("orderLimitReached"),orders["goals"][0]["stage"],flush=True)
        t.unreleased()
    probe("before")
    t.valid(t.submit())
    probe("after")
    f.close()
    f.open()
    probe("after-restart")
finally:
    assert t.doCleanups()
