"""Local syntax fixtures only. No model, live project, or user code execution."""
import unittest
from unittest.mock import patch

from . import action_map as actions
from .source_map import _cost


_SHELF = {
    "0.css": ".unused {}",
    "ui/Card.tsx": """export default function Card({ board: model }) {
  return <>
    <button
      aria-label="调出图册"
      onClick={() => model.choose('photos')}
      onContextMenu={() => model.choose('info')}
    ><span>图库</span></button>
    {model.panel === 'photos' ? <div>图片</div> : null}
    {model.panel === 'info' && <div>详情</div>}
  </>
}""",
    "Index.tsx": """import Trigger from './ui/Card';
import {useGallery as useData} from './data';
export function Dashboard() {
  const state = useData();
  const board = {...state, extra: true};
  return <Trigger board={board} />;
}""",
    "data/index.ts": """export function useGallery() {
  const [current, update] = useState('none');
  useEffect(() => {
    const reset = (event: KeyboardEvent) => {
      if (event.code !== 'KeyQ') return;
      update('none');
    };
    window.addEventListener('keyup', reset);
    return () => window.removeEventListener('keyup', reset);
  }, []);
  return {panel: current, choose: update};
}""",
    "Other.jsx": """function Other() {
  const [current, update] = useState('none');
  return <div onKeyDown={e => { if (e.key === 'F1') update('none'); }}>
    {current === 'photos' && <span>别的图库</span>}
  </div>;
}""",
}


class ActionMap(unittest.TestCase):
    def test_named_and_default_imports_hook_aliases_and_spread(self):
        rows = actions.locate(_SHELF, "用快捷键离开“调出图册”以后")
        self.assertEqual([(r["kind"], r["first"], r["last"]) for r in rows], [
            ("action", 3, 7), ("key", 3, 10), ("region", 8, 8), ("prop", 6, 6),
            ("prop", 5, 5), ("hook", 4, 4), ("state", 2, 2)])
        self.assertIn("model.choose(\"photos\")", rows[0]["evidence"])
        self.assertEqual(rows[1]["evidence"], 'keyup KeyQ → update("none")')
        self.assertEqual(rows[2]["component"], "Card")
        self.assertEqual(rows[5]["evidence"], "state.choose ← useData().choose")
        text = actions.render(_SHELF, rows)
        self.assertNotIn("F1", text)
        self.assertNotIn("详情", text)
        self.assertIn("5:3|    <button", text)
        self.assertIn("2:6|  return <Trigger board={board} />;", text)
        self.assertEqual(rows, actions.locate(dict(reversed(_SHELF.items())), "图库"))
        self.assertEqual(rows, actions.locate(_SHELF, "调出图册", budget=_cost(text)))
        self.assertLess(_cost(actions.render(_SHELF, actions.locate(
            _SHELF, "调出图册", budget=_cost(text)-1))), _cost(text))

    def test_overridden_member_does_not_inherit_state_link(self):
        files = dict(_SHELF)
        files["Index.tsx"] = files["Index.tsx"].replace("extra: true", "choose: () => 0")
        rows = actions.locate(files, "调出图册")
        self.assertTrue(rows)
        self.assertFalse(any(row["kind"] in {"key", "state", "region"} for row in rows))

    def test_ordinary_link_nested_label_boolean_and_switch(self):
        files = {"cards.jsx": """export const Page = () => {
  const [expanded, change] = React.useState(false);
  const flip = React.useCallback(() => change(old => !old), []);
  function key(e) {
    switch(e.key) {case 'F6': change(false); break;}
  }
  return <>
    <a onClick={flip}><span>评级</span>{'标准'}</a>
    {expanded && <div onKeyDown={key}>说明</div>}
  </>
}"""}
        rows = actions.locate(files, "评级标准")
        self.assertEqual({r["kind"] for r in rows}, {"action", "region", "state", "key", "handler"})
        self.assertTrue(any("onKeyDown F6" in r["evidence"] for r in rows))
        text = actions.render(files, rows)
        self.assertEqual(text.count("const flip ="), 1)
        self.assertIn("function key", text)

    def test_inline_component_callback_and_linked_keyboard(self):
        files = {"ui.js": """const caption = '选择格式';
export const Pick = props =>
  <span role="button" onClick={props.start}>{caption}</span>;
""", "print.jsx": """import {Pick} from './ui.js';
function Print() {
  const [show, setShow] = useState(false);
  return <section onKeyUp={e => { if (e.key === 'End') setShow(false); }}>
    <Pick start={() => setShow(true)} />
    {show && <div>格式</div>}
  </section>
}"""}
        rows = actions.locate(files, "把选择格式改一下")
        self.assertEqual(rows[0]["component"], "Pick")
        self.assertIn("onClick → props.start", rows[0]["evidence"])
        self.assertEqual({r["kind"] for r in rows}, {"action", "prop", "region", "state", "key"})
        text = actions.render(files, rows)
        self.assertIn("e.key === 'End'", text)
        self.assertIn("setShow(true)", text)
        self.assertEqual(text.count("1:5|"), 1)

    def test_distinct_actions_and_no_unrelated_matches(self):
        files = {"a.jsx": """import {x} from 'never-resolve';
throw Error("never run");
function Shelf() {
  // <button onClick={x}>存档</button>
  return <>
    <div hidden><button onClick={x}>存档</button></div>
    <button aria-hidden="true">存档</button>
    <button onClick={x}>存档</button>
    <input type="submit" value="打印" onClick={x}/>
  </>
}
function Second(){return <div role="link">存档</div>}
"""}
        rows = actions.locate(files, "存档")
        self.assertEqual([(r["component"], r["first"]) for r in rows], [("Shelf", 8), ("Second", 12)])
        self.assertEqual(actions.locate(files, "打印")[0]["first"], 9)
        self.assertEqual(actions.locate(files, "没有相关入口"), [])
        self.assertEqual(actions.locate(files, "打印", budget=1), [])

    def test_limits_and_missing_tool(self):
        action = "function A(){return <button>取消</button>}"
        with patch.object(actions.tool, "_node", return_value=None) as node:
            for bad in [{}, {"../file.tsx": action}, {str(i): "" for i in range(100)},
                        {"a.tsx": action, "z.txt": " " * (4*1024*1024)}, {"a.js": None}]:
                self.assertEqual(actions.locate(bad, "取消"), [])
            node.assert_not_called()
            self.assertEqual(actions.locate({"a.tsx": action}, "取消"), [])
            node.assert_called_once()
