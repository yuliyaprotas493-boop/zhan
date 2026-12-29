"""Explicit local-trial boundary. A pinned package has no writable roots or Git dependencies."""
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import stat


def unique(pairs):
    mapping = dict(pairs)
    if len(mapping) != len(pairs):
        raise ValueError("duplicate manifest entry")
    return mapping


def stamp(info):
    return (info.st_dev, info.st_ino, info.st_mode, info.st_nlink, info.st_size,
            info.st_ctime_ns, info.st_mtime_ns)


def walk_error(error):
    raise error


class TrialSeal:
    """Pin the trusted launch manifest and the exact same tree for this process."""
    def _binary_set(self,manifest):
        return len(manifest["binaries"])==len(set(manifest["binaries"]))==3

    def __init__(self, root: Path, raw: bytes):
        manifest = json.loads(raw, object_pairs_hook=unique)
        if (set(manifest) != {"revision", "binaries", "sha256"}
                or not re.fullmatch("[0-9a-f]{40}", manifest["revision"])
                or not {"start.py", "backend/stage_e/project_server.py",
                        "dist-stage-e-genui/stage-e-genui.html"} <= manifest["sha256"].keys()
                or "manifest.json" in manifest["sha256"]
                or not set(manifest["binaries"]) <= manifest["sha256"].keys()
                or not self._binary_set(manifest)):
            raise ValueError("invalid trial manifest")
        self.root = root
        self.revision = manifest["revision"]
        self.digest = sha256(raw).hexdigest()
        self.files = {**manifest["sha256"], "manifest.json": self.digest}
        self.binaries = set(manifest["binaries"])
        self.directories = {str(d) for name in self.files for d in Path(name).parents}
        self.initial = self._measure(full=True)

    def _measure(self, *, full):
        tree = {}
        if self.root.resolve(strict=True) != self.root:
            raise ValueError("invalid trial location")
        for base, dirs, files in os.walk(self.root, onerror=walk_error):
            folder = Path(base)
            name = str(folder.relative_to(self.root))
            if name not in self.directories or any((folder / child).is_symlink() for child in dirs):
                raise ValueError("unexpected trial directory")
            tree[name] = stamp(folder.lstat())
            for child in files:
                path = folder / child
                name = str(path.relative_to(self.root))
                info = path.lstat()
                if (name not in self.files or info.st_nlink != 1 or not stat.S_ISREG(info.st_mode)
                        or name in self.binaries and not os.access(path, os.X_OK)):
                    raise ValueError("invalid trial file")
                tree[name] = stamp(info)
                if not full:
                    continue
                fd = os.open(path, os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW)
                with os.fdopen(fd, "rb") as stream:
                    if (stamp(os.fstat(fd)) != tree[name] or sha256(stream.read()).hexdigest() != self.files[name]
                            or stamp(path.lstat()) != tree[name]):
                        raise ValueError("trial file changed")
        if tree.keys() != self.directories | self.files.keys():
            raise ValueError("missing trial files")
        return tree

    def intact(self, *, full=False):
        try:
            return self._measure(full=full) == self.initial
        except (ValueError, RuntimeError, OSError):
            return False

    def identity(self):
        return dict(mode="linux-trial-v1", revision=self.revision, manifestSha256=self.digest,
                    files=len(self.files))

    def boundary(self, root, before):
        passed = self.root == root and before is True and self.intact(full=True)
        return dict(**self.identity(), status="pass" if passed else "fail",
                    violations=[] if passed else ["trial manifest or sealed file tree changed"])

    def matches(self, report):
        return any(item.get("name") == "authorization_boundary" and item.get("status") == "pass"
                   and self.identity().items() <= item.items() for item in report.get("checks", []))


class ProjectSeal(TrialSeal):
    """An explicit local project release. Never accept a rehearsal's approval report."""
    def _binary_set(self,manifest):
        editor="backend/text-editor-rust/target/release/zhan-text-edit"
        if editor not in manifest["sha256"] and "backend/stage_e/text_scope.py" not in manifest["sha256"]:
            return super()._binary_set(manifest)
        return (len(manifest["binaries"])==4 and set(manifest["binaries"])=={
            editor,"backend/core-rust/target/release/console-core","backend/runtime-rust/target/release/gen-runtime",
            "backend/genkernel-rust/target/release/genkernel"} and
            {"backend/stage_e/text_"+m+".py" for m in ("editor","scope","programs","worker","service")}
            | {"backend/verification/text_audit.py"} <= manifest["sha256"].keys())

    def __init__(self,root,raw):
        super().__init__(root,raw)
        if ("backend/stage_e/engineering.py" not in self.files or "reviewer6.json" in self.files
                or "backend/verification/project_review.py" not in self.files):
            raise ValueError("invalid project manifest")

    def identity(self):
        return dict(super().identity(),mode="linux-project-v1")
