"""Find one unambiguous, locally guarded JSX submit action in supplied text only.

A guard's evidence is source for human inspection, never an edit expression.
No result on ambiguity or tool failure. No project paths sent to Node, no retained source.
"""

from . import ts_preflight as tool


def forms(files: dict[str, str], caption: str) -> list[dict]:
    result = tool.inspect_caption(files,caption,"--forms")
    if not result:
        return []
    path, row = result
    try:
        line, hints, guards = row["line"], row["fieldHints"], row["guards"]
        if (type(line) is not int or line < 1
                or not files[path].splitlines()[line-1].lstrip().startswith("<button")
                or type(row["component"]) is not str or not row["component"]
                or type(hints) is not list or not all(type(h) is str and 0 < len(h) <= 120 for h in hints)
                or type(guards) is not list or not 1 <= len(guards) <= 8
                or any(set(g) != {"condition", "kind", "evidence"}
                       or g["kind"] not in ("empty", "duplicate", "unchanged", "length")
                       or any(type(g[k]) is not str or not 0 < len(g[k]) <= 240
                              for k in ("condition", "evidence")) for g in guards)):
            return []
        return [dict(path=path, line=line, component=row["component"], label=caption,
                     fieldHints=hints, guards=guards)]
    except (OSError, ValueError, KeyError, TypeError, IndexError):
        return []
