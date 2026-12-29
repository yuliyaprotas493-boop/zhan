from pathlib import Path
import hashlib, subprocess, os, shutil, sys, zipfile
D = Path(__file__).resolve().parent
S = Path('/opt/zhan-history/site-09')
T = S/'independent37'
A = D.parent/'round22-audit'
BASE = '87f44477a7b50bc913c79439b01b572b52e7801b'
CASES = dict(search37=18, top37=19, excess37=20)
def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()
def frozen():
    if not __debug__: raise SystemExit("needs assertions")
    freeze = (D.parent/'round22/frozen/field18-20-precommit.log').read_text().splitlines()
    for n in CASES.values():
        original = A/f'blind{n}'
        for item in ['wish.txt', 'SHA256SUMS']:
            assert f'{sha(original/item)}  {S}/field{n}/{item}' in freeze
        subprocess.run(['sha256sum', '-c', 'SHA256SUMS'], cwd=original, check=True)
    originals = sorted(x for x in (S/'src87').rglob('*') if x.is_file())
    assert len(originals)==36
    for x in originals:
        rel=x.relative_to(S/'src87')
        assert x.resolve()==x and x.stat().st_nlink==1
        assert x.read_bytes()==subprocess.check_output(['git','show',f'{BASE}:{rel}'],cwd=D)
    print(BASE,'all 36 authorized originals match, frozen tests intact')
if __name__=='__main__': frozen()

def controls():
    sys.path.insert(0,str(D.parent/'round23-blind'))
    import negative
    negative.T = T
    negative.package(T/'original.zip',BASE)
    for name,number in CASES.items():
        negative.negative(str(number))
        path = T/f'baseline-{number}/replay'
        log = (path/'original.log').read_bytes()
        assert log.startswith(b'FAIL')
        (D/'baseline'/(name+'.log')).write_bytes(log)
        for pic in sorted(path.glob('*.png')):
            assert sha(pic)==sha(A/f'blind{number}/evidence'/pic.name)
            shutil.copyfile(pic,D/'baseline'/(name+'-'+pic.name))
if __name__=='__main__': controls()
