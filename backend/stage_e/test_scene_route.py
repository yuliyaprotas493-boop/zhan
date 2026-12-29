"""Protocol checks, with explicit test fixtures. No model, signature or owner receipt."""
from unittest import TestCase, mock

from . import surface_author as sa, ts_preflight
from .intent_route import by_action
from .local_author import CURRENT_VERSION, propose
from .test_ui_context import PANEL

TEXT = "把「图片集」标题改叫「这些画」，不要改切换按钮"
FILES = {"sheets.tsx": PANEL}


class Connected(TestCase):
    def setUp(self):
        self.enterContext(ts_preflight.inspection_scope())

    def test_only_literal_nondenied_titles_can_fill_a_code(self):
        scenes = sa.options(TEXT, FILES)
        mentions = sa.mentions(TEXT, scenes)
        target, = mentions
        self.assertEqual(mentions[target], "图片集")
        logs = []

        def choose(code, subject="B"):
            def infer(system, prompt, *_):
                logs.append(prompt)
                return dict(operation=code, subject=subject, understanding="给标题改名")
            return by_action(TEXT, "", [], {}, FILES, infer, coded=True, extra=tuple(scenes),
                             mentions=mentions)[0]

        selected = choose("A")
        self.assertIn("A　"+target, logs[-1])
        self.assertEqual(selected["subject"], "图片集")
        self.assertEqual(selected, choose("A",""))
        for code, value in (("B","B"),("A","未出现的名字"),("X","图片集")):
            with self.assertRaises(ValueError):
                choose(code, value)
        self.assertFalse(sa.mentions("不要改图片集标题", scenes))

    def test_editor_sees_the_bound_collection_and_its_source(self):
        scene = next(r for r in sa.options(TEXT, FILES).values() if r["label"]=="图片集")
        _,anchors,visible,context = sa._window(FILES, scene, 1660, connected=True)
        self.assertIn("available.map", context)
        self.assertIn("const available = photos.filter", context)
        self.assertNotIn("const unrelated", context)
        self.assertNotIn("其他业务", context)
        self.assertEqual(anchors["L01"], (1,7))
        self.assertEqual(visible[anchors["L01"]].strip(),"<header><h2>图片集</h2></header>")
        with mock.patch("stage_e.ui_context.expand",side_effect=AssertionError):
            _,_,_,legacy = sa._window(FILES, scene, 1660)
        self.assertNotIn("const available", legacy)

    def test_end_to_end_literal_controller_and_historical_replay(self):
        logs = []
        def infer(system, prompt, schema, limit):
            logs.append((system, prompt, schema, limit))
            keys = schema["properties"].keys()
            if "operation" in keys:
                key, = [r[0] for r in prompt.splitlines() if "调整「图片集」" in r]
                return dict(operation=key,subject="图片集",understanding="更改图片集的标题")
            if "locations" in keys:
                return dict(locations=[dict(line="L01",purpose="保留标题层级，替换文字")],
                            acceptance=["标题显示新文字","标题层级不变"])
            self.assertIn("edits",keys)
            return dict(edits=[dict(line="L01",action="replace",code="<header><h2>这些画</h2></header>")])
        original = FILES.copy()
        wish = "把图片集标题改叫这些画"
        current = propose(wish,FILES,infer,version=32)
        self.assertIn("const available",logs[-1][1])
        self.assertEqual(len(logs),3)
        self.assertEqual(FILES,original)
        self.assertEqual(len(current["edits"]),1)
        self.assertEqual(current["preflight"],"clean")
        self.assertIn("这些画",current["edits"][0]["new"])
        with mock.patch("stage_e.ui_context.expand",side_effect=AssertionError), \
                mock.patch("stage_e.scene_match.match",side_effect=AssertionError):
            old = propose(wish,FILES,infer,version=31)
        self.assertEqual(current["edits"],old["edits"])
        self.assertNotIn("const available",logs[-1][1])

    def test_new_protocol_never_infers_when_unknown(self):
        infer = mock.Mock()
        for unsupported in (0, True, CURRENT_VERSION+1, str(CURRENT_VERSION)):
            with self.assertRaisesRegex(ValueError,"未知的提案协议"):
                propose(TEXT,FILES,infer,version=unsupported)
        infer.assert_not_called()
