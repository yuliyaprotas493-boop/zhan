"""Owner-operated local Git stations. Only a verified signed copy supplies bytes."""
import os
from subprocess import SubprocessError

from batch2_protocol import Refusal, digest
from verification.review_sources import HEX, directory, require
from . import project_git, project_versions, text_programs
from .project_shelf import _INVALID


def _operate(current, operation, body):
    write = operation != "list"
    require(operation in ("list", "create", "archive", "restore", "recover"))
    project_versions.validate_ref(current, body, extra=("expected", "station") if write else ())
    if write:
        require(type(body["station"]) is int and 1 <= body["station"] <= 8
                and type(body["expected"]) is str and HEX.fullmatch(body["expected"]))
    with project_versions.verified_version(current, body, write=write) as src:
        root = src.shelf.root.with_name("zhan-git-" + digest([str(src.shelf.profile), src.owner]))
        binding = digest(["zhan-private-worktrees/v1", src.owner, src.origin, src.receipt])

        def view(status):
            return dict(version=1, goal=body["goal"], trial=body["trial"],
                        capsuleSha256=body["capsuleSha256"],
                        stamp=digest([current.session, binding, status]), **status)

        if os.path.lexists(root):
            status = project_git.operate(root, binding, src.copies, "list", 0, src.verify)
        else:
            status = dict(available=project_git.available(), base=None, stations=[])
        result = view(status)
        if write:
            require(status["available"] and result["stamp"] == body["expected"])
            text_programs._seal(current.host.workbench.trial)
            src.verify()
            if not os.path.lexists(root):
                require(operation == "create")
                directory(root.parent)
                root.mkdir(mode=0o700)
            result = view(project_git.operate(root, binding, src.copies,
                                               operation, body["station"], src.verify, expected=status))
        src.verify()
        return result


def handle(current, operation, body):
    try:
        return _operate(current, operation, body)
    except Refusal:
        raise
    except (*_INVALID, SubprocessError):
        raise ValueError("请刷新工位并核对授权、签收版本和本机文件。") from None
