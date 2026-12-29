"""Optional syntax and declaration preflight using TypeScript 5.9.3 (Apache-2.0).

Only paths in the supplied text map are reported. No project reads, inference,
type checking, runtime test or review. Lines and UTF-16 columns are one-based.
Node must be supplied by the trusted host. Missing or incompatible tools fail
closed as unavailable. The companion .cjs pins the application's compiler bytes.
"""
from collections import deque
from contextlib import contextmanager
from contextvars import ContextVar
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import shutil
import stat
import subprocess
from threading import Lock

from batch2_protocol import Refusal
from .project_sources import safe_path


_HELPER = Path(__file__).resolve().with_suffix(".cjs")
_COMPILER = "TypeScript 5.9.3"
_HINTS = {
    "TS1003": "此处需要名称",
    "TS1005": "核对缺少的符号和配对括号",
    "TS1109": "此处缺少表达式",
    "TS1128": "此处需要声明或语句，检查是否多了括号或提前结束了代码块",
    "TS1136": "请核对对象属性和前后的逗号",
    "TS1160": "模板字符串没有结束",
    "TS1161": "正则表达式没有结束",
    "TS1381": "检查多余的右花括号",
    "TS17002": "检查标签的开头和结尾是否一致",
    "TS17008": "缺少对应的结束标签",
    "TS2300": "名称重复，请核对现有声明",
    "TS2451": "同一作用域重复声明了变量，请核对首次声明",
    "TS8010": "JavaScript 文件中不能直接写类型标注",
}


def _unavailable(reason):
    return dict(status="unavailable", feedback=reason, diagnostics=[], compiler=_COMPILER)


def _inputs(files):
    if type(files) is not dict or not 1 <= len(files) <= 4:
        raise ValueError("一次只能预检 1 到 4 份文件。")
    size = 0
    result = {}
    for path, text in files.items():
        try:
            safe_path(path)
        except Refusal:
            raise ValueError("文件路径不符合要求。") from None
        if type(text) is not str:
            raise ValueError("请提供文件原文。")
        size += len(text.encode("utf-8"))
        if size > 4 * 1024 * 1024:
            raise ValueError("预检原文总量不得超过 4 MiB。")
        ext = Path(path).suffix.lower()
        if ext in (".ts", ".tsx", ".js", ".jsx"):
            result[path] = (ext[1:], text)
    return result


def _node():
    # Ignore relative PATH entries, including the inspected working directory.
    search = os.pathsep.join(p for p in os.get_exec_path() if os.path.isabs(p))
    return shutil.which("node", path=search)


def _scope(inputs, files):
    return f"仅预检 {len(inputs)}/{len(files)} 份文件的语法和声明。"


def _clean(scope):
    return dict(status="clean", feedback=scope + "未发现错误，功能和独审仍需另行验证。",
                diagnostics=[], compiler=_COMPILER)


def check(files: dict[str, str]) -> dict:
    """Inspect the supported subset in path order and report at most four errors."""
    inputs = _inputs(files)
    if not inputs:
        return _unavailable("没有可预检的 TS、TSX、JS 或 JSX 文件。")
    paths = sorted(inputs)
    node = _node()
    if not node or not _HELPER.is_file() or _HELPER.is_symlink():
        return _unavailable("本机缺少 Node.js 或预检工具，未检查语法。")
    payload = json.dumps([inputs[p] for p in paths], ensure_ascii=False).encode()
    diagnostics = []
    try:
        proc = subprocess.run([str(Path(node).resolve()), "--max-old-space-size=512", "--no-addons", str(_HELPER)],
                              input=payload, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, check=True,
                              env={"LANG": "C.UTF-8"}, cwd=_HELPER.parent, timeout=20)
        rows = json.loads(proc.stdout)
        if type(rows) is not list or len(rows) > 4:
            raise ValueError
        for row in rows:
            i = row["index"]
            if (type(i) is not int or not 0 <= i < len(paths)
                    or not all(type(row[k]) is int and row[k] > 0 for k in ("line", "column"))
                    or not re.fullmatch(r"TS[0-9]+", row["code"]) or not isinstance(row["message"], str)):
                raise ValueError
            diagnostics.append(dict(path=paths[i], line=row["line"], column=row["column"],
                                    code=row["code"], message=row["message"]))
    except (OSError, subprocess.SubprocessError, ValueError, KeyError, TypeError):
        return _unavailable("本机预检未完成，请核对 Node.js 和固定版本的 TypeScript。")
    scope = _scope(inputs, files)
    if not diagnostics:
        return _clean(scope)
    notes = []
    for row in diagnostics:
        path, code = row["path"], row["code"]
        short = path if len(path) <= 68 else "…" + path[-67:]
        hint = _HINTS.get(code, "请核对此处语法和相邻语句")
        notes.append(f'{short}:{row["line"]}:{row["column"]} {code} {hint}。')
    return dict(status="invalid", feedback=scope + "\n" + "\n".join(notes),
                diagnostics=diagnostics, compiler=_COMPILER)


# Only successful checks are reusable. Keep neither input objects nor reports.
_lock = Lock()
_environment = None
_successes = deque(maxlen=4)


def _credentials(*extensions):
    """Fingerprint the trusted toolchain. The helper still pins the compiler on every miss."""
    try:
        node = _node()
        if not node:
            return None
        compiler = _HELPER.parent.parent.parent / "node_modules/typescript/lib/typescript.js"
        tools = []
        for path in (Path(node).resolve(strict=True), _HELPER, compiler, *extensions):
            info = path.lstat()
            if not stat.S_ISREG(info.st_mode) or path.resolve(strict=True) != path:
                return None
            tools.append((str(path), info.st_dev, info.st_ino, info.st_mode, info.st_uid, info.st_gid,
                          info.st_size, info.st_mtime_ns, info.st_ctime_ns))
        context = (os.get_exec_path(), os.geteuid(), os.getegid(), os.getgroups(), str(node), _COMPILER, tools)
        return sha256(json.dumps(context).encode()).digest()
    except (AttributeError, OSError, RuntimeError):
        return None


def check_cached(files: dict[str, str]) -> dict:
    """Same contract as check; cache at most four SHA-256 digests under one toolchain."""
    global _environment
    if type(files) is dict and len(files) <= 4:
        files = files.copy()  # Hash and inspect the same immutable strings across a subprocess wait.
    inputs = _inputs(files)
    if not inputs:
        return check(files)
    stamp = _credentials()
    key = sha256(json.dumps(files, sort_keys=True, ensure_ascii=False).encode()).digest()
    with _lock:
        if stamp != _environment:
            _successes.clear()
            _environment = stamp
        if stamp is not None and key in _successes:
            return _clean(_scope(inputs, files))
    report = check(files)
    if stamp is not None and report["status"] == "clean" and stamp == _credentials():
        with _lock:
            if stamp == _environment and key not in _successes:
                _successes.append(key)
    return report


_parses = ContextVar("stage_e_caption_inspections", default=None)
_LINKED = ("--ui-program","--ui-textarea","--ui-appearance","--ui-empty")
_ANALYZERS = {"--forms":"form_map.cjs", "--edit-targets":"edit_transition.cjs",
              "--discard":"discard_map.cjs"}
_INVENTORIES = {"--choice-state":("choice_state.cjs","action_map.cjs"),
                "--ui-program":("ui_regions.cjs","ui_focus.cjs"),
                "--ui-textarea":("ui_textarea.cjs",),
                "--ui-appearance":("ui_appearance.cjs","choice_state.cjs","action_map.cjs"),
                "--ui-empty":("ui_empty.cjs",),
                "--direct-bindings":("copy_binding.cjs","roving_binding.cjs"),
                "--ui-bindings":("shortcut_binding.cjs", "disclosure_binding.cjs",
                                 "row_binding.cjs", "group_summary.cjs"),
                "--ui-context":("ui_context.cjs",), "--edit-spans":("edit_spans.cjs",),
                "--group-summary":("group_summary.cjs",), "--back-link":("back_link.cjs",)}


def _siblings(paths):
    """Map only unambiguous same-directory import specifiers to local indices."""
    siblings = {}
    for index, name in enumerate(paths):
        file = Path(name)
        table = siblings.setdefault(file.parent,{})
        for key in ("./"+file.name,"./"+file.stem):
            table[key] = index if key not in table else None
    return [{k:v for k,v in siblings[Path(name).parent].items() if v is not None and v!=i}
            for i,name in enumerate(paths)]


def inventory(files, kind):
    """Run a closed set of JSX extractors over one immutable authorized mapping.

    The path table stays here. A cached result contains only parser bytes and
    is decoded anew each time. Each consumer checks its own spans and fields.
    """
    if type(files) is not dict or not 1 <= len(files) <= 99 or kind not in _INVENTORIES:
        raise ValueError
    inputs, size = {}, 0
    for path,text in files.copy().items():
        if type(text) is not str or len(text)>4*1024*1024:
            raise ValueError
        size += len(text.encode())
        if size>4*1024*1024:
            raise ValueError
        units = _inputs({path:text})
        if kind in ("--choice-state","--edit-spans") or kind in _LINKED or Path(path).suffix.lower() in (".tsx",".jsx",".js"):
            inputs.update(units)
    paths = sorted(inputs)
    helpers = [_HELPER.with_name(name) for name in _INVENTORIES[kind]]
    node = _node()
    if not paths or not node or any(not p.is_file() or p.is_symlink() for p in (_HELPER,*helpers)):
        raise ValueError
    units = [inputs[p] for p in paths]
    if kind in _LINKED:
        units = [(*unit,links) for unit,links in zip(units,_siblings(paths))]
    payload = json.dumps(units,ensure_ascii=False).encode()
    memo = _parses.get()
    stamp = _credentials(*helpers) if memo is not None else None
    key = (stamp,kind,tuple(paths),sha256(payload).digest()) if stamp else None
    if key and key in memo:
        raw = memo[key]
    else:
        raw = subprocess.run([str(Path(node).resolve()), "--max-old-space-size=512", "--no-addons",
                              str(_HELPER),kind], input=payload, stdout=subprocess.PIPE,
                             stderr=subprocess.DEVNULL, check=True, env={"LANG":"C.UTF-8"},
                             cwd=_HELPER.parent, timeout=20).stdout
    if len(raw)>8*1024*1024:
        raise ValueError
    rows = json.loads(raw)
    if type(rows) is not list:
        raise ValueError
    if key and len(memo)<4 and len(raw)<=524288 and stamp==_credentials(*helpers):
        memo[key] = raw
    return paths, rows


@contextmanager
def inspection_scope():
    """Reuse static analysis within a single synchronous verification only."""
    if _parses.get() is not None:
        yield
        return
    memo = {}
    token = _parses.set(memo)
    try:
        yield
    finally:
        memo.clear()
        _parses.reset(token)


def inspect_caption(files, caption, kind):
    """Return one untrusted row with its path, or None. No project code or path is passed to Node."""
    if (type(files) is not dict or not 1 <= len(files) <= 99 or type(caption) is not str
            or not 1 <= len(caption) <= 120 or caption != caption.strip() or not caption.isprintable()):
        return None
    try:
        extension = _HELPER.with_name(_ANALYZERS[kind])
        if kind == "--discard":
            # The wish contains two labels. Neither is known before parsing.
            inputs, size = {}, 0
            for path, text in files.items():
                if type(text) is not str or len(text) > 4 * 1024 * 1024:
                    return None
                size += len(text.encode())
                if size > 4 * 1024 * 1024:
                    return None
                if Path(path).suffix.lower() in (".tsx", ".jsx", ".js"):
                    inputs.update(_inputs({path: text}))
            if not inputs:
                return None
        else:
            inputs = _inputs({p: text for p, text in files.items()
                              if Path(p).suffix.lower() in (".tsx", ".jsx", ".js") and caption in text})
        paths = sorted(inputs)
        node = _node()
        if not node or any(not p.is_file() or p.is_symlink() for p in (_HELPER, extension)):
            return None
        payload = json.dumps([caption, [inputs[p] for p in paths]], ensure_ascii=False).encode()
        memo = _parses.get()
        stamp = _credentials(extension) if memo is not None else None
        key = (stamp, kind, tuple(paths), sha256(payload).digest()) if stamp else None
        if key and key in memo:
            raw = memo[key]
        else:
            raw = subprocess.run([str(Path(node).resolve()), "--max-old-space-size=512", "--no-addons",
                                  str(_HELPER), kind], input=payload, stdout=subprocess.PIPE,
                                 stderr=subprocess.DEVNULL, check=True, env={"LANG":"C.UTF-8"},
                                 cwd=_HELPER.parent, timeout=20).stdout
        rows = json.loads(raw)
        if type(rows) is not list or len(rows)>1:
            return None
        if rows:
            index = rows[0]["index"]
            if type(index) is not int or not 0 <= index < len(paths):
                return None
        # Only compiler output is reusable. Validate row fields and all live
        # authorization, receipts, decisions and file contents on every read.
        if key and key not in memo and len(memo)<4 and len(raw)<=16384 and stamp==_credentials(extension):
            memo[key] = raw
        return (paths[index],rows[0]) if rows else None
    except (OSError, ValueError, KeyError, TypeError, RuntimeError, subprocess.SubprocessError):
        return None
