"""Unchanged 87f4447, independently built: check the known negative controls."""
from verify import *
verify_package()
base=T/'base'
proof=C/'baseline'
proof.mkdir()
def run(log,*args,cwd=base,expected=0):
    with (proof/log).open('ab') as stream:
        rc=subprocess.run(args,cwd=cwd,stdout=stream,stderr=subprocess.STDOUT).returncode
    assert rc==expected,(log,rc)
run('baseline.log','git','diff','--exit-code')
run('baseline.log','node_modules/.bin/tsc','--noEmit','-p','tsconfig.json')
run('baseline.log','node_modules/.bin/vite','build','--config','vite.stage-e-genui.config.ts')
run('baseline.log','python','-B','scripts/zhan_local_kit.py','--root','.','--output',str(T/'original.zip'))
run('baseline.log','unzip','-q','original.zip',cwd=T)
with zipfile.ZipFile(T/'original.zip') as z:
    for k in z.namelist(): assert raw(T/k)==z.read(k)
for key,marker in [('fold','名单未收起'),('show','列表没有直接显示已选做法'),('ctrl','需要额外鼠标点击才能进入仅讨论')]:
    suite=D/f'blind{cases[key]}'
    here=T/('baseline-'+key)
    here.mkdir()
    for name in ['check.py','localui.py']:
        assert sha(raw(suite/name))+'  '+name in (suite/'SHA256SUMS').read_text()
        shutil.copyfile(suite/name,here/name)
    log=key+'.log'
    run(log,'python','-B','check.py',str(T/'zhan-local'),cwd=here,expected=1)
    assert 'AssertionError: '+marker in (proof/log).read_text()
    for image in here.glob('*.png'):shutil.copyfile(image,proof/(key+'-'+image.name))
    print(key,marker)
