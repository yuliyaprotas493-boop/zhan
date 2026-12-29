"""Rebuild a trial from the exact, independently replayed patch. Never sign."""
from verify import *
from contextlib import redirect_stdout


def run(n):
    os.environ.pop('PYTHONPATH',None)
    app=T/n
    case=C/n
    app.mkdir()
    case.mkdir()
    with (case/'replay.log').open('x') as f, redirect_stdout(f):
        path,outputs,suite=check(n)
    out={k.removeprefix('candidate/'):v for k,v in outputs.items()}
    data=raw(path)
    (case/'request.json').write_bytes(data)
    patch=read(path)['patch'].encode()
    def cmd(log,*args,inp=None,strict=True):
        with (case/log).open('ab') as f:
            res=subprocess.run(args,cwd=app,input=inp,stdout=f,stderr=subprocess.STDOUT,check=strict)
        return res.returncode
    cmd('checkout.log','cp','-a',str(T/'base')+'/.','.')
    cmd('checkout.log','git','apply','--check','-',inp=patch)
    cmd('checkout.log','git','apply','-',inp=patch)
    assert set(subprocess.check_output(['git','diff','--name-only'],cwd=app,text=True).splitlines())==set(out)
    for name,body in out.items(): assert raw(app/name)==body
    (case/'checkout.log').write_text('Applied the original trial patch. Exactly matched '+str(len(out))+' replayed outputs.\n')
    try:
        cmd('tsc.log','node_modules/.bin/tsc','--noEmit','-p','tsconfig.json')
        (case/'tsc.log').write_text('TypeScript PASS\n')
        cmd('build.log','node_modules/.bin/vite','build','--config','vite.stage-e-genui.config.ts')
        cmd('package.log','bash',str(C/'pack.sh'),str(app/'test.zip'),str(K))
        cmd('package.log','unzip','-q','test.zip')
        with (case/'package.log').open('a') as f, redirect_stdout(f):
            package(app/'test.zip',p.BLIND8_BASE)
        for k in ('check.py','localui.py','wish.txt','criteria.md'):
            shutil.copyfile(suite/k,app/k)
            assert raw(suite/k)==raw(app/k)
        shutil.copyfile(C/'extra.py',app/'extra.py')
        script='blank.py' if n=='blank40' else 'extra.py'
        if n=='blank40':shutil.copyfile(C/script,app/script)
        frozen=cmd('frozen.log','python','-B',str(R/'childwatch.py'),'python','-Bu','check.py',str(app/'zhan-local'),str(app/'frozen'),strict=False)
        extra=cmd('extra.log','python','-B',str(R/'childwatch.py'),'python','-Bu',script,n,strict=False)
        print(n,'frozen',frozen,'extra',extra,flush=True)
    finally:
        cmd('revert.log','git','apply','-R','--check','-',inp=patch)
        cmd('revert.log','git','apply','-R','-',inp=patch)
        cmd('revert.log','git','diff','--exit-code')
        assert raw(path)==data
        for k,h in read(path)['sources'].items(): assert sha(raw(app/k))==h
        cmd('revert.log','git','apply','-',inp=patch)
        for k,v in out.items(): assert raw(app/k)==v
        (case/'revert.log').write_text('Reverse patch restored clean git diff and 36 original hashes. Reapplied candidate matches trial.\n')
        for f in list(app.glob('*.png'))+list((app/'frozen').glob('*.png')):
            assert not (case/f.name).exists()
            shutil.copyfile(f,case/f.name)
    assert not frozen and not extra


if __name__=='__main__':
    for n in sys.argv[1:]: run(n)
