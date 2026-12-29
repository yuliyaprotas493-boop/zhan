"""ZM-06 独立复核。只接收内存中的原话、两棵树或报告，无施工及签署能力。"""
from hashlib import sha256
from itertools import zip_longest
import json
import math
import re
import unicodedata


_PROTOCOL = "zhan.text-check.v1"
_WORD = r'([^"“”「」\\]{1,96})'
_QUOTED = f'(?:“{_WORD}”|「{_WORD}」|"{_WORD}")'
_ORDER = re.compile(
    rf'(?:请 *)?[把将] *(?:(?:所有|全部)文件中的 *)?{_QUOTED} *'
    rf'(?:(?:全部|统一) *)?(?:改|替换)[成为] *{_QUOTED} *。?'
)
_DEVICE = re.compile(r'CON|PRN|AUX|NUL|CONIN\$|CONOUT\$|CLOCK\$|(?:COM|LPT)[0-9]')
_CONTROL = re.compile(r'[\x00-\x08\x0b\x0c\x0e-\x1f\x7f-\x9f]')
# 仅在 JSON 解析成功、且解码结果不含孤立代理项之后使用。代理对占一个码点。
_ESCAPE = re.compile(r'\\(?:u[dD][89aAbB]..\\u....|u....|.)')


def _require(ok, reason="复核报告与试用包不一致。"):
    if not ok:
        raise ValueError(reason)


def _words(text):
    reason = "请用单句明确指定一对不同的原词和新词，各用一对引号括起。"
    _require(type(text) is str and not re.search(r'[\r\n\v\f\x1c-\x1e\x85\u2028\u2029]', text), reason)
    parsed = _ORDER.fullmatch(text.strip())
    _require(parsed, reason)
    old, new = (part for part in parsed.groups() if part is not None)
    _require(old != new and old == old.strip() and new == new.strip(), reason)
    _require(all(unicodedata.category(c) not in {"Cc", "Cf", "Cs", "Zl", "Zp"}
                 for c in old + new), reason)
    return old, new


def _mapping(value):
    _require(type(value) is dict and all(type(k) is str for k in value), "需要按名称列出的记录。")


def _paths(files):
    """独立检查原有工程与交付包的路径范围，拒绝目录别名和文件冲突。"""
    _mapping(files)
    reason = "文件数量、名称或目录不符合本机文字修订范围。"
    _require(1 <= len(files) <= 99, reason)
    seen = {}
    for path in files:
        _require(path.lower().endswith((".md", ".markdown", ".txt", ".rst", ".json")), reason)
        _require(len(path) <= 240 and not any(unicodedata.category(c) in {"Cf", "Cs"} for c in path)
                 and len(path.encode("utf-16-le")) <= 480, reason)
        normalized = unicodedata.normalize("NFKC", path)
        for name in (path, normalized.casefold()):
            _require(len(name) <= 240 and "__GOALID__" not in name
                     and not re.search(r'[\x00-\x1f\x7f-\x9f\u2028\u2029\\]', name)
                     and all(p and not p.startswith(".") and p not in {"target", "node_modules", "__pycache__"}
                             for p in name.split("/")), reason)
        parts, aliases = path.split("/"), normalized.split("/")
        _require(len(parts) == len(aliases), reason)
        prefix = ()
        for i, (part, alias) in enumerate(zip(parts, aliases)):
            _require(len(part.encode()) <= 255 and alias == alias.strip() and not alias.endswith(".")
                     and not re.search(r'[<>:"\\|?*]', alias), reason)
            prefix += (alias.casefold().upper(),)
            stem = prefix[-1].partition(".")[0].rstrip()
            _require(not _DEVICE.fullmatch(stem) and
                     (len(stem) > 8 or not re.search(r'~[0-9]+$', stem)), reason)
            node = (part, i == len(parts) - 1)
            _require(seen.setdefault(prefix, node) == node, reason)


def _sizes(files):
    size = 0
    for data in files.values():
        _require(type(data) is bytes and len(data) <= 2 << 20, "单份文件须为不超过 2 MiB 的字节。")
        size += len(data)
    _require(size <= 4 << 20, "整份副本不能超过 4 MiB。")


def _positions(value, word):
    start = 0
    while (hit := value.find(word, start)) >= 0:
        yield hit
        start = hit + len(word)


def _json_positions(source, old):
    """从解码后的值找命中，再映射回原文坐标。键和转义均不可编辑。"""
    def fields(pairs):
        keys = set()
        for key, _ in pairs:
            _require(key not in keys, "JSON 字段名重复。")
            _require(old not in key, "原词出现在 JSON 字段名中。")
            keys.add(key)

    def number(token):
        _require(math.isfinite(float(token)), "JSON 含非有限数字。")

    try:
        json.loads(source.removeprefix("\ufeff"), object_pairs_hook=fields,
                   parse_constant=number, parse_float=number, parse_int=str)
    except (json.JSONDecodeError, RecursionError):
        raise ValueError("JSON 结构无效或嵌套过深。") from None

    # 按完整字符串跳过其中所有转义引号。字段名已排除，故只有值会产生坐标。
    decoder = json.JSONDecoder()
    end = 0
    while (opening := source.find('"', end)) >= 0:
        value, end = decoder.raw_decode(source, opening)
        offset = opening + 1
        if len(value) != end - offset - 1:
            _require(not re.search(r'[\ud800-\udfff]', value), "JSON 转义含未配对的代理项。")
        if old not in value:
            continue
        escapes = _ESCAPE.finditer(source, offset, end - 1)
        escape = next(escapes, None)
        for pos in _positions(value, old):
            while escape and escape.start() < offset + pos:
                offset += len(escape.group()) - 1
                escape = next(escapes, None)
            _require(not escape or offset + pos + len(old) <= escape.start(),
                     "原词涉及 JSON 转义，不能逐字改动。")
            yield offset + pos


def _compare(source, trial, old, new, is_json, remaining):
    hits = []
    a = b = 0
    reason = "试用副本有遗漏或含原话未授权的改动。"
    for hit in _positions(source, old):
        _require(len(hits) < remaining, "整单最多可修改 4096 处。")
        hits.append(hit)
        # 两个游标只向前走，核对每段未改原文及紧随其后的新词。
        _require(trial.startswith(source[a:hit], b), reason)
        b += hit - a
        _require(trial.startswith(new, b), reason)
        a, b = hit + len(old), b + len(new)
    _require(source[a:] == trial[b:], reason)
    if is_json:
        pairs = zip_longest(hits, _json_positions(source, old))
        _require(all(raw == decoded for raw, decoded in pairs), "JSON 只能修改字符串值中的原文字面量。")
        # 新词不含引号、反斜杠或控制字符，所以逐段核对也证明了试用版结构不变。
    if hits:
        _require(not _CONTROL.search(source), "修订文件含不支持的控制字符。")
    return len(hits)


def _digest(data):
    return sha256(data).hexdigest()


def audit(text: str, originals: dict[str, bytes], tested: dict[str, bytes]) -> dict:
    """独立核对完整两版。严格 UTF-8 解码后逐码点相同等价于原字节相同。"""
    old, new = _words(text)
    _paths(originals)
    _mapping(tested)
    _require(originals.keys() == tested.keys(), "试用版文件名或文件集合有变化。")
    _sizes(originals)
    _sizes(tested)
    matches = {}
    remaining = 4096
    for path, data in originals.items():
        try:
            source, trial = data.decode("utf-8"), tested[path].decode("utf-8")
        except UnicodeDecodeError:
            raise ValueError("原件与试用副本均须是 UTF-8 文本。") from None
        _require(not re.search(r'\x00|\r(?!\n)', source), "原文含空字符或单独的回车。")
        count = _compare(source, trial, old, new, path.lower().endswith(".json"), remaining)
        if count:
            matches[path] = count
            remaining -= count
    _require(1 <= len(matches) <= 4, "每版须实际修改 1 至 4 份文件。")
    return dict(protocol=_PROTOCOL, original=_digest(text.encode()),
                sources={p: _digest(data) for p, data in originals.items()},
                results={p: _digest(data) for p, data in tested.items()}, matches=matches)


def verify(text, sources, outputs, report) -> None:
    """仅核对报告与试用包字段绑定。验签由调用方负责，命中事实需两版原件交给 audit。"""
    _words(text)
    _paths(sources)
    _mapping(report)
    _require(set(report) == {"protocol", "original", "sources", "results", "matches"})
    _require(type(report["protocol"]) is str and report["protocol"] == _PROTOCOL)
    _require(type(report["original"]) is str and report["original"] == _digest(text.encode()))
    for entries in (sources, outputs, report["sources"], report["results"]):
        _mapping(entries)
        _require(all(type(v) is str and re.fullmatch(r'[0-9a-f]{64}', v) for v in entries.values()))
    _require(sources == report["sources"] and 1 <= len(outputs) <= 4)
    expected = sources.copy()
    changed = set()
    for name, digest in outputs.items():
        path = name.removeprefix("candidate/")
        _require(path != name and path in sources and digest != sources[path])
        expected[path] = digest
        changed.add(path)
    counts = report["matches"]
    _mapping(counts)
    _require(report["results"] == expected and counts.keys() == changed)
    _require(all(type(n) is int and 1 <= n <= 4096 for n in counts.values()) and sum(counts.values()) <= 4096)
    # 同一原稿即便出现在不同目录，获准的字面改动也只有一种结果。
    by_source = {}
    for path, source in sources.items():
        outcome = expected[path], counts.get(path, 0)
        _require(by_source.setdefault(source, outcome) == outcome)
