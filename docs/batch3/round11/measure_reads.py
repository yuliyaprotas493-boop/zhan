from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter
from statistics import median
from stage_e.local_project import open_project
from stage_e.roster import project_members
from stage_e.member_activity import member_activity
with TemporaryDirectory() as d:
    r=Path(d)
    p=r/'source'
    p.mkdir()
    for i in range(4): (p/str(i)).write_text('thing')
    h=open_project(r/'work',p,'清单')
    result=h.submit_text('清单',request_id='perf')
    assert result['status']=='awaiting_review'
    samples={'directory':[],'profile':[]}
    for _ in range(32):
        t=perf_counter()
        directory=project_members(h,directory=True)
        assert sum(x['receipts'] for x in directory['operators'])==4
        t2=perf_counter()
        profile=member_activity(h,directory['operators'][1]['id'])
        assert profile['current'][0]['receipts']>=1
        samples['directory'].append(round((t2-t)*1000,3))
        samples['profile'].append(round((perf_counter()-t2)*1000,3))
    for key,values in samples.items(): print(key,'ms',median(values), sorted(values)[30],values)
    h.close()
