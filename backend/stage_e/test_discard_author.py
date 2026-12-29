"""Scripted protocol inputs only. Behavioral sign-off is external to the author."""
from unittest import TestCase, mock

from . import discard_map, ts_preflight
from .test_discard_map import PROJECT, WISH
from .local_author import propose, RepeatedBehavior


class DiscardAuthor(TestCase):
    def build(self, code="A", text=PROJECT, **kw):
        def infer(system,user,schema,limit):
            self.assertEqual(schema["required"],["understanding","operation"])
            self.assertEqual(schema["properties"]["operation"]["enum"],list("ABCX"))
            self.assertIn("调整架位",user)
            self.assertIn("退出",user)
            return dict(understanding="退出前问我是否放弃修改",operation=code)
        return propose(WISH,{"rack.jsx":text}, infer,version=28,**kw)

    def test_only_the_original_callback_can_close(self):
        with ts_preflight.inspection_scope():
            row = self.build()
            edit, = row["edits"]
            self.assertEqual(edit["path"],"rack.jsx")
            self.assertIn("onClick={back}", edit["old"])
            value=edit["new"]
            self.assertIn('(page.route.tab === "shelf") && (code !== (page.copy ?? "") || fragile !== false)',value)
            self.assertEqual(value.count("window.confirm("),1)
            self.assertLess(value.index("return;"),value.index("back();"))
            self.assertNotIn("send(",value)
            self.assertEqual(row["preflight"],"clean")
            self.assertEqual(row["selection"]["discard"]["line"],18)
            with self.assertRaises(RepeatedBehavior):
                self.build(previous=row,feedback="修改后还要再检查")
            for code in ["B","C","X","D"]:
                with self.assertRaises(ValueError):
                    self.build(code)

    def test_does_not_broaden_scope_or_change_line_endings(self):
        edit,=self.build(text=PROJECT.replace("\n","\r\n"))["edits"]
        self.assertNotIn("\n",edit["new"].replace("\r\n",""))
        self.assertEqual(edit["new"].count("window.confirm("),1)
        guarded=PROJECT.replace(edit["old"].replace("\r",""),edit["new"].replace("\r",""))
        self.assertEqual(discard_map.targets({"rack.jsx":guarded},WISH),[])

    def test_replay_is_versioned(self):
        with mock.patch.object(discard_map,"targets",side_effect=AssertionError), \
             mock.patch("stage_e.action_author.plan",return_value={"legacy":1}):
            self.assertEqual(propose(WISH,{"rack.jsx":PROJECT},None,version=27),{"legacy":1})
