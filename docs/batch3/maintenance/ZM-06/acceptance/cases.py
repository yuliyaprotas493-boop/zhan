"""Frozen byte oracles for ZM-06. No code from the editor, intake or reviewer."""
from dataclasses import dataclass
from hashlib import sha256
import json
from pathlib import Path
from subprocess import check_output

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[4]


def digest(data):
    return sha256(data).hexdigest()


@dataclass
class Case:
    title: str
    wish: str
    originals: dict[str, bytes]
    expected: dict[str, bytes]
    matches: dict[str, int]

    def prepare(self, dest):
        dest.mkdir(mode=0o700)
        for name, data in self.originals.items():
            p = dest / name
            assert p.resolve().is_relative_to(dest.resolve())
            p.parent.mkdir(exist_ok=True, parents=True)
            p.write_bytes(data)
        self.check_tree(dest)

    def check_tree(self, dest, *, trial=False):
        paths = list(dest.rglob("*"))
        assert not any(f.is_symlink() for f in paths)
        actual = {f.relative_to(dest).as_posix(): f.read_bytes() for f in paths if f.is_file()}
        assert actual == (self.expected if trial else self.originals)

    def report(self):
        return {
            "protocol": "zhan.text-check.v1", "original": digest(self.wish.encode()),
            "sources": {k: digest(v) for k, v in self.originals.items()},
            "results": {k: digest(v) for k, v in self.expected.items()}, "matches": self.matches,
        }


def guide():
    spec = json.loads((HERE / "guide.json").read_bytes())
    old, new = spec["before"].encode(), spec["after"].encode()
    originals, expected, matches = {}, {}, {}
    for name, meta in spec["files"].items():
        source = spec["revision"] + ":" + meta["path"]
        raw = check_output(["git", "show", source], cwd=ROOT)
        assert digest(raw) == meta["original"]
        result = raw
        for offset in reversed(meta["offsets"]):
            assert raw[offset:offset + len(old)] == old
            result = result[:offset] + new + result[offset + len(old):]
        assert digest(result) == meta["expected"]
        originals[name], expected[name] = raw, result
        if meta["offsets"]:
            matches[name] = len(meta["offsets"])
    return Case(spec["title"], spec["wish"], originals, expected, matches)


def reserved(path):
    raw = path.read_bytes()
    assert digest(raw) == (HERE / "reserved.sha256").read_text().strip()
    spec = json.loads(raw)
    files = spec["files"]
    return Case(spec["title"], spec["wish"],
                {k: a.encode() for k, (a, b, n) in files.items()},
                {k: b.encode() for k, (a, b, n) in files.items()},
                {k: n for k, (a, b, n) in files.items() if n})


def compare(case, trial_zip, report):
    """Additional independent checks, separate from the product's offline signature verification."""
    import stat
    from zipfile import ZipFile
    with ZipFile(trial_zip) as z:
        assert sorted(z.namelist()) == sorted("project/" + k for k in case.expected)
        for name, data in case.expected.items():
            member = z.getinfo("project/" + name)
            assert not stat.S_ISLNK(member.external_attr >> 16)
            assert member.file_size == len(data)
            assert z.read(member) == data
    # Serialize both so True cannot count as a single match, or 1.0 as an integer.
    assert json.dumps(report, sort_keys=True) == json.dumps(case.report(), sort_keys=True)
