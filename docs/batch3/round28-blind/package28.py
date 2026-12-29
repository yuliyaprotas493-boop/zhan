"""Check the frozen kit and the exact 36-file authorization baseline."""
from pathlib import Path
import subprocess, sys, json
D = Path(__file__).resolve().parent
S = Path('/opt/zhan-history/site-09')
K = S/'zhan-v9-55ed067'
REV = '55ed0670d89d79e217a052e70d0c3f4dc22379f0'
SHA = '24e885b7ac7a2b3ea2979f9bee0fc7a121adefeb86a922e020df7e98a387ebc7'
sys.path.append(str(D.parent/'round25-blind'))
from negative import package, BASE, sha

def verify():
    if not __debug__:
        raise RuntimeError('assertions required')
    bundle = K/(K.name+'.zip')
    assert sha(bundle)==SHA
    package(bundle, REV)
    kit = K/'zhan-local'
    items = json.loads((kit/'manifest.json').read_bytes())['sha256']
    code = [name for name in items if name.endswith(('.py','.cjs','.mjs')) and name.startswith(('scripts/','backend/'))]
    for name in code:
        assert subprocess.check_output(['git','show',REV+':'+name],cwd=D) == (kit/name).read_bytes()
    print(len(code),'service source files match commit')
    files = subprocess.check_output(['git','ls-tree','--name-only','-r','--full-tree',BASE,'src/stage-e-genui/v9'],cwd=D,text=True).splitlines()
    src = S/'src87'
    assert len(files)==36 and files==sorted(str(p.relative_to(src)) for p in src.rglob('*') if p.is_file())
    for name in files:
        p = src/name
        assert p.resolve()==p and p.stat().st_nlink==1
        assert subprocess.check_output(['git','show',BASE+':'+name],cwd=D)==p.read_bytes()
    print(BASE,'36 authorized originals match commit')

if __name__=='__main__':
    verify()
