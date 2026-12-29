"""Check the frozen service kit, original files, and exercised test suites."""
import json
from baseline import S,D,T,sha,sys,subprocess,frozen
sys.path.insert(0,str(D.parent/'round25-blind'))
from negative import package,sealed
case=sys.argv[1]
assert case in ("theme40","blank40")
service=json.loads((D/(case+"-service.json")).read_bytes())
folder=S/service['folder']
K=folder/'zhan-local'
def check_package():
    if not __debug__: raise SystemExit('assertions required')
    archive=folder/(folder.name+'.zip')
    assert sha(archive)==service['sha256']
    package(archive,service['revision'])
    items=json.loads((K/'manifest.json').read_bytes())['sha256']
    checked=0
    for f in items:
        if f.endswith(('.py','.mjs','.cjs')) and f.startswith(('backend/','scripts/')):
            assert (K/f).read_bytes()==subprocess.check_output(['git','show',service['revision']+':'+f],cwd=D)
            checked+=1
    print(checked,'backend/scripts source files matched commit')
    for f in ['core-rust/target/release/console-core','genkernel-rust/target/release/genkernel','runtime-rust/target/release/gen-runtime']:
        assert sha(T/'base/backend'/f)==sha(K/'backend'/f)
        print(f,sha(K/'backend'/f))
if __name__=='__main__':
    frozen()
    check_package()
