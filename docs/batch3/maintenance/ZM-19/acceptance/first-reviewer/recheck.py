"""Cross-check the two published runs and their pre-run checksums using only the standard library."""
from pathlib import Path
import json
from audit import inspect, sha
root=Path(__file__).resolve().parent
assert __debug__
for line in (root/'SHA256SUMS').read_text().splitlines():
    digest,name=line.split('  ')
    assert Path(name).name==name and sha((root/name).read_bytes())==digest
assert sha((root/'checks.py').read_bytes())=='4356ab40c95556066db5bf3627745c73826effbcf86713a02e1213b77b1d590c'
assert sha((root/'fixture.py').read_bytes())=='d908a700b1a7f20eeafeaa4b5587c454c2eecff4d6243698c771cc3dff10cc29'
package=json.loads((root/'check.json').read_bytes())
assert package==dict(mode='linux-project-v1',revision='1398babeb87feba022702ee56028ed83792c8d1c',manifestSha256='14fca09b396d1b32fd9c60d7ae0083c4154b99cbc6650feb48f925392accc3e7',files=260)
rights,scope=[inspect(root/name) for name in ['rights.json','scope.json']]
assert rights['archive']==scope['archive']=='f2025078a90a0b66ab5d1c9043cf6f533050d42e3f87b89be1967e42a5298604'
assert rights['package']==scope['package']==package
assert rights['finish']<scope['start']
assert len({k for r in (rights,scope) for k in r['keyHashes'].values()})==5
assert len({g for r in (rights,scope) for g in r['words']})==4
cases=rights['cases']
assert len(cases)==27
for name in ['stopped','wrong-key','author-identity','changed-readme','missing-readme','changed-title','missing-title','public-dir','unrelated-file','invalid--1','invalid-3601']:
    assert cases[name]['rc']==1
for name in ['invalid-0.5','no-selector','both-selectors']:
    assert cases[name]['rc']==2
for name in ['stop-after-start','other-inbox','edited-copy','lost-copy-file','missing-copy','other-after-loss']:
    assert [row['status'] for row in cases[name]['orders']]==['attention']
assert cases['race-goal']['orders'][0]['status']=='received'
assert cases['race-current']['orders'][0]['status']=='existing'
assert rights['snapshots']['race']['orders']==rights['snapshots']['after-loss']['orders']
assert rights['snapshots']['after-loss']['box']==dict(dirs=[],files={})
print('试件编号均与工单指针相符，共 4 张单，5 份不同身份。')
assert len(scope['cases'])==4
assert scope['cases']['manual-first']['orders'][0]['status']=='attention'
assert scope['cases']['chosen-pending']['orders'][0]['status']=='waiting'
