"""Static source inspection only. The sample project is never executed."""
from pathlib import Path
import subprocess
from unittest import TestCase, mock

from . import edit_transition


SAMPLE = '''import {useState as slot} from "react";
export function Cabinet({card}) {
  const [popup, swap] = slot(null);
  return <section>
    <h2>{card.shelf}</h2>
    <button type="button" onClick={() => swap({screen: "file"})}>调整架位</button>
    {popup && <aside><Tray page={popup} item={card} /></aside>}
  </section>;
}
const Tray = ({item, page}) => {
  const {screen: step} = page;
  const [code, send] = slot(step === "file" ? item.shelf : "");
  return <div>
    {step === "search" && <textarea />}
    <span>📚</span>{step === "file" && <input type="text" aria-label="架位" value={code}
      onChange={ev => send(ev.currentTarget.value)} />}
  </div>;
};'''


class TransitionTests(TestCase):
    def test_frozen_opener_factory_and_shared_field(self):
        path = "src/stage-e-genui/v9/DiscussionSheet.tsx"
        ref = "e2aab1b61b35e998fdecc1a1045a086510700450"
        source = subprocess.check_output(["git", "show", ref + ":" + path],
                                         cwd=Path(__file__).resolve().parents[2], text=True)
        row, = edit_transition.targets({path: source}, "修改想法")
        line = next(s for s in source.splitlines() if "<textarea" in s)
        self.assertEqual(row, dict(path=path, component="Editor", tag="textarea",
                                   line=source.splitlines().index(line) + 1, column=line.index("<textarea") + 1,
                                   binding="text", mode='kind === "revise"', label="修改想法",
                                   fieldHints=["我现在想做的是…"], seed="original"))
        for caption in ("撤回讨论", "补材料", "按新方向考虑"):
            self.assertEqual(edit_transition.targets({path: source}, caption), [])
        self.assertEqual(edit_transition.targets({path: source.replace("onClick={onClick}", "onClick={close}")},
                                                  "修改想法"), [])

    def test_renamed_bindings_crlf_and_code_points(self):
        path = "storage/rack.jsx"
        row, = edit_transition.targets({path: SAMPLE.replace("\n", "\r\n")}, "调整架位")
        self.assertEqual(SAMPLE.splitlines()[row["line"] - 1][row["column"] - 1:][:6], "<input")
        self.assertEqual((row["component"], row["mode"], row["binding"], row["fieldHints"], row["seed"]),
                         ("Tray", 'step === "file"', "code", ["架位"], "original"))
        for text in (SAMPLE.replace("item.shelf", '""'), SAMPLE.replace("card.shelf", "card.other")):
            other, = edit_transition.targets({path: text}, "调整架位")
            self.assertEqual(other["seed"], "unknown")

    def test_namespace_import_scalar_mode_and_static_label(self):
        code = (SAMPLE.replace("{useState as slot}", "* as View").replace("slot(", "View.useState(")
                .replace('{screen: "file"}', '"file"').replace("{item, page}", "{item, page: step}")
                .replace("const {screen: step} = page;", "")
                .replace('<input type="text"', '<label>编号<input type="text"')
                .replace("ev.currentTarget.value)} />", "ev.currentTarget.value)} /></label>"))
        row, = edit_transition.targets({"rack.tsx": code}, "调整架位")
        self.assertEqual(row["fieldHints"], ["架位", "编号"])
        self.assertEqual(row["mode"], 'step === "file"')

    def test_reject_uncertain_or_noneditable_targets(self):
        for before, after in (
            ('screen: "file"', 'screen: current'), ('screen: "file"', 'screen: "search"'),
            ('popup &&', 'other &&'), ('popup &&', 'popup && ready &&'),
            ('page={popup}', 'page={card}'), ('<aside>', '<aside hidden>'),
            ('<button ', '<button disabled '), ('<button ', '<button {...rest} '),
            ('<div>', '<div><input/>'), ('step === "search"', 'undecided'),
            ('step === "search"', 'step === "file"'), ('step === "file" &&', 'canEdit() &&'),
            ('<input ', '<input ref={field} '), ('<input ', '<input autoFocus '),
            ('<input ', '<input style={look} '), ('<input ', '<input maxLength={advance()} '),
            ('<input ', '<input readOnly '), ('<input ', '<input {...options} '),
            ('type="text"', 'type="password"'), ('value={code}', 'defaultValue={code}'),
            ('step === "file" ?', 'prepare() ?'), ('ev.currentTarget.value', 'convert(ev.currentTarget.value)'),
            ('send(ev.currentTarget.value)', '{ send(ev.currentTarget.value); save(); }'),
            ('swap({screen: "file"})', '{ log(); swap({screen: "file"}); }'),
            ('from "react"', 'from "./store"'), ('<aside>', '<aside><Tray page={popup} item={card} />'),
            ('<h2>', '<button>调整架位</button><h2>'),
        ):
            with self.subTest(after=after):
                self.assertIn(before, SAMPLE)
                self.assertEqual(edit_transition.targets({"rack.tsx": SAMPLE.replace(before, after)}, "调整架位"), [])
        self.assertEqual(edit_transition.targets({"a.jsx": SAMPLE, "b.jsx": SAMPLE}, "调整架位"), [])

    def test_unavailable_and_invalid_inputs(self):
        for files in ({}, {"../x.tsx": SAMPLE}, {"lib.js": 1}, {"lib.tsx": SAMPLE + "}"}, {"x.js": ""}):
            self.assertEqual(edit_transition.targets(files, "调整架位"), [])
        with mock.patch.object(edit_transition.tool, "_node", return_value=None):
            self.assertEqual(edit_transition.targets({"lib.tsx": SAMPLE}, "调整架位"), [])
