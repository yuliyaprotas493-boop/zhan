"""Find a uniquely named opener and matching discard action in supplied JSX."""
import re

from . import ts_preflight as tool


_ID = r"[a-zA-Z_$][a-zA-Z0-9_$]*"
_MEMBER = _ID + r"(?:\." + _ID + r"|\[[0-9]{1,5}\]){0,6}"
_LITERAL = r'"[\w -]{0,64}"|true|false'
_ATOM = rf"(?:{_MEMBER}|{_LITERAL})"
_SEED = rf"(?:{_ATOM}|\({_ATOM}(?: \?\? {_ATOM}){{1,4}}\))"


def targets(files: dict[str, str], wish: str) -> list[dict]:
    if type(files) is not dict or not 1 <= len(files) <= 99:
        return []
    files = files.copy()
    result = tool.inspect_caption(files, wish, "--discard")
    if not result:
        return []
    path, row = result
    try:
        if set(row) != {"index", "component", "opener", "action", "line", "guard", "dirty", "callback"}:
            return []
        line = row["line"]
        if (type(line) is not int or line < 1
                or not all(re.fullmatch(_ID, row[k]) for k in ("component", "callback"))
                or not all(row[k] and row[k] in wish for k in ("opener", "action"))
                or row["opener"] == row["action"]
                or not re.fullmatch(_MEMBER + r' === "[\w-]{1,64}"', row["guard"])
                or not 0 < len(row["dirty"]) <= 1024
                or not all(re.fullmatch(_ID + " !== " + _SEED, term)
                           for term in row["dirty"].split(" || "))
                or files[path].splitlines()[line-1].count("onClick={" + row["callback"] + "}") != 1):
            return []
        return [dict(path=path, **{k: v for k, v in row.items() if k != "index"})]
    except (ValueError, KeyError, TypeError, IndexError, AttributeError):
        return []
