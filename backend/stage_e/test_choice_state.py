"""Static fixtures only. Never execute supplied JSX or write a project file."""
from io import BytesIO
from pathlib import Path
import subprocess
import tarfile
from unittest import TestCase, mock

from . import ts_preflight
from .choice_state import compose, inventory


SAMPLE = '''import * as R from "react";
const sizes = ["small", "large"];
export const Locker = () => {
  const [size, choose] = R.useState("small");
  const [other, change] = R.useState("small");
  return <section>
    <h3>储物格尺寸</h3>
    {sizes.map(option =>
      <button type="button" key={option} onClick={() => choose(option)}
        className={option === size ? "picked" : ""}>{option}</button>)}
  </section>;
};'''


class ChoiceTests(TestCase):
    def test_scalar_reverse_order_crlf(self):
        files = {"rack.jsx": SAMPLE.replace("\n","\r\n")}
        with ts_preflight.inspection_scope(), mock.patch.object(subprocess,"run",wraps=subprocess.run) as run:
            row, = inventory(files)
            self.assertEqual(row,dict(component="Locker",path="rack.jsx",label="储物格尺寸",
                                      expression="option === size",options=["small","large"],first=9,last=10,column=7))
            edit, = compose(files,row)
            self.assertEqual(edit["new"], edit["old"].replace("<button", "<button aria-pressed={option === size}"))
            self.assertIn("\r\n",edit["new"])
            with self.assertRaises(ValueError):
                compose(files,dict(row,expression="perform()"))
            self.assertEqual(run.call_count,1)
            self.assertNotIn(b"rack.jsx",run.call_args.kwargs["input"])

    def test_ambiguity_existing_states_and_unsafe_updates(self):
        for old,new in (
            ("choose(option)", "change(option)"),
            ("choose(option)", 'choose("large")'),
            ("choose(option)", "{ choose(option); send() }"),
            ("option === size", "option === lookup()"),
            ("option === size", "option !== size"),
            ("option === size", "option === other"),
            ('"picked"','""'),
            ('"picked" : ""','"off" : "picked"'),
            ('"large"', '"small"'),
            ('<button ', '<button aria-pressed={false} '),
            ('<button ', '<button aria-current="true" '),
            ('<button ', '<button role="radio" '),
            ('<button ', '<button {...extra} '),
            ('<button ', '<button disabled '),
            ('<section>', '<section hidden>'),
            ('return <section>', 'return false && <section>'),
            ('<h3>', '<h3 aria-hidden="true">'),
            ('<h3>', '<h3>other</h3><h3>'),
            ('"react"', '"other"'),
            ('return <section>', 'sizes.pop(); return <section>'),
        ):
            with self.subTest(new=new):
                self.assertIn(old,SAMPLE)
                self.assertEqual(inventory({"x.jsx":SAMPLE.replace(old,new)}),[])
        self.assertEqual(inventory({"x.jsx":SAMPLE,"y.jsx":SAMPLE}),[])
        with self.assertRaises(ValueError):
            compose({"x.jsx":SAMPLE.replace("choose(option)", "change(option)")},inventory({"x.jsx":SAMPLE})[0])

    def test_original_full_snapshot_and_cross_file_links(self):
        root = Path(__file__).resolve().parents[2]
        raw = subprocess.check_output(["git","archive","87f4447","src/stage-e-genui/v9"],cwd=root)
        with tarfile.open(fileobj=BytesIO(raw)) as t:
            files = {m.name:t.extractfile(m).read().decode() for m in t if m.isfile()}
        self.assertEqual(len(files),36)
        with ts_preflight.inspection_scope():
            rows = inventory(files)
            self.assertEqual([r["label"] for r in rows],["主题","密度"])
            row = rows[0]
            self.assertEqual(row["options"],["浅色","深色","暖纸"])
            self.assertEqual(row["expression"],"m.prefs.theme === val")
            edit, = compose(dict(reversed(files.items())),row)
            path = edit["path"]
            changed = files[path].replace(edit["old"],edit["new"])
            self.assertEqual(changed.replace(" aria-pressed={m.prefs.theme === val}","",1),files[path])
            self.assertEqual(ts_preflight.check({path:changed})["status"],"clean")
            self.assertEqual(inventory({**files,path:changed}),rows[1:])
            self.assertEqual(inventory({path:files[path]}),[])
            wrong = files[path].replace("...p, theme: val","...p, density: val")
            self.assertEqual(inventory({**files,path:wrong}),rows[1:])

    def test_unavailable_or_out_of_bounds(self):
        with mock.patch.object(subprocess,"run") as run:
            for fs in ({"../x.jsx":SAMPLE},{"x.tsx":"数"*1398102},{}, {"x.tsx":3}):
                self.assertEqual(inventory(fs),[])
            with mock.patch.object(ts_preflight,"_node",return_value=None):
                self.assertEqual(inventory({"x.tsx":SAMPLE}),[])
            run.assert_not_called()
