"""Trial artifacts shared by independent review and operator-side accounting."""
from contextlib import suppress
import os

from stage_e import work_order
from stage_e.local_project import _new_file
from stage_e.work_site import apart, materials
from .review_sources import checksum, directory, encode, read, require


def publish_once(path,data):
    """The same signed record can be republished after a crash, never changed."""
    directory(path.parent,private=True)
    with suppress(FileExistsError):
        _new_file(path,data)
    require(read(path,len(data))==data,"已存在不同的签署记录，停止操作。")
    fd=os.open(path.parent,os.O_DIRECTORY|os.O_NOFOLLOW)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def _out(operator,ref):
    require(operator.role=="reviewer")
    folder=operator.home/ref
    folder.mkdir(mode=0o700,exist_ok=True)
    return directory(folder,private=True)


def _tested(site,operator,ref,tested,*,all_files=False):
    require(operator.role=="reviewer")
    apart(tested,site.data)
    apart(tested,operator.home)
    trial,raw=site.trial(site.latest())
    require(checksum(raw)==ref,"提交版本已经改变，请重新查看待审原件。")
    folder=_out(operator,ref)
    require(read(folder/"trial.json",work_order.LIMIT)==raw,"没有这份版本的独立试用记录。")
    expected=trial["sources"].copy()
    changed={p.removeprefix("candidate/"):v for p,v in trial["outputs"].items()}
    expected.update(changed)
    files=materials(tested,expected)
    # Verify unchanged originals as well as files referenced by modified jobs.
    materials(site.source,trial["sources"],sealed=True)
    operator.check(site)
    return folder,raw,files if all_files else {k:files[k] for k in changed}


def _observations(data,operator,tested,logs):
    require(1<=len(logs)<=24)
    log_data={}
    for log in logs:
        name=log.name
        apart(operator.home,log)
        apart(data,log)
        apart(tested,log)
        require(name not in log_data and not name.startswith("."),"日志名称重复或不可见。")
        value=read(log,512*1024).decode()
        require(value.strip() and "\x00" not in value,"需要非空的纯文字记录。")
        log_data[name]=value
    return log_data


def observations(data,operator,ref,tested,methods,logs,checks_file):
    """Pin the same checks, method order, log filenames and bytes across commands."""
    require(1<=len(methods)<=24 and all(type(m) is str and 0<len(m.strip())<=640 for m in methods))
    for other in (operator.home,data,tested):
        apart(checks_file,other)
    checks=read(checks_file,16384).decode()
    observed=_observations(data,operator,tested,logs)
    stamp={k:checksum(v.encode()) for k,v in observed.items()}
    inputs=encode(dict(checks=checks,logs=stamp,methods=methods,trial=ref))
    return checks,observed,stamp,inputs
