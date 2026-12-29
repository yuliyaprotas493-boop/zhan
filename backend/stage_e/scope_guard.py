"""Reject new unbound values and explicit duplicate JSX props in changed units.

One file at a time, with neither project resolution nor semantic diagnostics.
An existing unresolved name may be an ambient dependency. It is grandfathered
only within that file. This does not check members, types or runtime behavior.
"""
from hashlib import sha256
import json
from pathlib import Path
import re
import subprocess

from . import ts_preflight as tool


_UNAVAILABLE = "无法完成变量和 JSX 属性检查。"
_HINT = {"missing": "未找到变量或组件的声明", "duplicate": "同一标签重复设置属性",
         "syntax": "源码语法或声明有误"}


def _inspect(paths, payload):
    helper = tool._HELPER
    extension = helper.with_name("scope_guard.cjs")
    node = tool._node()
    if not node or any(not p.is_file() or p.is_symlink() for p in (helper, extension)):
        raise ValueError(_UNAVAILABLE)
    memo = tool._parses.get()
    stamp = tool._credentials(extension) if memo is not None else None
    key = (stamp, "--scope-guard", tuple(paths), sha256(payload).digest()) if stamp else None
    if key and key in memo:
        return memo[key]
    raw = subprocess.run([str(Path(node).resolve()), "--max-old-space-size=512", "--no-addons",
                          str(helper), "--scope-guard"], input=payload, stdout=subprocess.PIPE,
                         stderr=subprocess.DEVNULL, check=True, env={"LANG":"C.UTF-8"},
                         cwd=helper.parent, timeout=20).stdout
    if len(raw) > 8192:
        raise ValueError(_UNAVAILABLE)
    if key and len(memo) < 4 and stamp == tool._credentials(extension):
        memo[key] = raw
    return raw


def check(before: dict[str, str], after: dict[str, str]) -> None:
    """Return None on success, otherwise raise ValueError with a short reason."""
    try:
        for files in (before, after):
            if (type(files) is not dict or not 1 <= len(files) <= 4 or
                    any(type(s) is not str or len(s) > 4 * 1024 * 1024 for s in files.values())):
                raise ValueError
        prior, current = tool._inputs(before.copy()), tool._inputs(after.copy())
        paths = sorted(current)
        if not (before.keys() == after.keys() == prior.keys() == current.keys()):
            raise ValueError
        payload = json.dumps([[*prior[p], current[p][1]] for p in paths], ensure_ascii=False).encode()
        rows = json.loads(_inspect(paths, payload))
        if type(rows) is not list or len(rows) != len(paths):
            raise ValueError
        for i, row in enumerate(rows):
            if type(row) is not dict or type(row["index"]) is not int or row["index"] != i:
                raise ValueError
            if row == {"index":i, "kind":"clean"}:
                continue
            if (set(row) != {"index", "kind", "line", "name"} or row["kind"] not in _HINT
                    or type(row["line"]) is not int or row["line"] < 1
                    or not re.fullmatch(r"[\w$:.\-]{1,96}", row["name"])):
                raise ValueError
    except (OSError, ValueError, KeyError, TypeError, RuntimeError, subprocess.SubprocessError):
        raise ValueError(_UNAVAILABLE) from None
    for path, row in zip(paths, rows):
        if row["kind"] != "clean":
            raise ValueError(f'{path} 第 {row["line"]} 行{_HINT[row["kind"]]}「{row["name"]}」。')
