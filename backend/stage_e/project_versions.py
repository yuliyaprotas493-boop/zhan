"""Re-open one accepted local text delivery as a new, owner-authorized project.

No source file travels from the browser back to the service. Only the normal
signed full-trial export can supply a descendant's originals. It is never a
way to change an existing project, extend its grant or copy an acceptance.
"""
from contextlib import contextmanager
from typing import NamedTuple, Callable
from io import BytesIO
from zipfile import ZipFile
import os
import re

from batch2_protocol import Refusal, digest
from verification.review_sources import HEX, checksum, parse, read, require
from . import change_download, owner_return, text_programs
from .development_learning import _accepted
from .project_shelf import ProjectExists, Shelf, _INVALID, _title
from .request_identity import command


def _source(current,goal,ref):
    host=current.host
    wb=host.workbench
    folder=wb.gdir(goal)
    require(os.path.lexists(folder/"acceptance.json"),"本版尚未签收。")
    receipt=parse(read(folder/"acceptance.json"))
    meta=wb.meta(goal)
    require(meta["goalId"]==goal and meta["capsule"]["integrity"]==ref["capsuleSha256"])
    _accepted(host,meta,receipt,False)
    owner_return.assert_not_returned(host.changes,goal)
    return digest(receipt)


def _material(archive,parent):
    # Trusted in-memory output of change_download.download. Never extract to
    # user paths. Only the exact approved catalogue can become new originals.
    names=[item["path"] for item in parent["files"]]
    with ZipFile(BytesIO(archive)) as z:
        require(sorted(z.namelist())==sorted("project/"+name for name in names))
        return {name:z.read("project/"+name) for name in names}


class SignedCopy(NamedTuple):
    shelf: Shelf
    owner: str
    parent: dict
    receipt: str
    package_digest: str
    copies: dict
    origin: dict
    verify: Callable[[],None]


def validate_ref(current,body,*,extra=()):
    require(type(body) is dict and set(body)=={"session","goal","trial","capsuleSha256",*extra}
            and body["session"]==current.session and type(body["goal"]) is str
            and re.fullmatch("g-[a-f0-9]{10}",body["goal"])
            and all(type(body[k]) is str and HEX.fullmatch(body[k])
                    for k in ("trial","capsuleSha256")))


@contextmanager
def verified_version(current,body,*,write):
    """Hold the original goal and personal shelf for this authorized use only."""
    require(not current.personal and current.info.get("versioning") is True)
    host=current.host
    intake=host.workbench.personal_intake
    profile=current.desktop.profile
    package=host.workbench.trial
    text_programs._seal(package)
    slot=current.continuations.booked
    goal=body["goal"]
    ref=dict(trial=body["trial"],capsuleSha256=body["capsuleSha256"])

    def authorized():
        return (current.authorize() and intake.book.authorize() is True
                and host.changes.check() is True and host.changes.local_text
                and host.rehearsal is False and not current.retiring)

    if not authorized():
        raise Refusal("SOURCE_ACCESS_REQUIRED")
    shelf=Shelf(profile,current.session,authorized)
    require(intake.data==shelf.root/slot/"project" and intake.data/"samples"==host.project)
    parent=shelf.inspect(slot)
    require(parent["title"]==current.info["title"])
    receipt=_source(current,goal,ref)
    archive=change_download.download(host,goal,ref,trial_copy=True)
    copies=_material(archive,parent)
    origin=dict(id=slot,title=parent["title"],goal=goal,trialArchiveSha256=checksum(archive),**ref)
    people=text_programs.binding(profile,current.desktop.owner,parent)
    # No nested command lock or shelf lock. The verification that creates
    # the export has finished. Hold the original order against changes during
    # the final authorization check and atomic publication.
    with command(host.workbench,goal,wait=15), shelf._access(write=write) as owner:
        def check_parent():
            require(authorized() and shelf._inspect(owner,slot)==parent)
            require(_source(current,goal,ref)==receipt)
            require(text_programs.binding(profile,current.desktop.owner,parent)==people)

        check_parent()
        shelf.programs=people
        yield SignedCopy(shelf,owner,parent,receipt,package.digest,copies,origin,check_parent)


def _prepare(current,body,commit):
    validate_ref(current,body,extra=("title","preview") if commit else ("title",))
    if commit:
        require(type(body["preview"]) is str and HEX.fullmatch(body["preview"]))
    title=body["title"]
    _title(title)
    with verified_version(current,body,write=commit) as source:
        shelf,owner,parent,receipt,seal,copies,origin,check_parent=source
        files=[dict(path=path,size=len(raw),sha256=checksum(raw)) for path,raw in copies.items()]
        form=dict(title=title,orders=1,files=files,**shelf.programs)
        view=shelf._new(owner,form,origin=origin)
        token=digest(["accepted-version/v1",view["preview"],parent["preview"],receipt,seal])
        offer=dict(view,preview=token)
        if not commit:
            return offer
        require(body["preview"]==token,"签收版本或工程授权已变化。")
        target=shelf._save(owner,view,copies,before_publish=check_parent)
        return target,offer


def prepare(current,body,*,commit=False):
    try:
        return _prepare(current,body,commit)
    except (ProjectExists,Refusal):
        raise
    except _INVALID:
        raise ValueError("请重新核对原工程、已签收版本和续修范围。") from None
