"""Local Git worktrees of one already-authorized, accepted delivery.

Only the caller supplies material and authority. No remote, source repository,
worker, or cleanup operation. Each station's persistent marker is published
last, so interruption cannot turn an existing directory into an editable target.
"""
import fcntl
import os
from pathlib import Path
import re
import stat
import subprocess

from verification.review_sources import HEX, directory, read, require
from .change_archive import _path
from .local_project import _new_file, _rename_new


_GIT = "/usr/bin/git"
_ENV = dict(PATH="/usr/bin:/bin", LC_ALL="C", HOME="/dev/null", GIT_CONFIG_NOSYSTEM="1",
            GIT_CONFIG_GLOBAL="/dev/null", GIT_TERMINAL_PROMPT="0", GIT_ATTR_NOSYSTEM="1",
            GIT_NO_LAZY_FETCH="1", GIT_ALLOW_PROTOCOL="", GIT_OPTIONAL_LOCKS="0")
_CONFIG = b"[core]\n\trepositoryformatversion = 0\n\tfilemode = true\n\tbare = true\n"
_BROKEN = (OSError, ValueError, subprocess.SubprocessError, RuntimeError)
_PHASES = ("incomplete", "ready", "archived")
_OID = re.compile(b"[0-9a-f]{40}")
_PERSON = b"Zhan <local@zhan.invalid> 1000000000 +0000"


def available():
    return os.path.isfile(_GIT) and os.access(_GIT, os.X_OK)


def _git(repo, *args, data=b"", tree=None):
    # Never run Git in a user's checkout or follow a checkout's .git pointer.
    if args[0] != "init":
        require(read(repo/"config", 256) == _CONFIG)
    git_dir = repo if tree is None else repo/"worktrees"/tree.name
    options = [] if tree is None else ["--work-tree="+str(tree)]
    return subprocess.run([_GIT, "--literal-pathspecs", "--no-replace-objects",
                           "-c", "core.hooksPath=/dev/null", "-c", "core.fsmonitor=false",
                           "-c", "gc.auto=0", "-c", "maintenance.auto=false",
                           "--git-dir="+str(git_dir), *options, *args],
                          cwd=repo.parent, env=_ENV, input=data, capture_output=True,
                          timeout=20, check=True).stdout


def _ordinary(folder, checkout=None):
    """Neither Git administration nor working copies may be indirect."""
    for item in directory(folder).iterdir():
        info = item.lstat()
        require(info.st_uid == os.getuid())
        if checkout is not None and item.name in (".git", ".gitmodules", ".gitattributes"):
            require(item == checkout/".git" and stat.S_ISREG(info.st_mode))
        if stat.S_ISDIR(info.st_mode):
            _ordinary(item, checkout)
        else:
            require(stat.S_ISREG(info.st_mode) and info.st_nlink == 1)


def _admin(repo):
    _ordinary(repo)
    require({p.name for p in repo.iterdir()} <= {
        "HEAD", "config", "objects", "refs", "worktrees", "packed-refs", "logs"})
    require(read(repo/"HEAD", 128) == b"ref: refs/heads/zhan/base\n")
    require(not any(os.path.lexists(repo/path) for path in
                    ("objects/info/alternates", "objects/info/http-alternates", "refs/replace")))
    if (repo/"worktrees").exists():
        for admin in (repo/"worktrees").iterdir():
            require(re.fullmatch("w-[1-8]", admin.name))
            require(read(admin/"commondir", 32) == b"../..\n" and
                    read(admin/"gitdir", 8192) == os.fsencode(repo.parent/admin.name/".git")+b"\n")
            require(not (admin/"config.worktree").exists() and not (admin/"config").exists())


def _message(repo):
    return b"Accepted "+repo.parent.name.encode()+b"\n"


def _init(repo, files, verify, name):
    verify()
    home = directory(repo.parent, private=True)
    marker = home/(name+".incomplete")
    require(list(home.iterdir()) == [marker] and read(marker, 128) == (home.name+"/"+name).encode())
    _git(repo, "init", "--bare", "--template=", "--object-format=sha1", "--initial-branch=zhan/base")
    # Length-delimited blobs are data, never instructions or checkout filters.
    def block(raw):
        return b"data %d\n" % len(raw) + raw + b"\n"
    stream = [b"commit refs/heads/zhan/base\ncommitter "+_PERSON+b"\n", block(_message(repo))]
    for name, raw in files.items():
        stream.extend([b"M 100644 inline "+name.encode()+b"\n", block(raw)])
    verify()
    _admin(repo)
    _git(repo, "fast-import", "--quiet", "--done", data=b"".join(stream)+b"\ndone\n")


def _commit(repo, branch):
    oid = _git(repo, "rev-parse", "--verify", "refs/heads/zhan/"+branch).strip()
    require(_OID.fullmatch(oid))
    ref = repo/"refs/heads/zhan"/branch
    if ref.exists():
        require(read(ref, 128) == oid+b"\n")  # No symbolic aliases to a sibling's branch.
    return oid.decode()


def _baseline(repo, files):
    _admin(repo)
    base = _commit(repo, "base")
    _git(repo, "fsck", "--no-reflogs", "--no-dangling", base)
    commit = _git(repo, "cat-file", "commit", base)
    require(re.fullmatch(b"tree [0-9a-f]{40}", commit[:45]) and commit[45:] == (
        b"\nauthor "+_PERSON+b"\ncommitter "+_PERSON+b"\n\n"+_message(repo)))
    # Compare every path, mode and original byte, independent of all worktrees.
    inventory = {}
    for line in _git(repo, "ls-tree", "-rz", base).split(b"\0")[:-1]:
        entry, _, path = line.partition(b"\t")
        require(entry.startswith(b"100644 blob ") and _OID.fullmatch(entry[12:]))
        require(path not in inventory)
        inventory[path] = entry[12:]
    require(inventory.keys() == {p.encode() for p in files})
    expected = [oid+b" blob %d\n" % len(files[p.decode()])+files[p.decode()]+b"\n"
                for p, oid in inventory.items()]
    require(_git(repo, "cat-file", "--batch", data=b"\n".join(inventory.values())+b"\n")
            == b"".join(expected))
    return base


def _row(repo, number, base, *, publishing=False):
    home = repo.parent
    name = "w-"+str(number)
    tree = home/name
    admin = repo/"worktrees"/name
    ref = repo/"refs/heads/zhan"/name
    markers = [s for s in _PHASES if os.path.lexists(home/(name+"."+s))]
    if not markers and not os.path.lexists(tree) and (
            base is None or not os.path.lexists(admin) and not os.path.lexists(ref)):
        return None
    row = dict(number=number, state="changed", branch="zhan/"+name,
               head=None, ahead=None, dirty=None, path=None)
    try:
        require(len(markers) == 1)
        state = markers[0]
        require(read(home/(name+"."+state), 128) == (home.name+"/"+name).encode())
        if state == "incomplete" and not publishing:
            return dict(row, state=state)
        require(base is not None)
        _ordinary(tree, tree)
        require(read(tree/".git", 8192) == b"gitdir: "+os.fsencode(admin)+b"\n")
        require(read(admin/"HEAD", 128) == b"ref: refs/heads/zhan/"+name.encode()+b"\n")
        require((admin/"index").is_file())
        head = _commit(repo, name)
        behind, ahead = map(int, _git(repo, "rev-list", "--left-right", "--count", base+"..."+head).split())
        require(behind == 0)
        entries = _git(repo, "ls-files", "-v", "--stage", "-z", tree=tree).split(b"\0")[:-1]
        require(all(item.startswith((b"H 100644 ", b"H 100755 ")) for item in entries))
        dirty = bool(_git(repo, "status", "--porcelain=v1", "-z", "--ignored=matching",
                          "--untracked-files=all", "--ignore-submodules=all", tree=tree))
        require(_commit(repo, name) == head)
        return dict(row, state=state, head=head, ahead=ahead, dirty=dirty, path=str(tree))
    except _BROKEN:
        return row


def _unused(repo, name):
    # Never reuse even an empty directory, a stale registration, or a packed branch.
    ref = "refs/heads/zhan/"+name
    return (not any(os.path.lexists(path) for path in
                    (repo.parent/name, repo/"worktrees"/name, repo/ref, repo/"logs"/ref))
            and not _git(repo, "for-each-ref", "--format=%(refname)", ref))


def _siblings(repo, rows, base):
    for row in rows:
        if row["state"] == "incomplete":
            # A draft in a valid, unpublished checkout belongs to that station.
            n = row["number"]
            if _unused(repo, "w-"+str(n)):
                continue
            row = _row(repo, n, base, publishing=True)
        require(row and row["state"] != "changed")


def _run(home, files, operation, station, verify, expected=None):
    repo = home/"repo.git"
    result = dict(available=available(), base=None, stations=[])
    new = not os.path.lexists(home)
    if not new:
        directory(home, private=True)
    base = None
    if not new and result["available"]:
        try:
            base = _baseline(repo, files)
        except _BROKEN:
            require(operation == "list" or (operation == "recover" and not os.path.lexists(repo)))
    rows = [] if new else [row for i in range(1, 9) if (row := _row(repo, i, base))]
    current = dict(result, base=base, stations=rows)
    # External commits can advance a clean branch between preview and lock.
    require(expected is None or expected == current, "工位状态已变化，请重新核对。")
    if operation == "list":
        return current
    require(result["available"])
    item = next((r for r in rows if r["number"] == station), None)
    name = "w-"+str(station)
    if item is None or operation == "recover":
        before, after = "incomplete", "ready"
        if operation == "recover":
            require(item and item["state"] == before)
        else:
            require(operation == "create" and (new or base is not None))
            _siblings(repo, rows, base)
            if new:
                verify()
                home.mkdir(mode=0o700)
            else:
                require(_unused(repo, name))
            verify()
            directory(home, private=True)
            _new_file(home/(name+"."+before), (home.name+"/"+name).encode())
        if base is None:
            _init(repo, files, verify, name)
            base = _baseline(repo, files)
        if operation == "create" or not os.path.lexists(home/name):
            verify()
            _admin(repo)
            if operation == "recover":
                _siblings(repo, rows, base)
            require(_unused(repo, name))
            pending = _row(repo, station, base)
            require(pending and pending["state"] == before)
            _git(repo, "worktree", "add", "-b", "zhan/"+name, str(home/name), base)
    else:
        before = item["state"]
        require(before in ("ready", "archived"))
        after = {"create":before, "restore":"ready", "archive":"archived"}[operation]
        if before == after:
            return current
        require(operation != "archive" or item["dirty"] is False)
    verify()
    directory(home, private=True)
    _admin(repo)
    checked = _row(repo, station, base, publishing=True)
    if before == "incomplete":
        require(checked and checked["state"] == before and checked["head"] == base and checked["dirty"] is False)
        require(all(read(home/name/p) == data for p, data in files.items()))
    else:
        require(checked == item)
    verify()
    _rename_new(home/(name+"."+before), home/(name+"."+after))
    return _run(home, files, "list", 0, verify)


def operate(root: Path, binding: str, files: dict[str, bytes], operation: str, station: int, verify, *,
            expected=None):
    require(type(binding) is str and HEX.fullmatch(binding) and callable(verify))
    require(type(station) is int and ((operation == "list" and station == 0) or
            (operation in ("create", "archive", "restore", "recover") and 1 <= station <= 8)))
    require(type(files) is dict and 1 <= len(files) <= 99)
    seen = {}
    for path, data in files.items():
        _path(path, seen)
        require(type(data) is bytes)
    require(sum(map(len,files.values())) <= 4*1024*1024)
    root = directory(root, private=True)
    fd = os.open(root, os.O_DIRECTORY | os.O_RDONLY | os.O_NOFOLLOW)
    try:
        fcntl.flock(fd, fcntl.LOCK_SH if operation == "list" else fcntl.LOCK_EX)
        verify()
        result = _run(root/binding, files, operation, station, verify, expected)
        verify()
        return result
    finally:
        os.close(fd)
