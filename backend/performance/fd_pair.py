"""Linux-only isolated two-tree writer. No shared files, no deletion of inputs."""
from contextlib import ExitStack
import os
from pathlib import Path
import shutil
import stat

from performance.workspace_pair import _stamp, _write


def _metadata(source, outputs, before):
    # Read attributes once and propagate to both newly created inodes.
    attrs = [(key, os.getxattr(source, key)) for key in os.listxattr(source)]
    for fd in outputs:
        os.utime(fd, ns=(before.st_atime_ns, before.st_mtime_ns))
        for key, value in attrs:
            os.setxattr(fd, key, value)
        os.fchmod(fd, stat.S_IMODE(before.st_mode))


def _copy(source, outputs, size, via_kernel):
    if via_kernel:
        for dest in outputs:
            pos = 0
            while pos < size:
                count = os.copy_file_range(source, dest, min(16 << 20, size-pos), pos, pos)
                if count <= 0:
                    raise OSError("short kernel copy")
                pos += count
    else:
        pos = 0
        while pos < size:
            chunk = os.read(source, min(256 << 10, size-pos))
            if not chunk:
                raise OSError("truncated input")
            for dest in outputs:
                _write(dest, chunk)
            pos += len(chunk)
    if os.pread(source, 1, size):
        raise OSError("input grew")


def _visit(label, paths, parents, ignore, counts, mode, before, workers=1):
    directory = stat.S_ISDIR(before.st_mode)
    if not (directory or stat.S_ISREG(before.st_mode)):
        raise ValueError("links and special files are unsupported")
    with ExitStack() as stack:
        def handle(index, flags):
            fd = os.open(paths[index], flags | os.O_NOFOLLOW | os.O_NONBLOCK,
                         0o600, dir_fd=parents[index])
            stack.callback(os.close, fd)
            return fd

        src = handle(0, os.O_RDONLY | (os.O_DIRECTORY if directory else 0))
        if _stamp(os.fstat(src)) != _stamp(before):
            raise RuntimeError("source replaced")
        if directory:
            if parents[0] is not None:
                for i in (1, 2):
                    os.mkdir(paths[i], mode=0o700, dir_fd=parents[i])
            outputs = [handle(i, os.O_RDONLY | os.O_DIRECTORY) for i in (1, 2)]
            with os.scandir(src) as entries:
                items = list(entries)
            skipped = ignore(label, [e.name for e in items])
            counts["directories"] += 1
            if workers == 1:
                for item in items:
                    if item.name not in skipped:
                        _visit(os.path.join(label, item.name), [item.name]*3, [src, *outputs],
                               ignore, counts, mode, item.stat(follow_symlinks=False))
            else:
                _parallel([i for i in items if i.name not in skipped], workers,
                          label, [src, *outputs], ignore, counts, mode)
        else:
            outputs = [handle(i, os.O_CREAT | os.O_EXCL | os.O_WRONLY) for i in (1, 2)]
            _copy(src, outputs, before.st_size, mode == "range")
            counts["source_bytes"] += before.st_size * (2 if mode == "range" else 1)
            counts["files"] += 1
        _metadata(src, outputs, before)
        after = os.stat(paths[0], dir_fd=parents[0], follow_symlinks=False)
        if _stamp(before) != _stamp(after):
            raise RuntimeError("source changed")


def _parallel(items, workers, label, parents, ignore, counts, mode):
    """Benchmark control. Only fan out once. Join before closing parent fds."""
    from concurrent.futures import ThreadPoolExecutor

    def batch(start):
        local = dict(directories=0, files=0, source_bytes=0)
        for i in range(start, len(items), workers):
            item = items[i]
            _visit(os.path.join(label, item.name), [item.name]*3, parents,
                   ignore, local, mode, item.stat(follow_symlinks=False))
        return local

    with ThreadPoolExecutor(max_workers=workers) as pool:
        for local in pool.map(batch, range(workers)):
            for key in counts:
                counts[key] += local[key]


def fd_pair(source, base, candidate, *, ignore, mode="stream", workers=1):
    """Require stable, private, disjoint directories and the standard ignore callback."""
    source, base, candidate = map(Path, (source, base, candidate))
    parent = base.parent.resolve(strict=True)
    before = source.lstat()
    if (workers not in (1, 2, 4) or mode not in ("stream", "range") or candidate.parent.resolve(strict=True) != parent
            or base.name == candidate.name or parent.is_relative_to(source.resolve(strict=True))
            or not stat.S_ISDIR(before.st_mode)):
        raise ValueError("unsafe layout or unsupported method")
    counts = dict(directories=0, files=0, source_bytes=0)
    made = []
    try:
        for p in (base, candidate):
            p.mkdir(mode=0o700)
            made.append(p)
        _visit(os.fspath(source), [source, base, candidate], [None]*3, ignore, counts, mode, before, workers)
        return counts
    except BaseException:
        for root in reversed(made):
            os.chmod(root, 0o700)
            for parent, dirs, _ in os.walk(root):
                for child in dirs:
                    os.chmod(os.path.join(parent, child), 0o700)
            shutil.rmtree(root)
        raise
