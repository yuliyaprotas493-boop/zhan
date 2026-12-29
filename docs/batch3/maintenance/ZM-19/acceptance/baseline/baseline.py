"""Observe only preparation and manual inspection. Never sign a decision."""
from fixture import *
def run(app,archive,dest):
    isolate()
    record=dict(start=utc(),fixture=BASE,wish=WISH,archive=sha(archive.read_bytes()))
    assert record['archive']=='7c6d53cea6da447fd1b4e150c97ecd4ae86995fe1cf67676ec7a04744fd5d660'
    with TemporaryDirectory() as temp:
        kit=Project(app,Path(temp),record)
        record['package']=kit.cli('check')
        assert record['package']['revision']=='b29ae860a77c7e9936c0b17bdc768b2795a60a25'
        kit.setup()
        with chromium() as browser:
            with kit.opened(browser,True,True) as page:
                g=kit.issue(page)
                record['issued']=kit.orders()
                print('issued',record['issued'],flush=True)
                d=kit.root/'review-copy'
                kit.cli('inspect',*kit.details(g),'--destination',d,fail=True)
                assert not d.exists()
                kit.respond(g)
                wait_for(kit.stage(g)/'trial-1.json',90)
                record['before']=kit.orders()
                t0=time.monotonic()
                count=0
                while time.monotonic()-t0<6:
                    assert not d.exists()
                    count+=1
                    time.sleep(.2)
                record['negativeWindow']=dict(checks=count,ms=round((time.monotonic()-t0)*1000))
                record['beforeHash']=kit.check(g)
                t=kit.cli('inspect',*kit.details(g),'--destination',d)
                assert t['round']==1 and t['original']==WISH
                record['copy']=files(d)
                assert record['copy']==expected(revision())
                record['after']=kit.orders()
                print('manual',record['after'],flush=True)
            with kit.opened(browser):
                record['restarted']=kit.orders()
            record['afterHash']=kit.check(g)
            assert record['afterHash']==record['beforeHash']
            assert record['before']==record['after']==record['restarted']==dict(limit=4,goals=[dict(goal=g,stage='等待独审 · 第 1 轮')])
    record.update(finish=utc(),signedDecision=False,accepted=False)
    save(dest,record)
if __name__=='__main__':run(*(Path(arg).resolve() for arg in sys.argv[1:]))
