import unittest

from .local_author import _cost
from .source_map import compact_map


class SourceMapTests(unittest.TestCase):
    def test_cross_file_labels_and_binding(self):
        files = {
            "app/views/list.tsx": """
                import { useCounter } from "../state"
                import { Row } from "./row";
                export function Inventory() {
                  return <input placeholder="输入数量" value={form.itemCount} />
                }
            """,
            "app/views/row.tsx": 'export function Row() { return <button>减一</button> }',
            "app/state/index.ts": """
                export function useCounter() {}
                const [itemCount, change] = useState<number>(0)
                const ref = useRef<HTMLElement>(null)
            """,
            "not.selected": '<input placeholder="无关文本" />',
        }
        paths = {9: "app/state/index.ts", 5: "app/views/row.tsx", 1: "app/views/list.tsx"}
        text = compact_map(paths, files, 500)
        first, second, third = text.splitlines()
        self.assertIn("1 list.tsx →9,5", first)
        self.assertIn("〈输入数量〉", first)
        self.assertIn("Inventory", first)
        self.assertIn("itemCount", first)
        self.assertIn("5 row.tsx", second)
        self.assertIn("〈减一〉", second)
        self.assertIn("itemCount", third)
        self.assertIn("useCounter", third)
        self.assertNotIn("HTMLElement", text)
        self.assertNotIn("无关文本", text)
        self.assertTrue(text.endswith("\n"))
        self.assertEqual(text, compact_map(dict(reversed(paths.items())), files, 500))

    def test_large_project_under_budget(self):
        paths = {i: "root/" + "a" * 80 + f"{i:02}" + "b" * 100 + ".ts" for i in range(1, 100)}
        files = {p: "export const aVeryLongRepeatedIdentifier = 3;\n" * 10 for p in paths.values()}
        text = compact_map(paths, files, 1700)
        self.assertLessEqual(_cost(text), 1700)
        self.assertEqual([int(row.split()[0]) for row in text.splitlines()], list(paths))
        self.assertEqual(len(set(row.split()[1] for row in text.splitlines())), len(paths))
        self.assertEqual(text.count("aVeryLongRepeatedIdentifier"), 1)

    def test_repeated_names_and_relative_imports(self):
        files = {"x/main.py": "from .parts import read\ndef main(): pass",
                 "x/parts.py": "def read(): pass",
                 "y/main.py": "from external import run\nclass Worker: pass"}
        out = compact_map(dict(enumerate(files, 1)), files, 120)
        self.assertIn("1 x/main.py →2", out)
        self.assertIn("2 parts.py read", out)
        self.assertIn("3 y/main.py Worker", out)

    def test_small_budgets_and_unicode(self):
        files = {"路由/页签.tsx": '<button aria-label="继续 📖">开始</button>',
                 "文档.md": "# 开始 📖\n## 怎么做", "界面.css": ".planet { color: black }"}
        paths = dict(enumerate(files, 1))
        for budget in range(23, 170):
            with self.subTest(budget=budget):
                text = compact_map(paths, files, budget)
                self.assertLessEqual(_cost(text), budget)
                self.assertEqual(len(text.splitlines()), 3)
        self.assertIn("planet", text)
        self.assertIn("继续 📖", text)
        with self.assertRaises(ValueError):
            compact_map(paths, files, 2)
        self.assertEqual(compact_map({}, {}, 0), "")


class LinkedCaptions(unittest.TestCase):
    def setUp(self):
        from . import ts_preflight, surface_author
        self.enterContext(ts_preflight.inspection_scope())
        self.files = {
            "views/outer.tsx": """import { Shipping as Detail } from "../parts";
export function Orders() {
  const [opened, toggle] = useState(false);
  return <section>
    <button onClick={() => toggle(true)}>查看配送</button>
    {opened && <Detail close={toggle} />}
  </section>;
}""",
            "parts/index.tsx": """export function Shipping({close}) {
  const [location, change] = useState("");
  const extra = 123;
  return <aside>
    <input placeholder="收货地址" value={location} onChange={e => change(e.target.value)} />
    <button onClick={() => close(false)}>返回订单</button>
    <div hidden><button>修改订单</button></div>
  </aside>;
}""",
            "other.jsx": """export function Unrelated() {
  return <button>退款申请</button>;
}""",
        }
        self.wish = "点击「查看配送」时聚焦「收货地址」"
        self.scene, = [r for r in surface_author.options(self.wish, self.files).values() if r["label"] == "查看配送"]

    def test_import_alias_and_local_state(self):
        from . import action_map, edit_spans, surface_author
        from .source_map import connect
        from copy import deepcopy
        before = deepcopy(self.scene)
        updated = connect(self.files, self.scene, self.wish)
        self.assertEqual(before, self.scene)
        self.assertEqual(updated, connect(dict(reversed(self.files.items())), self.scene, self.wish))
        extra = updated["related"][len(before["related"]):]
        self.assertEqual([(r["component"], r["first"]) for r in extra], [("Shipping", 5), ("Shipping", 2)])
        self.assertLessEqual(_cost(action_map.render(self.files, extra)), 360)
        spans = edit_spans.read(self.files)
        for budget in (160, 600, 1660):
            def window(scene):
                return surface_author._window(self.files, scene, budget, connected=True, spans=spans)
            _, old, visible, code = window(before)
            _, new, shown, context = window(updated)
            self.assertTrue(old.items() <= new.items())
            self.assertTrue(visible.items() <= shown.items())
            self.assertTrue(context.startswith(code))
            if budget == 1660:
                self.assertNotIn("收货地址", code)
                self.assertIn("收货地址", context)
                self.assertNotIn("返回订单", context)
                self.assertNotIn("const extra", context)

    def test_ambiguous_hidden_unlinked_and_denied(self):
        from .source_map import connect
        for wish in ("修改「查看配送」，别动「收货地址」", "把「查看配送」改成「收货地址」",
                     "「查看配送」与「退款申请」", "「查看配送」与「修改订单」",
                     "「查看配送」「收货地址」「返回订单」", "「查看配送」"):
            self.assertIs(connect(self.files, self.scene, wish), self.scene, wish)
        duplicate = {**self.files, "extra.jsx": "function Also() { return <button>收货地址</button>; }"}
        self.assertIs(connect(duplicate, self.scene, self.wish), self.scene)
        invalid = {**self.files, "../outside.tsx": ""}
        self.assertIs(connect(invalid, self.scene, self.wish), self.scene)
        missing = {k:v for k,v in self.files.items() if k != "parts/index.tsx"}
        self.assertIs(connect(missing, self.scene, self.wish), self.scene)
        wrong = dict(self.scene, component="Unrelated")
        self.assertIs(connect(self.files, wrong, self.wish), wrong)
