"""Verify each offline package from original trial, decision, evidence, checks, and ZIP."""
from verify import *
verify_package()
for n in sys.argv[1:] :
    folder=R/n
    trial,=(folder/'work/private/trial-requests').glob('*.json')
    requests=sorted((folder/'work/private/review-requests').glob('*.json'))
    evidence=trial.with_suffix('.evidence')
    assert raw(evidence)==raw(C/('trial-'+trial.stem[:12]+'.json'))
    changes=folder/'export390/changes.zip'
    summary=read(changes.parent/'result.json')
    assert summary['trial']==trial.stem and summary['post']==[['POST','archive',200]]
    assert summary['ownerAccepted']==False and summary['rehearsal'] and summary['outside']==0
    assert len(summary['files'])==3 and summary['originals']==36 and summary['restored']
    for name in ('forward.patch','reverse.patch','changes.zip'):
        assert sha(raw(changes.parent/name))==summary['files'][name]
    wide=folder/'export1366'
    assert summary['width']==390 and read(wide/'result.json')==dict(summary,width=1366)
    for name in summary['files']:
        assert raw(wide/name)==raw(changes.parent/name)
    print(n,'both widths and downloaded artifacts agree',summary['files'])
    cli=['python','-IB',str(K/'scripts/zhan_change_proof.py'),'--trusted',str(C/('reviewer-'+n+'.json'))]
    import tempfile
    with tempfile.TemporaryDirectory(dir=T) as tmp:
        bundle=Path(tmp)/'proof.zip'
        result=subprocess.check_output(cli+['pack','--trial',str(trial),'--checks',*map(str,requests),'--evidence',str(evidence),'--changes',str(changes),'--output',str(bundle)])
        verified=subprocess.check_output(cli+['verify',str(bundle)])
        assert verified==result and sha(raw(evidence)).encode() in result and sha(raw(changes)).encode() in result
        copy=T/(n+'-proof.zip')
        if copy.exists(): assert raw(copy)==raw(bundle)
        else: copy.write_bytes(raw(bundle))
        assert raw(folder/"proof.zip")==raw(bundle)
        print(n,'pack and verify agree. Offline bundle SHA256',sha(raw(bundle)))
        print(verified.decode().rstrip())
