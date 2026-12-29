import json
for tag,factor in [('base',2),('candidate',1)]:
 rows=[json.loads(s) for s in open(tag+'.jsonl')]
 assert sum('case'in r for r in rows)==59
 print(tag,'failed',[r['case'] for r in rows if r.get('passed')==False])
 for r in rows:
  if 'round' in r:
   counts={}
   for path,size in r['reads']:
    if path.endswith('project.json'):continue
    assert size==16384
    counts[path]=counts.get(path,0)+1
   assert len(counts)==r['n']*2 and set(counts.values())=={factor}
   assert len(r['reads'])==r['n']*2*factor+(3-factor)*int(r['pair'].endswith('sealed'))
 extra=[json.loads(s) for s in open('extra-'+tag+'.jsonl')]
 assert len(extra)==31
 for r in extra[1:]:
  if r['case']=='many_in_one':
   assert len(r['reads'])==r['n']*factor+(3-factor)*r['sealed']
  else:assert r['passed']
 print(tag,'extra passed',len(extra)-1)
