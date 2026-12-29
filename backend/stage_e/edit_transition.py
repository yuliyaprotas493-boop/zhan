"""Trace a quoted opening action to a single editable JSX field. Never run project code."""
import re

from . import ts_preflight as tool


def targets(files: dict[str, str], caption: str) -> list[dict]:
    result = tool.inspect_caption(files,caption,"--edit-targets")
    if not result:
        return []
    path, row = result
    try:
        line, column, tag = row["line"], row["column"], row["tag"]
        ident = r"[a-zA-Z_$][a-zA-Z0-9_$]*"
        if (type(line) is not int or line < 1
                or type(column) is not int or column < 1 or tag not in ("input", "textarea")
                or not re.match("<" + tag + r"(?=\s|$)", files[path].splitlines()[line-1][column-1:])
                or not all(re.fullmatch(ident, row[k]) for k in ("component", "binding"))
                or not re.fullmatch(ident + r' === "[\w-]{1,64}"', row["mode"])
                or row["seed"] not in ("original", "unknown") or type(row["fieldHints"]) is not list
                or not all(type(h) is str and h.isprintable() and 0 < len(h) <= 120 for h in row["fieldHints"])):
            return []
        return [dict(path=path, line=line, column=column, tag=tag, component=row["component"],
                     mode=row["mode"], label=caption, binding=row["binding"],
                     fieldHints=row["fieldHints"], seed=row["seed"])]
    except (OSError, ValueError, KeyError, TypeError, IndexError):
        return []
