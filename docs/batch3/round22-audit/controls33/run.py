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
    (proof/'tsc.log').write_text('TypeScript PASS\n')
    cmd('build.log','node_modules/.bin/vite','build','--config','vite.stage-e-genui.config.ts')
    cmd('package.log','python','-B','scripts/zhan_local_kit.py','--root','.','--output',str(app/'test.zip'))
    cmd('package.log','unzip','-q','test.zip')
    with zipfile.ZipFile(app/'test.zip') as z:
        for k in z.namelist():assert z.read(k)==raw(app/k)
        print(n, len(z.namelist()),'matching entries')
    for k in ('check.py','localui.py','wish.txt','criteria.md'):
        assert sha(raw(suite/k))+'  '+k in (suite/'SHA256SUMS').read_text()
        shutil.copyfile(suite/k,app/k)
    cmd('frozen.log','python','-B','check.py',str(app/'zhan-local'))
    for f in app.glob('*.png'):shutil.copyfile(f,proof/f.name)
    print(n,'complete')
for n in sys.argv[1:]: run(n)
