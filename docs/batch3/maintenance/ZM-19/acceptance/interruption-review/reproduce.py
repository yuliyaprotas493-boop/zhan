"""仅验证两条文件恢复路径。无真实工程、身份、签署、模型或试件执行。"""
import json, os, subprocess, sys, tempfile
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

SHA='04843a4c984d11386742b3911455d06ef9770a88'
repo=Path(sys.argv[1]).resolve()
with tempfile.TemporaryDirectory(dir=Path(__file__).resolve().parent) as t:
    root=Path(t)
    src=subprocess.run(['git','-C',str(repo),'archive',SHA,'backend/*.py','docs/batch2/ports.json'],
                       check=True,stdout=subprocess.PIPE).stdout
    subprocess.run(['tar','-x','-C',t],input=src,check=True)
    sys.path.insert(0,str(root/'backend'))
    from verification import review_inbox as rv
    from stage_e import local_project
    raw=b'unit-only'
    ref=rv.checksum(raw)
    files={'README.md':b'Weekly report labels.\n','src/title.txt':'周报\n'.encode()}
    home,box,independent,source,private=[root/n for n in ['home','box','originals','source','private']]
    queue=private/'trial-requests'
    for p in [home,box,independent,source,private,queue]:
        p.mkdir(mode=0o700)
    for d in [independent,source]:
        for name,content in files.items():
            (d/name).parent.mkdir(mode=0o700,exist_ok=True)
            (d/name).write_bytes(content)
    (queue/(ref+'.json')).write_bytes(raw)
    target=box/ref
    trial=home/ref/'trial.json'
    check=lambda _:None
    operator=SimpleNamespace(home=home,role='reviewer',check=check)
    site=SimpleNamespace(mandate={},reviewer={},private=private,source=source,
                         sources={n:rv.checksum(c) for n,c in files.items()})
    publish=rv.publish_once
    class SimulatedStop(Exception): pass
    def stop(path,data):
        if path==trial: raise SimulatedStop()
        publish(path,data)
    def deliver():
        rv._check_inbox(operator,box)
        with rv._locked_inbox(box):
            try: rv._deliver(site,operator,independent,box,1,ref)
            except SimulatedStop: return
            raise AssertionError()
    with patch.object(rv,'_test_copy',return_value=(raw,files,{})),patch.object(rv,'_open',return_value=True),patch.object(rv,'publish_once',stop):
        deliver()
        first=target.stat().st_ino
        assert not trial.exists()
        deliver()
        intact=first==target.stat().st_ino
        old=root/'moved'
        target.rename(old)
        deliver()
        duplicate=(old.stat().st_ino!=target.stat().st_ino and rv.materials(old)==rv.materials(target)==files)
    result=dict(intact_reused=intact,moved_duplicate=duplicate,trial_stored=trial.exists(),signed=False)
    # 在备用具名临时文件落盘后、单文件改名前退出，仅写本脚本自己的临时目录。
    for mode in ['normal','fallback']:
        folder=root/mode
        folder.mkdir(mode=0o700)
        dest=folder/ref
        def cut():
            if mode=='fallback': os.O_TMPFILE=0
            rename=local_project._rename_new
            def intercept(a,b):
                if (mode=='normal' and b==dest) or (mode=='fallback' and b.name=='README.md'):
                    os._exit(71)
                rename(a,b)
            local_project._rename_new=intercept
            rv.write_copy(dest,files,before_publish=lambda:None)
            os._exit(72)
        pid=os.fork()
        if not pid: cut()
        assert os.waitpid(pid,0)[1]==71<<8
        row={'resumed':[]}
        for i in range(2):
            try:
                rv.write_copy(dest,files,before_publish=lambda:None)
                row['resumed'].append(rv.materials(dest)==files)
                break
            except ValueError as e:
                row['resumed'].append(False)
                row['error']=type(e).__name__
        row['extra_files']=len([p for f in folder.iterdir() for p in f.rglob('*') if p.is_file() and str(p.relative_to(f)) not in files])
        result[mode]=row
    print(json.dumps(result,indent=2,sort_keys=True,ensure_ascii=False))
