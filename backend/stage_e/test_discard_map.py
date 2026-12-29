"""No sample code runs. The frozen snapshot is read from local git only."""
from io import BytesIO
from pathlib import Path
import subprocess
import tarfile
from unittest import TestCase, mock

from . import discard_map, ts_preflight


PROJECT = '''import * as R from "react";
throw new Error("project code must not run");
export function Hall({book}) {
  const [pane, show] = R.useState(null);
  return <section>
    <button onClick={() => show({route: {tab: "shelf"}, copy: book.code})}>调整架位</button>
    <button onClick={() => show({route: {tab: "title"}})}>编辑书名</button>
    {pane && <Tray page={pane} finish={() => show(null)} />}
  </section>;
}
const Tray = ({page, finish: back}) => {
  const [code, send] = R.useState(page.copy ?? "");
  const [fragile, flag] = R.useState(false);
  return <form>
    {page.route.tab === "title" && <textarea />}
    <input value={code} onChange={ev => send(ev.currentTarget.value)} />
    <input type="checkbox" checked={fragile} onChange={ev => flag(ev.target.checked)} />
    <button type="button" onClick={back}>退出</button>
  </form>;
};'''
WISH = "调整架位时点退出要问我"


def locate(text, wish=WISH):
    return discard_map.targets({"rack.jsx": text}, wish)


class DiscardTests(TestCase):
    def test_archive_and_already_protected(self):
        folder = "src/stage-e-genui/v9"
        path = folder + "/DiscussionSheet.tsx"
        root = Path(__file__).resolve().parents[2]
        raw = subprocess.check_output(["git", "archive", "87f4447", folder], cwd=root)
        with tarfile.open(fileobj=BytesIO(raw)) as archive:
            files = {m.name: archive.extractfile(m).read().decode() for m in archive if m.isfile()}
        self.assertEqual(len(files), 36)
        wish = "我补材料时写到一半手滑点了取消，刚写的就全没了，能不能先问问我是不是真的要放弃？"
        row, = discard_map.targets(files, wish)
        self.assertEqual(row, dict(path=path, component="Editor", action="取消", opener="补材料",
                                   guard='kind === "evidence"', callback="close", line=166,
                                   dirty='option !== (edit.option ?? note.options[0] ?? "") || '
                                         'position !== "support" || source !== "" || text !== ""'))
        files[path] = subprocess.check_output(["git", "show", "52fface:" + path], cwd=root, text=True)
        self.assertEqual(discard_map.targets(files, wish), [])

    def test_nested_mode_and_field_scope(self):
        row, = locate(PROJECT.replace("\n", "\r\n"))
        self.assertEqual(row, dict(path="rack.jsx", component="Tray", action="退出", opener="调整架位",
                                   guard='page.route.tab === "shelf"', callback="back", line=18,
                                   dirty='code !== (page.copy ?? "") || fragile !== false'))
        for wish in ("点退出先问我", "调整架位", "编辑书名时退出先问我"):
            self.assertEqual(locate(PROJECT, wish), [])
        self.assertEqual(discard_map.targets({"a.jsx": PROJECT, "b.jsx": PROJECT}, WISH), [])

    def test_uncertain_or_already_guarded(self):
        for before, after in (
            ("onClick={back}", 'onClick={() => confirm("OK") && back()}'),
            ("onClick={back}", "disabled={fragile} onClick={back}"),
            ("finish={() => show(null)}", 'finish={() => confirm("OK") && show(null)}'),
            ("show(null)", "save(null)"),
            ("page.copy ??", "compute() ??"),
            ("page.copy ??", '(save(), page.copy) ??'),
            ("page.route.tab", "unknown.tab"),
            ("<form>", "<form onClickCapture={intercept}>"),
            ("<form>", "<form><textarea />"),
            ('tab: "title"', 'tab: "shelf"'),
            ("<section>", "<section hidden>"),
            ("编辑书名", "调整架位"),
            ("send(ev", "flag(ev"),
            ('"react"', '"other"'),
            ("const Tray", "const window = {}; const Tray"),
            ("type=\"button\"", "type=\"submit\""),
        ):
            with self.subTest(before=before, after=after):
                self.assertIn(before, PROJECT)
                self.assertEqual(locate(PROJECT.replace(before, after)), [])

    def test_bounds_and_shared_inspection(self):
        with mock.patch.object(subprocess, "run", wraps=subprocess.run) as run, ts_preflight.inspection_scope():
            self.assertEqual(locate(PROJECT + " " * 4194304), [])
            self.assertEqual(locate(PROJECT, "x" * 121), [])
            self.assertEqual(discard_map.targets({"../rack.jsx": PROJECT}, WISH), [])
            self.assertFalse(run.called)
            self.assertTrue(locate(PROJECT))
            self.assertTrue(locate(PROJECT))
            self.assertEqual(run.call_count, 1)
            self.assertNotIn(b"rack.jsx", run.call_args.kwargs["input"])
