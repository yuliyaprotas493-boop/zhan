"""隔离复核领件恢复。只写本目录内的临时文件，在 trial.json 落盘前停止。"""
import errno, json, os, signal, subprocess, sys, tempfile
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

sha='81fa78b6fb5dcfa46258c802775362b256819b6a'
repo=Path(sys.argv[1]).resolve()
raw=b'unit-only'
files={'README.md':b'Weekly report labels.\n','src/title.txt':'周报\n'.encode()}
class BeforePrivateTrial(Exception): pass

def scenario(mode):
    root=base/mode
    root.mkdir(mode=0o700)
    home,box,independent,source,private=[root/n for n in ['home','box','originals','source','private']]
    queue=private/'trial-requests'
    for p in [home,box,independent,source,private,queue]:
        p.mkdir(mode=0o700)
    for d in [independent,source]:
        for name,content in files.items():
            (d/name).parent.mkdir(mode=0o700,exist_ok=True)
            (d/name).write_bytes(content)
    ref=rv.checksum(raw)
    (queue/(ref+'.json')).write_bytes(raw)
    target=box/ref
    trial=home/ref/'trial.json'
    prepared=home/ref/'prepared.json'
    operator=SimpleNamespace(home=home,role='reviewer',check=lambda _:None)
    site=SimpleNamespace(mandate={},reviewer={},private=private,source=source,
                         sources={n:rv.checksum(c) for n,c in files.items()})
    publish=rv.publish_once
    def stop(path,data):
        if path==trial: raise BeforePrivateTrial()
        publish(path,data)
    def deliver():
        with patch.object(rv,'_test_copy',return_value=(raw,files,{})),patch.object(rv,'_open',return_value=True),patch.object(rv,'publish_once',stop):
            rv._check_inbox(operator,box)
            with rv._locked_inbox(box):
                try: rv._deliver(site,operator,independent,box,1,ref)
                except BeforePrivateTrial:
                    assert rv.materials(target)==files
                    return 'complete_copy'
                except ValueError as e: return type(e).__name__
                raise AssertionError()
    def cut():
        if mode in ('partial','wrong_prefix'):
            os.O_TMPFILE=0
            real_write=os.write
            def write(fd,buf):
                path=Path(os.readlink('/proc/self/fd/'+str(fd)))
                if path.is_relative_to(box) and path.name=='README.md':
                    real_write(fd,buf[:5])
                    os.fsync(fd)
                    os._exit(71)
                return real_write(fd,buf)
            os.write=write
        rename=local_project._rename_new
        def intercept(a,b):
            if b==target:
                if mode in ('hard_exit','truncate_stage','stage_moved'): os._exit(71)
                if mode=='ctrl_c': os.kill(os.getpid(),signal.SIGINT)
                if mode=='io_error': raise OSError(errno.EIO,'synthetic')
            rename(a,b)
            if b==target: os._exit(71)
        local_project._rename_new=intercept
        try: deliver()
        except KeyboardInterrupt: os._exit(72)
        except OSError as exc:
            if exc.errno==errno.EIO: os._exit(73)
            raise
        os._exit(74)
    pid=os.fork()
    if not pid: cut()
    rc=os.waitstatus_to_exitcode(os.waitpid(pid,0)[1])
    assert rc=={'ctrl_c':72,'io_error':73}.get(mode,71)
    originals=list(box.iterdir())
    row=dict(before_reopen=dict(prepared=prepared.exists(),directories=len(originals),published=target.exists()))
    if originals:
        first=originals[0]
        inode=first.stat().st_ino
    if mode in ('partial','wrong_prefix'):
        path=first/'README.md'
        assert path.read_bytes()==files['README.md'][:5]
        if mode=='wrong_prefix': path.write_bytes(b'WRONG')
    if mode in ('truncate_stage','truncate_published'):
        assert prepared.exists() and first.is_dir()
        assert target.exists()==(mode=='truncate_published')
        p=first/'README.md'
        content=p.read_bytes()
        p.write_bytes(content[:4])
        row.update(truncated_attempts=[deliver(),deliver()],untouched=p.read_bytes()==content[:4])
        assert row['truncated_attempts']==['Mismatch']*2 and row['untouched']
        assert target.exists()==(mode=='truncate_published')
        p.write_bytes(content)
    if mode=='stage_moved':
        assert prepared.exists() and first!=target
        moved=root/'stored'
        first.rename(moved)
        row.update(while_moved=deliver(),recreated=bool(list(box.iterdir())))
        assert row['while_moved']=='Mismatch' and not row['recreated']
        moved.rename(first)
    if mode in ('moved','replaced'):
        old=root/'stored'
        target.rename(old)
        if mode=='replaced':
            import shutil
            shutil.copytree(old,target)
        row.update(while_moved=deliver(),recreated=mode=='moved' and target.exists())
        if mode=='replaced': target.rename(root/'rejected')
        old.rename(target)
    row.update(reopen=[deliver(),deliver()],final_directories=len(list(box.iterdir())))
    if originals: row.update(same_inode=target.is_dir() and target.stat().st_ino==inode)
    if mode=='wrong_prefix': row.update(prefix_preserved=path.read_bytes()==b'WRONG')
    if mode in ('moved','replaced'):
        assert row['while_moved']=='Mismatch' and not row['recreated']
    if mode=='wrong_prefix':
        assert row['prefix_preserved'] and row['reopen']==['Mismatch']*2 and not target.exists()
    else:
        assert row['same_inode'] and row['reopen']==['complete_copy']*2
        assert prepared.read_bytes()==rv.transfer_id(target)
    assert row['final_directories']==1
    assert not trial.exists() and not list(queue.glob('*.received'))
    return row

with tempfile.TemporaryDirectory(dir=Path(__file__).resolve().parent) as t:
    base=Path(t)
    archive=subprocess.run(['git','-C',str(repo),'archive',sha,'backend/*.py','docs/batch2/ports.json'],
                           check=True,stdout=subprocess.PIPE).stdout
    subprocess.run(['tar','-x','-C',t],input=archive,check=True)
    sys.path.insert(0,str(base/'backend'))
    from verification import review_inbox as rv
    from stage_e import local_project
    modes=('moved','replaced','partial','wrong_prefix','hard_exit','ctrl_c','io_error','stage_moved','truncate_stage','truncate_published')
    print(json.dumps(dict(commit=sha,checks={mode:scenario(mode) for mode in modes}),indent=2,sort_keys=True))
