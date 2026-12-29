"""Local protocol examples. These fixtures exercise construction, never an approval."""
from unittest import TestCase
from unittest.mock import Mock, patch

from . import button_author as button
from .local_author import propose
from .test_form_map import MODES, SINGLE


class ButtonTests(TestCase):
    def setUp(self):
        self.files = {"letters/Panel.tsx": SINGLE, "library/Form.tsx": MODES}
        self.wish = "明明填了书名，为何“收进书架”按不下去？"
        self.intent = dict(operation=button._EXPLAIN, understanding="在按钮旁说明禁用原因。")
        self.design = dict(locations=button._FILLED, rationale="只解释非空时的限制。",
                           acceptance=["重复有说明。", "换成新书后说明消失。"])

    def test_render_is_scoped_preserves_submission_and_does_not_repeat_rule(self):
        message = '已经有了这本书，请选"另一本"。'
        infer = Mock(side_effect=[self.intent, self.design, dict(edits=dict(r2=message))])
        comparison = Mock(side_effect=AssertionError("not a comparable operation"))
        result = propose(self.wish, self.files, infer, version=19, compare=comparison)
        self.assertEqual(infer.call_count,3)
        self.assertEqual(result["preflight"], "clean")
        self.assertEqual(result["selection"]["button"], dict(path="library/Form.tsx",line=17))
        edit, = result["edits"]
        self.assertEqual(edit["path"],"library/Form.tsx")
        self.assertTrue(edit["new"].endswith(edit["old"]))
        self.assertIn('phase === "add" && !waiting && typeof word === "string" && !!word.trim() && invalid',edit["new"])
        self.assertNotIn(".includes",edit["new"])
        self.assertIn(r'\"另一本\"',edit["new"])
        self.assertEqual(edit["new"].count('role="status"'),1)
        self.assertEqual(edit["new"].count("disabled="),1)
        reference = Mock(side_effect=[self.intent,self.design,dict(edits=dict(r2=message))])
        with self.assertRaisesRegex(ValueError, "没有差异"):
            propose(self.wish,self.files,reference,version=19,feedback="原说明不清楚。",previous=result)

    def test_different_form_quotes_and_crlf(self):
        for caption in ("«寄出»", "「寄出」", "'寄出'", "‘寄出’", '"寄出"'):
            with self.subTest(caption=caption):
                self.assertEqual(button.locate("为何点不了"+caption,self.files)["component"], "Notice")
        infer = Mock(side_effect=[self.intent,dict(self.design,locations=button._ALL),
                                  dict(edits=dict(r1="请写一句话。",r2="请缩短内容。"))])
        src = SINGLE.replace("\n","\r\n")
        result = propose("请说明为什么「寄出」没有亮。", {"ui/X.tsx":src}, infer, version=19)
        new = result["edits"][0]["new"]
        self.assertEqual(new.count('role="status"'),2)
        self.assertIn('message.length > 50',new)
        self.assertNotIn("\n",new.replace("\r\n",""))

    def test_no_invented_location_or_active_content(self):
        hit = button.locate(self.wish,self.files)
        for answer in [dict(r1="写字"),dict(r2="中文\n第二行"),dict(r2="中文 <a>"),dict(r2="{内容}"),
                       dict(r2="文字"*25),dict(r2="非文本",r3="额外的条件"),['中文']]:
            infer = Mock(side_effect=[self.intent,self.design,dict(edits=answer)])
            with self.assertRaises(ValueError):
                button.plan(self.wish,self.files,infer,"",hit,None)
        infer = Mock(return_value=dict(self.intent,operation="其他需求"))
        with self.assertRaisesRegex(ValueError, "未确定"):
            propose("给“收进书架”换个颜色", self.files, infer, version=19)
        self.assertEqual(infer.call_count,1)
        infer = Mock(side_effect=RuntimeError("outcome unknown"))
        with self.assertRaisesRegex(RuntimeError,"outcome unknown"):
            button.plan(self.wish,self.files,infer,"",hit,None)
        self.assertEqual(infer.call_count,1)

    def test_unquoted_nonexistent_ambiguous_and_prior_version(self):
        for text in ('我填了内容', '“收进书架”和“寄出”', '“别的操作”', '「收进书架”'):
            self.assertIsNone(button.locate(text, self.files))
        self.assertIsNone(button.locate(self.wish,{**self.files,"more.tsx":MODES}))
        with patch.object(button,"locate",side_effect=AssertionError("new behavior")):
            with patch("stage_e.guided_author.plan",return_value="old") as route:
                self.assertEqual(propose(self.wish,self.files,None,version=18),"old")
                route.assert_called_once()
