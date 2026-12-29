"""Offer a count only for one directly rendered group binding. No project code is evaluated."""
from hashlib import sha256
import re
import subprocess

from . import ts_preflight as tool


_ID = r"[A-Za-z_$][A-Za-z0-9_$]*"
_MODE = "--group-summary"


def inventory(files: dict[str, str]) -> list[dict]:
    if type(files) is not dict or not 1 <= len(files) <= 99:
        return []
    try:
        files = files.copy()
        paths, rows = tool.inventory(files, _MODE)
        if type(rows) is not list or len(rows) > 40:
            return []
        for row in rows:
            if type(row) is not dict or set(row) != {
                    "index", "component", "label", "expression", "guard", "anchor", "first", "last", "line"}:
                return []
            i = row.pop("index")
            if type(i) is not int or not 0 <= i < len(paths):
                return []
            path = row["path"] = paths[i]
            text = files[path]
            anchor = row["anchor"]
            if (not all(re.fullmatch(_ID, row[k]) for k in ("component", "expression"))
                    or row["guard"] and not re.fullmatch("!?" + _ID, row["guard"])
                    or not row["label"].isprintable() or not 0 < len(row["label"]) <= 240
                    or not all(type(row[k]) is int for k in ("first", "last", "line"))
                    or not 1 <= row["first"] <= row["line"] <= row["last"] <= text.count("\n") + 1
                    or not re.fullmatch(r"<(h[1-6])\b[\s\S]{1,512}</\1>", anchor)
                    or text.count(anchor) != 1 or text.count("\n", 0, text.index(anchor)) + 1 != row["line"]):
                return []
            row["digest"] = sha256(text.encode()).hexdigest()
        return rows
    except (OSError, ValueError, KeyError, TypeError, IndexError, AttributeError, RuntimeError, subprocess.SubprocessError):
        return []


def compose(files, row):
    """Recheck the supplied site and insert only inside the unique, visible heading."""
    matches = [candidate for candidate in inventory(files) if candidate == row]
    if len(matches) != 1:
        raise ValueError("无法核对分组标题及其实际显示的列表。")
    site, = matches
    before = site["anchor"]
    count = "<span>（{" + site["expression"] + ".length}）</span>"
    if site["guard"]:
        count = "{" + site["guard"] + " && " + count + "}"
    offset = before.rindex("</")
    return [dict(path=site["path"], old=before, new=before[:offset] + count + before[offset:])]
