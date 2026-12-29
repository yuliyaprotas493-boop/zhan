"""Protocol fixtures for the constrained editor. These are not inference or acceptance evidence."""
from unittest import TestCase
from unittest.mock import Mock

from . import surface_author as scene, ts_preflight
from .local_author import RepeatedBehavior, propose
from .test_surface_map import CATALOG, ENTRY, POPOVER

_SOURCE = {"catalog.jsx": CATALOG, "entry.tsx": ENTRY, "shelf.tsx": POPOVER}
_TEXT = "把到期借阅的标题改得简短一点"
_PICK = {"understanding":"标题显示到期借阅", "subject":"到期借阅"}
_DESIGN = dict(locations=[dict(line="L01",purpose="保留二级标题并缩短名称")],
               acceptance=["标题简短", "借阅记录不变"])


def edits(code, line="L01"):
    return dict(edits=[dict(line=line,action="replace",code=code)])


_CHANGED = edits("<h2>到期借阅</h2>")


class SurfaceAuthor(TestCase):
    def setUp(self):
        self.enterContext(ts_preflight.inspection_scope())

    def author(self, *steps, wish=_TEXT, **kwargs):
        def infer(system, prompt, schema, limit):
            self.requests.append((prompt,schema))
            step = steps[len(self.requests)-1]
            if step is _PICK:
                code, = [r[0] for r in prompt.split("\n") if "调整「到期借阅记录」" in r]
                self.assertIn(code, schema["properties"]["operation"]["enum"])
                self.assertIn("多行撰写" if "textarea" in CATALOG else "单行填写", prompt)
                return dict(step,operation=code)
            if isinstance(step,Exception):
                raise step
            return step
        self.requests = []
        return propose(wish, _SOURCE, infer, version=30, **kwargs)

    def test_visible_heading_selected_even_with_other_inputs(self):
        result = self.author(_PICK,_DESIGN,_CHANGED)
        self.assertEqual(len(self.requests),3)
        self.assertEqual(result["selection"]["action"]["component"], "Stacks")
        self.assertEqual(result["edits"],[dict(path="catalog.jsx", old="    <h2>到期借阅记录</h2>\n", new="    <h2>到期借阅</h2>\n")])
        self.assertNotIn("throw Error",self.requests[1][0])
        self.assertNotIn("电子借书证",self.requests[1][0])
        self.assertEqual(self.requests[2][1]["properties"]["edits"]["items"]["properties"]["line"]["enum"],["L01"])

    def test_closed_scope_and_one_checkable_correction(self):
        for bad in (edits("<h2>{madeUp}</h2>"),edits("<h2>短标题</h2>", "L02"),edits("<h2>短标题")):
            self.assertEqual(self.author(_PICK,_DESIGN,bad,_CHANGED)["preflight"],"clean")
            self.assertIn("上次修改未通过",self.requests[-1][0])
            self.assertEqual(len(self.requests),4)
        with self.assertRaises(ValueError):
            self.author(_PICK,_DESIGN,bad,bad)
        self.assertEqual(len(self.requests),4)

    def test_no_retry_on_indeterminate_dispatch_or_repeated_action(self):
        for error in (RuntimeError("outcome unknown"),ValueError("dispatch failed")):
            with self.assertRaises(type(error)):
                self.author(_PICK,_DESIGN,error)
            self.assertEqual(len(self.requests),3)
        prior = self.author(_PICK,_DESIGN,_CHANGED)
        with self.assertRaises(RepeatedBehavior):
            self.author(_PICK,_DESIGN,_CHANGED,feedback="标题仍有歧义",previous=prior)
        self.assertEqual(len(self.requests),3)

    def test_exact_action_also_uses_guarded_editor(self):
        result = self.author(dict(understanding="按钮只保留借书证三个字",operation="C"),
                             dict(_DESIGN,locations=[dict(line="L01",purpose="保留按钮回调，缩短名字")]),
                             edits("return <button onClick={activate}>借书证</button>;"),
                             wish="把出示电子借书证这个按钮的名字缩减成借书证。")
        self.assertEqual(result["edits"][0]["path"],"entry.tsx")
        self.assertIn("activate", result["edits"][0]["new"])

    def test_ambiguous_surface_not_resolved_by_sort_order(self):
        f = {"first.jsx":CATALOG, "later.jsx":CATALOG.replace("Stacks","Inbox")}
        self.assertEqual(scene.options(_TEXT,f),{})
        infer = Mock()
        with self.assertRaises(ValueError):
            propose("改一下出示电子借书证", {"a.jsx":ENTRY, "b.jsx":ENTRY}, infer, version=30)
        infer.assert_not_called()
