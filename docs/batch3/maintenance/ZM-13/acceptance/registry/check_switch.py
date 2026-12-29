"""Verify scheduler selection on three workspace changes without starts or grants."""
from pathlib import Path
exec(Path('checks.py').read_text().split('with TemporaryDirectory(dir=Path.cwd())')[0])
row=NS(id='project-a',revision='sample-a',phase='granted',package='mock')
Journal=lambda *_: NS(profile=Path.cwd(),exists=lambda:True,entries=lambda:[row],live=lambda _:True)
text_programs=NS(_seal=lambda *_:None)
calls=[]
class TestSupervisor(Supervisor):
    def _launch(self,item):
        calls.append(item.id)
        return Waiting('fixed')
for selected in [None,'project-b',None,'project-a']:
    cur=NS(personal=not selected,desktop=NS(profile=None,owner=None),info={},
           host=NS(workbench=NS(trial=NS(digest='mock'))))
    s=TestSupervisor(cur,NS(plan={'id':selected}))
    s.start()
    if s.worker:
        with s.lock:
            assert s.lock.wait_for(lambda:bool(s.parked),timeout=2)
    s.close()
    print('foreground',selected or 'personal','launch calls',len(calls))
assert calls==['project-a']*3
