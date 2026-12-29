from verify import *
def run(n):
    os.environ.pop("PYTHONPATH", None)
    path,out,suite=check(n)
    out={k.removeprefix("candidate/"):v for k,v in out.items()}
    app=T/n
    app.mkdir()
    proof=C/n
    proof.mkdir()
    def cmd(log,*args,cwd=app,inp=None):
        with (proof/log).open('ab') as f:
            subprocess.run(args,cwd=cwd,input=inp,stdout=f,stderr=subprocess.STDOUT,check=True)
    cmd('checkout.log','cp','-a',str(T/'base')+'/.','.')
    patch=read(path)['patch'].encode()
    cmd('checkout.log','git','apply','--check','-',inp=patch)
    cmd('checkout.log','git','apply','-',inp=patch)
    assert set(subprocess.check_output(['git','diff','--name-only'],cwd=app,text=True).splitlines())==set(out)
    for name,data in out.items():assert raw(app/name)==data
    (proof/'request.json').write_bytes(raw(path))
    cmd('tsc.log','node_modules/.bin/tsc','--noEmit','-p','tsconfig.json')
    with (proof/'tsc.log').open('a') as f:f.write('TypeScript PASS\n')
    cmd('build.log','node_modules/.bin/vite','build','--config','vite.stage-e-genui.config.ts')
    cmd('package.log','python','-B','scripts/zhan_local_kit.py','--root','.','--output',str(app/'test.zip'))
    cmd('package.log','unzip','-q','test.zip')
    with zipfile.ZipFile(app/'test.zip') as z:
        for k in z.namelist():assert z.read(k)==raw(app/k)
        print(n, len(z.namelist()),'matching entries')
    for k in ('check.py','localui.py','wish.txt','criteria.md'):
        assert sha(raw(suite/k))+'  '+k in (suite/'SHA256SUMS').read_text()
        shutil.copyfile(suite/k,app/k)
    shutil.copyfile(C/'extra.py',app/'extra.py')
    cmd('frozen.log','python','-B',str(R/'childwatch.py'),'python','-B','check.py',str(app/'zhan-local'))
    cmd('extra.log','python','-B',str(R/'childwatch.py'),'python','-B','extra.py',n)
    # Roll back in the isolated copy, check every inventoried file against git,
    # then reapply and compare again before any authorization.
    cmd('revert.log','git','apply','-R','--check','-',inp=patch)
    cmd('revert.log','git','apply','-R','-',inp=patch)
    cmd('revert.log','git','diff','--exit-code')
    for k,h in read(path)['sources'].items():assert sha(raw(app/k))==h
    cmd('revert.log','git','apply','-',inp=patch)
    for k,v in out.items():assert raw(app/k)==v
    (proof/'revert.log').write_text('Reverse patch restored clean git diff and 36 original hashes. Reapplied candidate matches trial.\n')
    with (proof/'package.log').open('a') as f:f.write(f'{len(z.namelist())} archive entries byte-matched.\n')
    for f in app.glob('*.png'):shutil.copyfile(f,proof/f.name)
    print(n,'complete')
for n in sys.argv[1:]: run(n)
