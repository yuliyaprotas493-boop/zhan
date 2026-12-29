"""Static list sites from supplied text. No project path or module is resolved in Node."""
from hashlib import sha256
import json
from pathlib import Path
import re
import subprocess

from . import ts_preflight as tool


def targets(files: dict[str, str]) -> list[dict]:
    if type(files) is not dict or not 1 <= len(files) <= 99:
        return []
    try:
        files = files.copy()
        inputs = {}
        for path, text in files.items():
            if Path(path).suffix.lower() in {".tsx", ".jsx", ".js"}:
                inputs.update(tool._inputs({path: text}))
        if not inputs or sum(len(s.encode()) for _, s in inputs.values()) > 4 * 1024 * 1024:
            return []
        paths = sorted(inputs)
        extension = tool._HELPER.with_name("list_structure.cjs")
        node = tool._node()
        if not node or any(not p.is_file() or p.is_symlink() for p in (tool._HELPER, extension)):
            return []
        payload = json.dumps([inputs[p] for p in paths], ensure_ascii=False).encode()
        memo = tool._parses.get()
        stamp = tool._credentials(extension) if memo is not None else None
        key = (stamp, "--list-structures", tuple(paths), sha256(payload).digest()) if stamp else None
        if key and key in memo:
            raw = memo[key]
        else:
            raw = subprocess.run([str(Path(node).resolve()), "--max-old-space-size=512", "--no-addons",
                                  str(tool._HELPER), "--list-structures"], input=payload, stdout=subprocess.PIPE,
                                 stderr=subprocess.DEVNULL, check=True, env={"LANG":"C.UTF-8"},
                                 cwd=tool._HELPER.parent, timeout=20).stdout
        rows = json.loads(raw)
        if type(rows) is not list or len(rows) > 60:
            return []
        ident = r"[A-Za-z_$][A-Za-z0-9_$]*"
        for row in rows:
            if type(row) is not dict or set(row) != {"index","component","source","rows","item","field",
                    "hook","hookLine","returnLine","line","column","mapLine","mapColumn","kind","guard","labels","hints"}:
                return []
            i = row.pop("index")
            if (type(i) is not int or not 0 <= i < len(paths)
                    or any(type(row[k]) is not int or row[k] < 1 for k in
                           ("line","column","mapLine","mapColumn","returnLine","hookLine"))
                    or any(not re.fullmatch(ident,row[k]) for k in ("component","source","rows","item","field"))
                    or not re.fullmatch(ident + r"(?:\.useState)?",row["hook"])
                    or row["guard"] != "" and not re.fullmatch("!?" + ident,row["guard"])
                    or row["kind"] not in ("simple","grouped")
                    or any(type(row[k]) is not list or any(type(s) is not str or not s.isprintable()
                            or not 0 < len(s) <= 120 for s in row[k]) for k in ("hints","labels"))):
                return []
            path = row["path"] = paths[i]
            lines = files[path].splitlines()
            if (not row["hookLine"] <= row["returnLine"] <= row["line"] <= row["mapLine"]
                    or row["kind"] == "simple" and (row["line"],row["column"],row["source"]) != (
                        row["mapLine"],row["mapColumn"],row["rows"])
                    or lines[row["line"]-1][:row["column"]-1].strip()
                    or not lines[row["returnLine"]-1].lstrip().startswith("return")
                    or not lines[row["line"]-1][row["column"]-1:].startswith("{"+row["source"]+".map(")
                    or not lines[row["mapLine"]-1][row["mapColumn"]-1:].startswith("{"+row["rows"]+".map(")):
                return []
        if key and key not in memo and len(memo)<4 and len(raw)<=16384 and stamp==tool._credentials(extension):
            memo[key] = raw
        return rows
    except (OSError, ValueError, KeyError, TypeError, IndexError, AttributeError, RuntimeError, subprocess.SubprocessError):
        return []
