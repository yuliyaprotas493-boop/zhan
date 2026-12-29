"""Offline source retrieval tests. Public historical cases are regression only."""
from io import BytesIO
from pathlib import Path
import subprocess
import tarfile
from unittest import TestCase, mock

from . import action_map, surface_map, ts_preflight


ROOT = Path(__file__).resolve().parents[2]
CATALOG = '''import {useState} from "react";
throw Error("never run a supplied project");
export function Stacks({rows}) {
  const [query, revise] = useState("");
  const message = "操作流水";
  // <h1>设备运维</h1>
  const example = "<h1>仓房钥匙</h1>";
  return <article>
    <section hidden><h1>仓库钥匙</h1></section>
    <h2>到期借阅记录</h2>
    <input placeholder="查找借阅人姓名" value={query} onChange={e => revise(e.target.value)} />
    {rows.map(row => <li key={row.id}>{row.title}</li>)}
  </article>;
}'''
POPOVER = '''import {useState} from "react";
import {Launcher} from "./entry";
export function Shelf() {
  const [visible, show] = useState(false);
  const launch = () => show(true);
  return <section>
    <Launcher activate={launch} />
    {visible && <aside>...</aside>}
  </section>;
}'''
ENTRY = '''export function Launcher({activate}) {
  return <button onClick={activate}>出示电子借书证</button>;
}'''


def snapshot(ref):
    raw = subprocess.check_output(["git", "archive", ref, "src/stage-e-genui/v9"], cwd=ROOT)
    with tarfile.open(fileobj=BytesIO(raw)) as archive:
        return {m.name: archive.extractfile(m).read().decode() for m in archive if m.isfile()}


class SurfaceTests(TestCase):
    def test_partial_captions_and_imported_handler(self):
        files = {"catalog.jsx": CATALOG, "shelf.tsx": POPOVER, "entry.tsx": ENTRY}
        with ts_preflight.inspection_scope():
            for request, component, kind, expected in [
                ("到期借阅列表按时间排", "Stacks", "text", {"list"}),
                ("输入借阅人时想用拼音", "Stacks", "field", {"state"}),
                ("借书证希望放大一点", "Launcher", "action", {"handler", "prop", "state", "region"}),
            ]:
                rows = surface_map.locate(files, request)
                self.assertEqual(rows, surface_map.locate(dict(reversed(files.items())), request))
                self.assertEqual(rows[:1], surface_map.locate(files, request, limit=1))
                first = rows[0]
                self.assertEqual((component,kind), (first["component"],first["kind"]))
                self.assertTrue(expected <= {r["kind"] for r in first["related"]})
                self.assertIn(first["label"], action_map.render(files, [first, *first["related"]]))
            for noise in ("操作流水", "设备运维", "仓房钥匙", "仓库钥匙", "输入", "查航班"):
                self.assertEqual(surface_map.locate(files, noise), [])

    def test_repeated_action_does_not_imply_a_unique_target(self):
        source = """function Window() {
  return <section>
    <button onClick={first}>归还设备</button>
    <button onClick={second}>归还设备</button>
  </section>;
}"""
        rows = surface_map.locate({"window.jsx": source}, "归还设备之前提示我")
        self.assertEqual([r["first"] for r in rows], [3,4])
        self.assertEqual([r["related"] for r in rows], [[],[]])

    def test_no_guess_from_bad_inputs(self):
        with mock.patch.object(subprocess, "run") as run:
            for files, wish in [({}, "到期"), ({"a.jsx": 1}, "到期"), ({"../a.tsx": CATALOG}, "到期"),
                                ({"a.tsx": " " * 4194305}, "到期"), ({"a.tsx": CATALOG}, "查" * 4097)]:
                self.assertEqual(surface_map.locate(files,wish), [])
            self.assertEqual(surface_map.locate({"a.tsx":CATALOG},"借阅",limit=6), [])
            run.assert_not_called()
        self.assertEqual(surface_map.locate({"x.tsx": CATALOG+"<bad"}, "借阅"), [])

    def test_public_snapshots(self):
        checks = {
            3: ("WishComposer","field","form"),
            4: ("Editor","text","guard"),
            5: ("DiscussionPage","entry","field"),
            6: ("WishList","action","list"),
            7: ("ShellChrome","action","key"),
            8: ("DiscussionPage","entry","action"),
        }
        for ref, numbers in (("e2aab1b",range(3,8)), ("87f4447",[8])):
            files = snapshot(ref)
            with ts_preflight.inspection_scope():
                for i in numbers:
                    wish = (ROOT / f"docs/batch3/round22-audit/blind{i}/wish.txt").read_text()
                    rows = surface_map.locate(files,wish)
                    self.assertEqual(rows, surface_map.locate(dict(reversed(files.items())),wish))
                    self.assertTrue(1 <= len(rows) <= 5)
                    component,kind,related = checks[i]
                    self.assertEqual((rows[0]["component"],rows[0]["kind"]),(component,kind))
                    self.assertIn(related, {r["kind"] for r in rows[0]["related"]})
                    for row in rows:
                        self.assertLessEqual(len(row["related"]),6)
                        for hint in [row,*row["related"]]:
                            self.assertTrue(1 <= hint["first"] <= hint["last"] <= len(files[hint["path"]].splitlines()))
                            self.assertLess(hint["last"] - hint["first"],30)
