"""Exercise parsing and the choice contract without running a model."""
from unittest import TestCase
from unittest.mock import Mock

from .interaction_map import controls
from .intent_route import route


class IntentRouting(TestCase):
    def choose(self, code, wish, infer, feedback=""):
        files = {"demo.tsx": code}
        paths = {7: "demo.tsx"}
        return route(wish, feedback, controls(paths, files), paths, files, infer)

    def test_same_noun_distinct_actions(self):
        code = """
          function Archive() {
            return <input type="search" aria-label="账单" value={m.keywords} />
          }
          function Compose() {
            return <textarea placeholder="账单" value={memo} maxLength={240} />
          }"""
        seen = []

        def pick(system, user, schema, limit):
            self.assertIn("Archive keywords", user)
            self.assertIn("Compose memo maxLength=240", user)
            self.assertLessEqual(limit, 144)
            seen.append(user)
            options = schema["properties"]["entry"]["enum"]
            self.assertIn("检索", options[0])
            self.assertIn("多行", options[1])
            return dict(understanding="撰写一份账单", subject="账单", entry=options[1])

        output = self.choose(code, "我要写一份账单", pick)
        self.assertEqual(output, dict(understanding="撰写一份账单", subject="账单", entry=2))
        self.assertEqual(len(seen), 1)

    def test_multiple_source_attributes_and_visible_binding(self):
        code = """
            <div id="caption">目的地</div>
            <label htmlFor="from">出发地</label>
            <input type="hidden" aria-label="隐藏字段" /><input id="from" value={a} /><input aria-labelledby="caption" value={b} />
            <input type="text" role="searchbox" value={m.asset} aria-label="资产"/>
            <textarea placeholder="建议" value={m.note} />
            {[...m.note].length > 380 && showMessage()}
        """
        def pick(system, user, schema, limit):
            self.assertNotIn("隐藏字段", user)
            self.assertIn("length>380", user)
            options = schema["properties"]["entry"]["enum"]
            self.assertIn("出发地", options[0])
            self.assertIn("目的地", options[1])
            self.assertIn("检索", options[2])
            return dict(understanding="查看已有的资产", subject="资产", entry=options[2])

        self.assertEqual(self.choose(code, "我要查资产", pick)["entry"], 3)

    def test_declined_or_subject_not_grounded(self):
        code = '<input aria-label="姓名" value={name} />'
        for subject, selection in [("工单", -1), ("新名称", 0), ("", 0), ("？", 0)]:
            def pick(system, user, schema, limit):
                return dict(understanding="待确认", subject=subject,
                            entry=schema["properties"]["entry"]["enum"][selection])
            self.assertEqual(self.choose(code, "工单？", pick, "新名称")["entry"], 0)

    def test_no_control_or_indistinguishable(self):
        infer = Mock()
        for code in ["", "<input type='password' value={secret} />",
                     '<textarea placeholder="说明" />' * 2]:
            self.assertEqual(self.choose(code, "说明", infer)["entry"], 0)
        infer.assert_not_called()

    def test_no_retry_or_out_of_scope_selection(self):
        code = '<select aria-label="语言" value={lang}></select>'
        infer = Mock(side_effect=TimeoutError())
        with self.assertRaises(TimeoutError):
            self.choose(code, "请选择语言", infer)
        infer.assert_called_once()
        for entry in [True, 100, "没有此项"]:
            with self.assertRaises(ValueError):
                self.choose(code, "语言", lambda *_:dict(entry=entry, subject="语言", understanding="切换语言"))
