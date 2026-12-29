"""Verify each offline package from original trial, decision, evidence, checks, and ZIP."""
from verify import *
verify_package()
for n in goals:
    folder=R/n
    trial,=(folder/'work/private/trial-requests').glob('*.json')
    check,=(folder/'work/private/review-requests').glob('*.json')
    evidence=trial.with_suffix('.evidence')
    assert raw(evidence)==raw(C/('trial-'+trial.stem[:12]+'.json'))
    changes=folder/'export390/changes.zip'
    cli=['python','-IB',str(K/'scripts/zhan_change_proof.py'),'--trusted',str(C/('reviewer-'+n+'.json'))]
    import tempfile
    with tempfile.TemporaryDirectory(dir=T) as tmp:
        bundle=Path(tmp)/'proof.zip'
        result=subprocess.check_output(cli+['pack','--trial',str(trial),'--checks',str(check),'--evidence',str(evidence),'--changes',str(changes),'--output',str(bundle)])
        verified=subprocess.check_output(cli+['verify',str(bundle)])
        assert verified==result and sha(raw(evidence)).encode() in result and sha(raw(changes)).encode() in result
        print(n,'pack and verify agree. Offline bundle SHA256',sha(raw(bundle)))
        print(verified.decode().rstrip())
