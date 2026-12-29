"""Turn proposed literal text edits into verified ProjectHost jobs and reversible Git patches."""
from difflib import unified_diff
from hashlib import sha256
from io import StringIO
from pathlib import Path
import re
import unicodedata

from batch2_protocol import Refusal
from .project_sources import MAX_TEXT, read_source, safe_path

_PREFIX = "candidate/"
_CONTROLS = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f-\x9f\ud800-\udfff]")


def _check(ok, code):
    if not ok:
        raise Refusal(code)


def _inventory(items):
    _check(type(items) is list and 1 <= len(items) <= 99, "INVALID_INVENTORY")
    files, aliases, refs = {}, set(), set()
    for item in items:
        _check(type(item) is dict and item.keys() == {"path", "sha256", "ref"}
               and all(type(s) is str for s in item.values()), "INVALID_INVENTORY")
        path = safe_path(item["path"])
        ref = item["ref"]
        alias = unicodedata.normalize("NFC", path.casefold())
        _check(alias not in aliases and not _CONTROLS.search(path)
               and ref.strip() and ref not in refs and not _CONTROLS.search(ref)
               and re.fullmatch("[a-f0-9]{64}", item["sha256"]), "INVALID_INVENTORY")
        files[path] = item
        aliases.add(alias)
        refs.add(ref)
    return files


def _text(value):
    _check(type(value) is str and len(value) <= MAX_TEXT
           and not _CONTROLS.search(value), "INVALID_TEXT")
    return len(value.encode("utf-8"))


def _read(project, item):
    try:
        raw = read_source(project, item, MAX_TEXT)
        text = raw.decode("utf-8")
    except (OSError, UnicodeError):
        raise Refusal("INVALID_SOURCE") from None
    _check(text and not _CONTROLS.search(text), "INVALID_SOURCE")
    return text


def _build(project, item, edits):
    path = item["path"]
    output = safe_path(_PREFIX + path)
    text = _read(project, item)
    spans = []
    size = len(text.encode())
    for change in edits:
        old, new = change["old"], change["new"]
        size += _text(new) - _text(old)
        _check(old and old != new, "INVALID_EDIT")
        begin = text.find(old)
        # str.count skips overlapping occurrences, e.g. 'aa' in 'aaa'.
        _check(begin >= 0 and text.find(old, begin + 1) < 0, "AMBIGUOUS_EDIT")
        spans.append((begin, begin + len(old), new))
    _check(size <= MAX_TEXT, "OUTPUT_TOO_LARGE")
    spans.sort()
    first = cursor = spans[0][0]
    parts = []
    for begin, end, replacement in spans:
        _check(cursor <= begin, "OVERLAPPING_EDIT")
        parts.extend((text[cursor:begin], replacement))
        cursor = end
    old, new = text[first:cursor], "".join(parts)
    _check(old != new, "UNCHANGED_EDIT")
    result = text[:first] + new + text[cursor:]
    job = dict(op="replace", sources=[item["ref"]], output=output, old=old, new=new,
               expected_sha256=sha256(result.encode()).hexdigest())
    return job, text, result


def compile_changes(project: Path, inventory: list[dict], edits: list[dict], *, limit: int = 4) -> list[dict]:
    """One literal replacement per authorized file, in original source coordinates."""
    files = _inventory(inventory)
    _check(type(limit) is int and 1 <= limit <= 99
           and type(edits) is list and 1 <= len(edits) <= 128, "INVALID_EDIT_COUNT")
    groups = {}
    for edit in edits:
        _check(type(edit) is dict and edit.keys() == {"path", "old", "new"}
               and type(edit["path"]) is str, "INVALID_EDIT")
        path = safe_path(edit["path"])
        _check(path in files, "UNAUTHORIZED_SOURCE")
        groups.setdefault(path, []).append(edit)
    _check(len(groups) <= limit, "EDIT_LIMIT")
    return [_build(project, files[path], groups[path])[0] for path in sorted(groups)]


def _diff(path, before, after):
    # Use LF as Git's sole line separator. Keep CR, Unicode separators and EOF state.
    quoted = path.replace('"', '\\"')
    left, right = f'"a/{quoted}"', f'"b/{quoted}"'
    yield f"diff --git {left} {right}\n"
    for line in unified_diff(StringIO(before).readlines(), StringIO(after).readlines(), left, right):
        yield line
        if not line.endswith("\n"):
            yield "\n\\ No newline at end of file\n"


def patches(project, inventory, jobs) -> dict[str, str]:
    """Rebuild every job from verified originals. No proposed hash or output path is trusted."""
    files = _inventory(inventory)
    _check(type(jobs) is list and 1 <= len(jobs) <= len(files), "INVALID_JOB")
    by_path = {}
    for job in jobs:
        _check(type(job) is dict and job.keys() ==
               {"op", "sources", "output", "old", "new", "expected_sha256"}
               and type(job["output"]) is str and job["output"].startswith(_PREFIX), "INVALID_JOB")
        path = job["output"][len(_PREFIX):]
        _check(path in files and path not in by_path, "INVALID_JOB")
        by_path[path] = job
    forward, reverse = StringIO(), StringIO()
    for path, job in sorted(by_path.items()):
        expected, before, after = _build(project, files[path], [job])
        _check(job == expected, "INVALID_JOB")
        forward.writelines(_diff(path, before, after))
        reverse.writelines(_diff(path, after, before))
    return dict(forward=forward.getvalue(), reverse=reverse.getvalue())
