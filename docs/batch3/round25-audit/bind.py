"""Match one owner submission log to each exact original before checking trials."""
from pathlib import Path
import json,hashlib
from baseline import S,D,A,CASES,sha
if not __debug__: raise SystemExit('assertions required')
known=json.loads((D/'goals.json').read_bytes()) if (D/'goals.json').exists() else {}
for name,n in CASES.items():
    src=S/name/'click.log'
    if not src.is_file() or not src.stat().st_size: continue
    goal,=(S/name/'work/goals').glob('g-*/mandate.json')
    gid=goal.parent.name
    row=json.loads(src.read_bytes())
    assert row==dict(chromium='156.0.8078.79',id=gid,number=n,sha256=sha(A/f'blind{n}/wish.txt'),status=200,posts=['goals'],outside=0)
    assert json.loads((D/f'reviewer-{name}.json').read_bytes())==json.loads((S/name/'trial-reviewer.json').read_bytes())
    assert known.setdefault(name,gid)==gid
    log=D/f'{name}-submit.log'
    if log.exists():assert log.read_bytes()==src.read_bytes()
    else:log.write_bytes(src.read_bytes())
assert len(set(known.values()))==len(known)
(D/'goals.json').write_text(json.dumps(known,indent=2)+'\n')
print(known)
