"""Static counting-site checks. No inference, project execution or reviewer credentials."""
from pathlib import Path
import subprocess
from unittest import TestCase, mock

from . import ts_preflight as tool
from .group_summary import compose, inventory


SHELF = """export function Shelves({books}) {
  const bins = [["借出", books.filter(b => b.loan)], ["在架", books.filter(b => !b.loan)]];
  return <main>{bins.map(([title, volumes]) =>
    <section key={title}>
      <h3>{title}</h3>
      <ul>{volumes.map(b => <li key={b.id}>{b.name}</li>)}</ul>
    </section>)}</main>;
}"""


class GroupSummary(TestCase):
    def test_original(self):
        root = Path(__file__).resolve().parents[2]
        base = "87f44477a7b50bc913c79439b01b572b52e7801b"
        paths = subprocess.check_output(["git", "ls-tree", "-r", "--name-only", base,
                                         "src/stage-e-genui/v9"], cwd=root, text=True).splitlines()
        files = {p: subprocess.check_output(["git", "show", base + ":" + p], cwd=root, text=True)
                 for p in paths}
        with tool.inspection_scope(), mock.patch.object(tool.subprocess, "run", wraps=tool.subprocess.run) as run:
            site, = inventory(files)
            edit, = compose(files, site)
            self.assertEqual(run.call_count, 1)
        self.assertEqual((site["component"], site["expression"], site["guard"]), ("WishList", "rows", "!recent"))
        self.assertIn("还在考虑", site["label"])
        self.assertNotIn("最近的想法", site["label"])
        self.assertIn("{!recent && <span>（{rows.length}）</span>}", edit["new"])
        path = edit["path"]
        source = files[path]
        self.assertEqual(source.count(edit["old"]), 1)
        result = {path: source.replace(edit["old"], edit["new"])}
        self.assertEqual(tool.check(result)["status"], "clean")
        self.assertEqual(inventory(result), [])

    def test_filtered_binding(self):
        text = SHELF.replace("volumes]) =>", "volumes]) => { const shown = volumes.filter(canRead); return (") \
            .replace("volumes.map", "shown.map").replace("</section>)", "</section>); })")
        files = {"library.jsx": text}
        with tool.inspection_scope():
            site, = inventory(files)
            edit, = compose(files, site)
            self.assertEqual(site["label"], "借出、在架")
            self.assertEqual(edit["new"], "<h3>{title}<span>（{shown.length}）</span></h3>")
            with self.assertRaises(ValueError):
                compose(files, dict(site, expression="volumes"))
            with self.assertRaises(ValueError):
                compose({"library.jsx": "\n" + text}, site)

    def test_refuse_ambiguous_hidden_or_unrelated(self):
        cases = [
            ("volumes.map", "books.map"),
            ("volumes.map", "volumes.filter(canRead).map"),
            ("volumes.map", "permitted && volumes.map"),
            ("b => <li", "b => b.allowed && <li"),
            ("<ul>", "<ul hidden>"),
            ("<main>", '<main aria-hidden="true">'),
            ("<li key", "<li style={style} key"),
            ("<li key", '<li className={b.secret ? "hidden" : ""} key'),
            ("<li key", "<li {...props} key"),
            ("{b.name}", "<span hidden>{b.name}</span>"),
            ("{b.name}", "{allowed && b.name}"),
            ("{title}</h3>", "{title} ({volumes.length})</h3>"),
            ("<h3>", "<h4>{title}</h4><h3>"),
            ("<ul>", "<aside>{books.map(b => <p>{b.name}</p>)}</aside><ul>"),
            ("{title}</h3>", "{other}</h3>"),
        ]
        inputs = {f"case{i}.jsx": SHELF.replace("Shelves", f"Shelf{i}").replace(a, b)
                  for i, (a, b) in enumerate(cases)}
        # A valid control proves that one syntax error did not suppress the whole batch.
        inputs["good.jsx"] = SHELF
        site, = inventory(inputs)
        self.assertEqual(site["path"], "good.jsx")
        with mock.patch.object(tool, "_node", return_value=None):
            self.assertEqual(inventory({"good.jsx": SHELF}), [])
