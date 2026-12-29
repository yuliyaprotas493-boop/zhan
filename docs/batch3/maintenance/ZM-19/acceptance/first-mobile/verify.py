"""Recompute public evidence without importing the application or executing user samples."""
from collections import Counter
from hashlib import sha256
from pathlib import Path
import argparse
import json
import re
import struct
import zlib

ROOT=Path(__file__).resolve().parent
FIX=json.loads((ROOT/'fixture.json').read_bytes())
def digest(b):
    return sha256(b).hexdigest()


def sha(name):
    return digest((ROOT/name).read_bytes())


def file_hashes(texts):
    return {k:digest(v.encode()) for k,v in texts.items()}


def check_png(path,w,h):
    raw=path.read_bytes()
    assert raw[:8]==b'\x89PNG\r\n\x1a\n' and struct.unpack('>II',raw[16:24])==(w,h)
    i=8
    while i<len(raw):
        length=struct.unpack('>I',raw[i:i+4])[0]
        data=raw[i+4:i+8+length]
        assert zlib.crc32(data)==struct.unpack('>I',raw[i+8+length:i+12+length])[0]
        i+=length+12
    assert i==len(raw) and data[:4]==b'IEND'


def audit(path):
    content=path.read_text()
    assert not re.search(r'(?i)#launch=|https?://|/workspace/|/tmp/|PRIVATE KEY|\b(?:token|secret|cookie)\b',content)
    r=json.loads(content)
    assert path.parent.name==r['run']
    assert r['protocol']==sha('PROTOCOL.md') and r['fixtureSha256']==sha('fixture.json')
    assert sha('scripts/run-'+r['scriptSha256'][:14]+'.py')==r['scriptSha256']
    images=sorted(path.parent.glob('*.png'))
    assert {p.stem for p in images}=={s['name'] for s in r.get('screens',[])}
    for file in images:
        check_png(file,r['width'],r['height'])
    summary=dict(run=r['run'],status=r['status'],width=r.get('width'),mode=r.get('mode'),
                 recordSha256=digest(content.encode()),images=len(images),revision=r['revision'],
                 zip=r['archiveSha256'],issues=r.get('issues',[]))
    if r['status']=='incomplete':
        summary['interrupted']=r['interrupted']
        return summary
    assert r['checkedRevision']==r['revision'] and r['installUnchanged']
    candidate=json.loads((ROOT/'candidates'/(r['revision'][:8]+'.json')).read_bytes())
    assert all(r[k]==v for k,v in candidate.items())
    assert r['nice']==12 and r['cpuCount']==1
    assert r['mode']==FIX['widthModes'][str(r['width'])]
    assert len(r['sessions'])==2 and all(s['exit']==0 for s in r['sessions'])
    assert r['live'] and all(x['value'] is False for x in r['live'])
    assert r['fixture'] and not (r['sampleExecuted'] or r['ownerAccepted'] or r['reviewDecisionIssued'])
    assert not r['failures'] and all(s['overflow']<=1 for s in r['screens'])
    ops=Counter(c['command'] for c in r['commands'])
    assert ops==Counter(dict(check=1,identity=2,orders=5,checkout=1,submit=1,**{'receive-reviews':2}))
    assert all(c['exit']==0 for c in r['commands'])
    assert [a['op'] for a in r['posts']]==['launch','deliberations','projects','prepare','create','launch',
                                          'reopen','launch','launch','reopen','launch']
    assert all(v['status']==200 for v in r['posts'])
    assert r['scope']['identitiesAndFiles'] and r['scope']['remaining']==3 and r['scope']['limit']==4
    assert r['scope']['initialBatch']==0 and r['scope']['maxBatch']==1
    assert len(set(r['roleKeyDigests'].values()))==2
    assert r['checkedOut']==FIX['sourceSha256'] and r['submitted']==FIX['expectedSha256']
    assert r['authorizedMs']<=r['receiverStartedMs']<r['submitStartMs']<=r['submittedMs']<=r['receivedMs']
    assert r['receiverAliveBeforeSubmit'] and r['arrivalActions']==0
    assert not [a for a in r['actions'][r['authorizedAtAction']:] if a['ms']<r['receivedMs']]
    assert r['sameFilesOnRecheck']
    assert r['receipt']['status']=='received' and r['existingReceipt']['status']=='existing'
    for k in ('trialIdSha256','goal','files','round'):
        assert r['receipt'][k]==r['existingReceipt'][k]
    assert r['receipt']['goal']==r['goal'] and r['receipt']['round']==1 and r['receipt']['files']==FIX['expectedSha256']
    assert len(r['integrity'])==5 and all(row['orders']==row['trials']==1 and row['decisions']==0 and
        row['originals']==FIX['sourceSha256'] and row['inbox']==FIX['expectedSha256'] and not row['accepted']
        for row in r['integrity'])
    assert len(r['desks'])==2 and all(item['modelCalls']==0 and item['remaining']==3 and item['goal']==r['goal']
                                     for item in r['desks'])
    assert len(r['orders'])==5 and all(x['limit']==4 and x['count']==1 and x['goal']==r['goal'] for x in r['orders'])
    assert r['orders'][0]['phase']=='issued' and '工程作者' in r['orders'][0]['stage']
    assert {x['where'] for x in r['observations']}=={
        'initial-card','initial-idea','initial-detail','cold-card','cold-idea','cold-detail'}
    visible={x["where"]:"\n".join(x["text"]) for x in r["observations"]}
    assert all(FIX["wish"] in body for body in visible.values())
    assert all((("已接件" in visible[x['where']] and "实测" in visible[x['where']])==x['explicit'])
               for x in r['observations'])
    assert r['progressSignalSeen']==any(x['reviewReceived'] for x in r['flags'])
    old=r['revision'].startswith('81fa78b6')
    if old and r['run']=='phone-1':
        assert r['status']=='observed-issue' and r['issues']==['cold-card','cold-idea']
        assert all(('已停止续办' in visible['cold-'+scope] and '已接件' not in visible['cold-'+scope])
                   for scope in ('card','idea'))
        assert all('已接件' in visible[scope] for scope in ('initial-card','initial-idea','initial-detail','cold-detail'))
        assert all('接件' in x['stage'] and '实测' in x['stage'] and '第 1 轮' in x['stage'] for x in r['orders'][1:])
        assert r['initialCardAuto'] and not r['coldCardAuto'] and r['progressSignalSeen']
        assert not any(x['reviewReceived'] and x['session']==2 for x in r["flags"])
        assert r['counts']['restart']['reloads']==1
    if r['status']=='pass':
        assert not r['issues'] and all(x['explicit'] for x in r['observations'])
        assert r['progressSignalSeen'] and any(x['reviewReceived'] for x in r['flags'])
        assert all('接件' in x['stage'] and '实测' in x['stage'] and '第 1 轮' in x['stage'] for x in r['orders'][1:])
    else:
        assert r['status']=='observed-issue' and r['issues']
    actions=r['actions']
    for phase,counts in r['counts'].items():
        found=Counter(a['kind'] for a in actions if a['phase']==phase)
        assert counts==dict(buttons=found['button']+found['grant'],grants=found['grant'],fields=found['field'],
                            choices=found['choice'],reloads=found['reload'])
    assert [a['label'] for a in actions if a['phase']=='dispatch' and a['kind'] in ('button','grant')]==[
            '交给受托工程','新建工程','核对授权范围','新建、交办并接收回件']
    assert r['counts']['dispatch']==dict(buttons=4,grants=1,fields=2,choices=3,reloads=0)
    assert r['counts']['save']==dict(buttons=2,grants=0,fields=1,choices=0,reloads=0)
    assert r['buttonsFromHome']==6 and r['buttonsFromSavedIdea']==4
    summary.update(goal=r['goal'],browser=r['browser'],homeButtons=6,savedButtons=4,grant=1,
        actionsUntilReceipt=r['arrivalActions'],initialCardAuto=r['initialCardAuto'],coldCardAuto=r['coldCardAuto'],
        observedReloads=sum(1 for x in actions if x['kind']=='reload'),
        submitReturnToReceiverMs=r['receivedMs']-r['submittedMs'],
        receiverStartToReturnMs=r['receivedMs']-r['receiverStartedMs'],sameTrialAfterRestart=True,
        sameFilesOnRecheck=r['sameFilesOnRecheck'],remaining=3,commands=dict(ops),states=r['orders'],
        displays={x['where']:x['explicit'] for x in r['observations']})
    return summary


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--index',action='store_true')
    cfg=parser.parse_args()
    assert file_hashes(FIX['files'])==FIX['sourceSha256']
    assert file_hashes(FIX['expected'])==FIX['expectedSha256']
    assert FIX['files']['README.md']==FIX['expected']['README.md']
    assert FIX['files']['src/title.ts'].replace('月报','周报')==FIX['expected']['src/title.ts']
    entries=[audit(p) for p in sorted((ROOT/'runs').glob('*/result.json'))]
    cancellations=[]
    for p in sorted((ROOT/'runs').glob('*/notice.json')):
        item=json.loads(p.read_bytes())
        assert p.parent.name==item['run'] and not (p.parent/'result.json').exists()
        assert item['status']=='cancelled-before-app' and item['ordersIssued']==item['applicationSessions']==0
        assert len(list(p.parent.glob("*.png")))==item['screenshots']==0 and item['temporaryDirectoryGone']
        assert sha('scripts/run-'+item['scriptSha256'][:14]+'.py')==item['scriptSha256']
        candidate=json.loads((ROOT/'candidates'/(item['revision'][:8]+'.json')).read_bytes())
        assert item['revision']==candidate['revision'] and item['archiveSha256']==candidate['archiveSha256']
        cancellations.append(dict(run=item['run'],reason=item['reason'],status=item['status'],recordSha256=digest(p.read_bytes())))
    assert {x['run'] for x in entries+cancellations}=={p.name for p in (ROOT/'runs').iterdir() if p.is_dir()}
    results=dict(cancellations=cancellations,protocol=sha('PROTOCOL.md'),fixture=sha('fixture.json'),runs=entries,
                 totalScreenshots=sum(x['images'] for x in entries),outcomes=dict(Counter(x['status'] for x in entries)))
    if cfg.index:
        (ROOT/'summary.json').write_text(json.dumps(results,ensure_ascii=False,indent=2)+'\n')
    else:
        assert json.loads((ROOT/'summary.json').read_text())==results
    allfiles=[f for f in ROOT.rglob('*') if f.is_file() and f.name!='SHA256SUMS']
    assert all(not f.is_symlink() and f.suffix in ('.md','.sh','.py','.json','.png') for f in allfiles)
    manifest=''.join(digest(f.read_bytes())+'  '+f.relative_to(ROOT).as_posix()+'\n' for f in sorted(allfiles))
    if cfg.index:
        (ROOT/'SHA256SUMS').write_text(manifest)
    else:
        assert (ROOT/'SHA256SUMS').read_text()==manifest
    print('Recorded outcomes',results['outcomes'],'screenshots',results['totalScreenshots'],'files',len(allfiles))


if __name__=='__main__':
    main()
