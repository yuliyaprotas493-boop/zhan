"""Apply only to disposable copies of the 36 original files."""
import tempfile
from verify import *
for n in sys.argv[1:] or ['grow39']:
    for width in (390,1366):
        root=R/n/f'export{width}'
        trial=read(C/n/'request.json')
        with tempfile.TemporaryDirectory(dir=T) as tmp:
            directory=Path(tmp)
            for path,h in trial['sources'].items():
                source=raw(T/'base'/path)
                assert sha(source)==h
                (directory/path).parent.mkdir(exist_ok=True,parents=True)
                (directory/path).write_bytes(source)
            with zipfile.ZipFile(root/'changes.zip') as z:
                for label in ('forward','reverse'):
                    patch=raw(root/(label+'.patch'))
                    if label=='forward':assert patch==trial['patch'].encode()
                    for flags in (['--check'],[]):
                        applied=subprocess.run(['git','apply',*flags,'-'],input=patch,cwd=directory,check=True,stderr=subprocess.PIPE)
                        if applied.stderr:print(n,label,flags,repr(applied.stderr))
                    assert {str(f.relative_to(directory)) for f in directory.rglob('*') if f.is_file()}==set(trial['sources'])
                    for path,h in trial['sources'].items():
                        data=raw(directory/path)
                        key='candidate/'+path
                        if key in trial['outputs']:
                            assert data==z.read(('修改后/' if label=='forward' else '修改前/')+path)
                            if label=='forward':
                                h=trial['outputs'][key]
                                assert data==raw(T/n/path)
                        assert sha(data)==h
                    print(n,width,label,sha(patch),'36 files matched')
