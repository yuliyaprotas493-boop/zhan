"""公开文字契约的独立正反例。所有材料均在内存构造。"""
from copy import deepcopy
from hashlib import sha256
from itertools import product
import unittest

from verification.text_audit import audit, verify


def digest(value):
    return sha256(value).hexdigest()


def one(before, after, old="a", new="b", path="x.txt"):
    return audit(f'将「{old}」改成“{new}”', {path: before.encode()}, {path: after.encode()})


class TextAudit(unittest.TestCase):
    def setUp(self):
        self.text = '\u3000 请 把 全部文件中的 “aa”  全部 替换为 「aaa」 。  '
        self.before = {"夹/1.MD": b"\xef\xbb\xbfaa:aaaaa\r\n", "2.JsoN": b'[ "aab", -1.50e-02, true ]',
                       "3.RST": "尾\n".encode(), "4.markdown": b"", "5.txt": b"ab"}
        self.after = {**self.before, "夹/1.MD": b"\xef\xbb\xbfaaa:aaaaaaa\r\n", "2.JsoN": b'[ "aaab", -1.50e-02, true ]'}
        self.sources = {p: digest(v) for p, v in self.before.items()}
        self.outputs = {"candidate/" + p: digest(self.after[p]) for p in ("夹/1.MD", "2.JsoN")}
        self.report = dict(protocol="zhan.text-check.v1", original=digest(self.text.encode()),
                           sources=self.sources.copy(), results={p: digest(v) for p, v in self.after.items()},
                           matches={"夹/1.MD": 3, "2.JsoN": 1})

    def test_exact_report_and_binding(self):
        self.assertEqual(audit(self.text, self.before, self.after), self.report)
        self.assertIsNone(verify(self.text, self.sources, self.outputs, self.report))

    def test_grammar(self):
        for prefix, scope, verb, modifier, left, right in product(
                ("请把", "请将", "把", "将"), ("", "所有文件中的", "全部文件中的"), ("改成", "改为", "替换成", "替换为"),
                ("", "统一", "全部"), ('""', '“”', '「」'), ('""', '“”', '「」')):
            text = f"{prefix}{scope}{left[0]}aa{left[1]}{modifier}{verb}{right[0]}aaa{right[1]}"
            self.assertEqual(audit(text, self.before, self.after)["matches"], self.report["matches"])

    def test_literals_and_code_points(self):
        token = "🍂" * 96
        one(token, "$1 (.*) []", token, "$1 (.*) []")
        one("x$(.*)|/!x", "x../x", "$(.*)|/!", "../")
        one("e\u0301é", "e\u0301a", "é", "a")
        one("aaaaa", "Xa", "aaaa", "X")
        one("aaa", "xxa", "aa", "xx")
        with self.assertRaises(ValueError):
            one("aaa", "axx", "aa", "xx")

    def test_ambiguous_orders_and_disallowed_characters(self):
        valid = '把"aa"改为"aaa"'
        for text in ("不" + valid, "如果需要" + valid, valid + "并翻译", valid + valid,
                     valid + "\n", "\r" + valid, valid + "\u2029", valid + ".", '请\t' + valid,
                     '把“aa「改为"aaa"', '将「aa」改成“aaa」', '把"aa"改成"aa"', '把"aa"换成"aaa"',
                     '把 "aa" 改 为 "aaa"', '把“aa”改为"aaa" 否则不改', b"", None):
            with self.subTest(text=text), self.assertRaises(ValueError):
                audit(text, self.before, self.after)
        for bad in ("", " a", "a\u3000", "a" * 97, 'a"b', "a「b", "a”b", "a\\b", "a\u200db",
                    "a\x00b", "a\rb", "a\tb", "a\u2028b", "a\u2029b", "a\ud800b"):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                audit(f'把“aa”改成“{bad}”', {"x.txt": b"aa"}, {"x.txt": bad.encode(errors="ignore")})

    def test_every_byte_including_unmodified_files(self):
        for path, data in self.after.items():
            for index in range(len(data) + 1):
                changed = data[:index] + b"!" + data[index + 1:]
                with self.subTest(path=path, index=index), self.assertRaises(ValueError):
                    audit(self.text, self.before, {**self.after, path: changed})
        for changed in (self.before, {**self.after, "6.md": b""},
                        {**self.after, "夹/1.MD": b"\xef\xbb\xbfaaa:aaaaaaa\n"},
                        {p.upper(): d for p, d in self.after.items()},
                        {p: d for p, d in self.after.items() if d}):
            with self.assertRaises(ValueError):
                audit(self.text, self.before, changed)

    def test_json_offsets_and_escaped_quotes(self):
        one(r'{"x":["\uD83D\uDE00\"/a\\a","a\nb"]}', r'{"x":["\uD83D\uDE00\"/b\\b","b\nb"]}', path="x.json")
        one('\ufeff"a"', '\ufeff"b"', path="x.JSON")
        one('{"b":"a"}', '{"b":"b"}', path="x.JSON")
        one(r'"\\a"', r'"\\b"', path="x.json")

    def test_json_forbidden_spans(self):
        for old, new, before, after in (
            ("a", "b", '{"a":"a"}', '{"b":"b"}'),
            ("a", "b", r'{"\u0061":"a"}', r'{"\u0061":"b"}'),
            ("a", "b", r'["a","\u0061"]', r'["b","\u0061"]'),
            ("aa", "bb", r'"\u0061aa"', r'"\u0061bb"'),
            ("aa", "bb", r'"a\u0061aa"', r'"a\u0061bb"'),
            ("aa", "bb", r'"\u006aaa"', r'"\u006bba"'),
            ("a", "A", r'"\u00aa"', r'"\u00AA"'),
            ("/", "t", r'"\/"', r'"\t"'),
            ("n", "t", r'"\n"', r'"\t"'),
            ("1", "2", '[1,"1"]', '[2,"2"]'),
            ("true", "null", 'true', 'null'),
            (",", ",  ", '[1,2]', '[1,  2]'),
        ):
            with self.subTest(before=before), self.assertRaises(ValueError):
                one(before, after, old, new, "x.json")

    def test_json_unrelated_edits(self):
        before = r'{"k":"a","p":1,"z":"\u0042"}'
        for after in (r'{"p":1,"k":"b","z":"\u0042"}', r'{"k":"b","p":1.0,"z":"\u0042"}',
                      r'{"k":"b","p":true,"z":"\u0042"}', r'{"k":"b","p":1,"z":"B"}',
                      r'{"k":"b","p":1,"z":"\u0042"} '):
            with self.assertRaises(ValueError):
                one(before, after, path="x.json")

    def test_invalid_even_on_unchanged_files(self):
        for data in (b"\xff", b"[1,]", b"[] {}", b"", b"NaN", b"Infinity", b"-Infinity", b"1e9000",
                     br'{"x":{"q":1,"\u0071":2}}', br'"\udc00"', br'{"\ud800":1}', br'"\x65"',
                     b"[" * 4000 + b"]" * 3999, '"a"'.encode("utf-16")):
            with self.subTest(data=data[:30]), self.assertRaises(ValueError):
                audit(self.text, {**self.before, "z.json": data}, {**self.after, "z.json": data})
        for data in (b"\0", b"x\ry", b"\xf0", bytearray(b"ok"), "text", None):
            with self.assertRaises(ValueError):
                audit(self.text, {**self.before, "z.txt": data}, {**self.after, "z.txt": data})

    def test_path_scope_and_conflicts(self):
        for path in ("../f.md", "/x.txt", "x\\z.md", "x.txt/y", "a//b.txt", "x.md ", "x.txt.",
                     "target/y.md", ".cache/y.txt", "CON.txt", "x.exe", "x/z.json.js", "x\u200b.txt",
                     "a" * 237 + ".txt", "上" * 85 + ".md", "目录／例.md", "x\0.txt", 1):
            with self.subTest(path=path), self.assertRaises(ValueError):
                one("a", "b", path=path)
        for path in ("5.TXT", "5.txt/x.md", "夹/１.md"):
            with self.assertRaises(ValueError):
                audit(self.text, {**self.before, path: b""}, {**self.after, path: b""})

    def test_counts(self):
        text = '把"a"改成"b"'
        for files, changed, per, allowed in ((0, 0, 0, False), (99, 4, 1024, True),
                                             (100, 4, 1024, False), (5, 5, 1, False),
                                             (1, 0, 0, False), (1, 1, 4097, False), (3, 3, 1366, False)):
            before = {f"{i}.md": b"a" * per if i < changed else b"" for i in range(files)}
            after = {f"{i}.md": b"b" * per if i < changed else b"" for i in range(files)}
            if allowed:
                self.assertEqual(sum(audit(text, before, after)["matches"].values()), 4096)
            else:
                with self.assertRaises(ValueError):
                    audit(text, before, after)

    def test_each_tree_has_both_byte_limits(self):
        block = b"." * (2 << 20)
        prefix = block[:-2]
        before = {"1.md": prefix + b"a", "2.txt": block}
        after = {"1.md": prefix + b"bb", "2.txt": block}
        grow, shrink = '将"a"改成"bb"', '将"bb"改成"a"'
        audit(grow, before, after)
        audit(shrink, after, before)
        for left, right in (({**before, "3.md": b"."}, {**after, "3.md": b"."}),
                            ({"1.md": prefix + b".a"}, {"1.md": prefix + b".bb"})):
            with self.assertRaises(ValueError):
                audit(grow, left, right)
            with self.assertRaises(ValueError):
                audit(shrink, right, left)

    def test_offline_binding_exact_fields_and_types(self):
        for field in self.report:
            bad = self.report.copy()
            del bad[field]
            with self.assertRaises(ValueError):
                verify(self.text, self.sources, self.outputs, bad)
        for patch in ({"unknown": 1}, {"protocol": "v2"}, {"sources": None}, {"results": self.sources},
                      {"original": digest(self.text.strip().encode())}, {"matches": {"夹/1.MD": 4}},
                      {"results": {**self.report["results"], "5.txt": digest(b"other")}},
                      {"sources": {**self.sources, "3.RST": digest(b"other")}},
                      {"matches": {**self.report["matches"], "3.RST": 0}}):
            with self.assertRaises(ValueError):
                verify(self.text, self.sources, self.outputs, {**self.report, **patch})
        for count in (True, False, 0, -1, 1.0, "1", None, 4094, 4097):
            bad = deepcopy(self.report)
            bad["matches"]["2.JsoN"] = count
            with self.assertRaises(ValueError):
                verify(self.text, self.sources, self.outputs, bad)

    def test_offline_binding_checks_the_bundle_too(self):
        for outputs in ({}, self.sources, {"candidate/../x.txt": digest(b"")},
                        {**self.outputs, "candidate/2.JsoN": self.sources["2.JsoN"]},
                        {**self.outputs, "candidate/5.txt": self.sources["5.txt"]},
                        {**self.outputs, "candidate/a.txt": digest(b"other")}):
            with self.assertRaises(ValueError):
                verify(self.text, self.sources, outputs, self.report)
        for invalid in ("A" * 64, "h" * 64, "0" * 63, b"0" * 64, None):
            bad = deepcopy(self.report)
            bad["sources"]["5.txt"] = bad["results"]["5.txt"] = invalid
            with self.assertRaises(ValueError):
                verify(self.text, bad["sources"], self.outputs, bad)
            bad = deepcopy(self.report)
            bad["results"]["2.JsoN"] = invalid
            with self.assertRaises(ValueError):
                verify(self.text, self.sources, {**self.outputs, "candidate/2.JsoN": invalid}, bad)
        text = "暂不" + self.text
        with self.assertRaises(ValueError):
            verify(text, self.sources, self.outputs, {**self.report, "original": digest(text.encode())})

    def test_identical_sources_must_have_the_same_outcome(self):
        before = {**self.before, "extra.txt": self.before["夹/1.MD"]}
        after = {**self.after, "extra.txt": self.after["夹/1.MD"]}
        report = audit(self.text, before, after)
        outputs = {**self.outputs, "candidate/extra.txt": digest(after["extra.txt"])}
        verify(self.text, report["sources"], outputs, report)
        report["matches"]["extra.txt"] = 1
        with self.assertRaises(ValueError):
            verify(self.text, report["sources"], outputs, report)
        del report["matches"]["extra.txt"]
        report["results"]["extra.txt"] = report["sources"]["extra.txt"]
        with self.assertRaises(ValueError):
            verify(self.text, report["sources"], self.outputs, report)
