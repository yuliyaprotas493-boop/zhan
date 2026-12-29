import copy
import unittest

from .local_author import propose


def edit(old="甲", new="好", file=1):
    return dict(file=file, old=old, new=new)


def result(*edits):
    return dict(understanding="修改显示文字", acceptance=["页面出现指定文案"],
                rationale="原有显示不够清楚", edits=list(edits))


class LocalProposalTests(unittest.TestCase):
    def test_material_and_feedback_bound_to_one_call(self):
        files = {"标题.txt": "标题\r\n说明\r\n页脚", "附注.txt": "备注"}
        before = copy.deepcopy(files)
        calls = []

        def infer(system, user, schema, limit):
            self.assertIn("标题.txt", user)
            self.assertIn("改好说明", user)
            self.assertIn("请保留第一行", user)
            self.assertIn("1:2|说明", user)
            self.assertLessEqual(limit, 768)
            self.assertFalse(schema["additionalProperties"])
            calls.append(user)
            return result(edit("页脚", "结尾"), edit("说明\n", "详见\n下文\n"), edit("备注", "", 2))

        out = propose("改好说明", files, infer, feedback="请保留第一行")
        self.assertEqual(1, len(calls))
        self.assertEqual(files, before)
        self.assertEqual(out["edits"], [
            dict(path="标题.txt", old="说明\r\n", new="详见\r\n下文\r\n"),
            dict(path="标题.txt", old="页脚", new="结尾"),
            dict(path="附注.txt", old="备注", new="")])
        self.assertEqual(set(out), {"understanding", "acceptance", "rationale", "edits"})

    def test_three_calls_select_file_location_and_local_change(self):
        files = {f"notes/{i:02}.txt": f"无关材料{i}" for i in range(1, 99)}
        files["z.py"] = "".join(f"note_{i} = {i}\n" for i in range(999)) + "units = '英寸'\n"
        calls = []

        def infer(system, user, schema, limit):
            calls.append(schema["required"])
            self.assertLessEqual(limit, 768)
            self.assertIn("改用厘米", user)
            if len(calls) == 1:
                self.assertIn("99 z.py", user)
                return dict(files=[99], terms=["units"])
            self.assertNotIn("无关材料", user)
            self.assertIn("99:1000|units", user)
            if len(calls) == 2:
                return dict(locations=[dict(file=99, line=1000)])
            self.assertIn("99:999|note_998", user)
            return result(edit("units = '英寸'", "units = '厘米'", 99))

        out = propose("改用厘米", files, infer)
        self.assertEqual(len(calls), 3)
        self.assertEqual(out["edits"], [dict(path="z.py", old="units = '英寸'", new="units = '厘米'")])

    def test_reject_non_unique_old_overlap_unknown_or_unchanged(self):
        for item in [result(), result(edit("丙")), result(edit("")), result(edit("未知")),
                     result(edit(file=2)), result(edit(True)), result(edit(new="甲")),
                     result(edit("甲\n乙"), edit("乙")), result(edit(new="\x00")),
                     result(edit(new="父"), edit(new="乙")), result(dict(edit(), path="extra"))]:
            with self.subTest(item=item), self.assertRaises(ValueError):
                propose("改名", {"a": "甲\n乙\n丙\n丙\n"}, lambda *_: item)

    def test_only_visible_lines_usable(self):
        files = {"a": "".join(f"行{i}\n" for i in range(1, 2001))}
        for line in (1, 2001):
            messages = iter([dict(locations=[dict(file=1, line=line)]), result(edit("行900\n"))])
            with self.assertRaises(ValueError):
                propose("替换一行", files, lambda *_: next(messages))

    def test_model_errors_are_terminal(self):
        calls = []

        def broken(*args):
            calls.append(True)
            raise TimeoutError("private")

        with self.assertRaises(ValueError) as err:
            propose("改名", {"a": "条目"}, broken)
        self.assertNotIn("private", str(err.exception))
        self.assertEqual([True], calls)
        for bad in [None, [], {}, dict(result(edit()), approved=True),
                    dict(result(edit()), acceptance=[]), dict(result(edit()), rationale="ok"),
                    dict(result(edit()), acceptance=["目标"] * 6)]:
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                propose("改名", {"a": "条目"}, lambda *_: bad)

    def test_refuses_invalid_inputs_before_inference(self):
        calls = []
        for bad in [{}, {str(i): "a" for i in range(100)}, {"../a": "a"}, {"a": b"ab"},
                    {".owner": "a"}, {"a": "私\x00"}, {"a": ""}]:
            with self.subTest(files=len(bad)), self.assertRaises(ValueError):
                propose("改名", bad, lambda *_: calls.append(True))
        self.assertEqual(calls, [])

    def test_invalid_selection_never_gets_source(self):
        for ids in [[1, 2, 3, 4, 5], [0], [True], [1, 1]]:
            prompts = []

            def infer(system, user, schema, limit):
                prompts.append(user)
                return dict(files=ids, terms=["单位"])

            with self.subTest(ids=ids), self.assertRaises(ValueError):
                propose("单位", {str(i): "只许查看选中的正文" for i in range(5)}, infer)
            self.assertEqual(len(prompts), 1)
            self.assertNotIn("只许查看选中的正文", prompts[0])

    def test_no_guessing_ambiguous_or_unbounded_text(self):
        for text, old in [("aaaa", "aaa"), ("甲\r\n乙\n", "甲"),
                          ("甲\r乙", "甲"), ("甲\n" * 100_001, "甲"),
                          ("甲" * 65536, "甲")]:
            with self.subTest(size=len(text)), self.assertRaises(ValueError):
                propose("修改", {"a": text}, lambda *_: result(edit(old)))

    def test_adjacent_unique_fragments_and_multi_file(self):
        files = {"a": "甲乙丙", "b": "末尾"}
        data = result(edit("乙", "报"), edit("末尾", "收尾", 2), edit("甲", "简"))
        self.assertEqual(propose("调整措辞", files, lambda *_: data)["edits"],
                         [dict(path="a", old="甲", new="简"), dict(path="a", old="乙", new="报"),
                          dict(path="b", old="末尾", new="收尾")])
