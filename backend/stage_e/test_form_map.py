"""Offline parser contract. Never evaluate source or any emitted expression."""
from contextlib import chdir
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase, mock

from batch2_protocol import digest
from . import ts_preflight
from .form_map import forms


MODES = """export function Shelf({info, waiting, bank}) {
  const {phase} = info;
  const [word, setWord] = useState("");
  const titles = {add: "收进书架", change: "修改书名", done: "结束"};
  const title = titles[phase];
  const hint = {add: "一本书名", change: "新名字", done: ""}[phase];
  const invalid = (!["done"].includes(phase) && !word.trim()) ||
    (phase === "change" && word === bank.current) ||
    (phase === "done" && send(word)) ||
    (phase === "add" && bank.names.includes(word.trim()));
  return <form>
    <h2>{title}</h2>
    {info.phase === "done" && <input placeholder="其他字段" value={word}/>}
    {phase !== "done" && <textarea aria-label={hint} placeholder={hint} value={word}/>}
    <div>
      <button disabled={waiting}>取消</button>
      <button disabled={waiting || invalid}>{waiting ? "请稍等" : title}</button>
    </div>
  </form>;
}"""

SINGLE = """export const Notice = ({message, pending}) => (
  <section>
    <label>寄语<input value={message} aria-label="内容"/></label>
    <button disabled={pending || !message.trim() || message.length > 50}>寄出</button>
  </section>
)"""


class FormTests(TestCase):
    def test_branch_and_field_are_bound_to_displayed_mode(self):
        files = {"ui/form.tsx": MODES, "other.js": "const ok = '收进书架';"}
        match, = forms(files, "收进书架")
        self.assertEqual(match, dict(path="ui/form.tsx", component="Shelf", label="收进书架", line=17,
            fieldHints=["一本书名"], guards=[
                dict(kind="empty", evidence='!["done"].includes(phase) && !word.trim()',
                     condition='phase === "add" && !waiting && typeof word === "string" && !word.trim()'),
                dict(kind="duplicate", evidence='phase === "add" && bank.names.includes(word.trim())',
                     condition='phase === "add" && !waiting && typeof word === "string" && !!word.trim() && invalid')]))
        self.assertEqual(digest([match]), digest(forms(dict(reversed(files.items())), "收进书架")))
        other, = forms(files, "修改书名")
        self.assertEqual(other["line"], match["line"])
        self.assertEqual(other["fieldHints"], ["新名字"])
        self.assertEqual([x["kind"] for x in other["guards"]], ["empty", "unchanged"])
        self.assertTrue(all('phase === "change"' in x["condition"] for x in other["guards"]))
        self.assertEqual(forms(files, "结束"), [])
        self.assertEqual(forms(files, "取消"), [])
        self.assertEqual(forms(files, "请稍等"), [])

    def test_static_single_instance_and_original_syntax_contract(self):
        files = {"panel.jsx": SINGLE.replace("\n", "\r\n")}
        item, = forms(files, "寄出")
        self.assertEqual((item["component"], item["line"], item["fieldHints"]), ("Notice", 4, ["内容", "寄语"]))
        self.assertEqual([g["kind"] for g in item["guards"]], ["empty", "length"])
        self.assertEqual(item["guards"][1]["condition"],
                         '!pending && typeof message === "string" && !!message.trim() && message.length > 50')
        line = files["panel.jsx"].splitlines()[item["line"]-1]
        for guard in item["guards"]:
            hint = "    {" + guard["condition"] + " && <span>提示</span>}\r\n"
            after = files["panel.jsx"].replace(line, hint + line)
            self.assertEqual(ts_preflight.check({"panel.jsx": after})["status"], "clean")
        self.assertEqual(ts_preflight.check({"panel.jsx": "}"})["diagnostics"][0]["code"], "TS1128")

    def test_no_side_effects_no_cross_component_or_invisible_inputs(self):
        for before, after in (
            ("pending ||", "pending++ ||"), ("pending ||", "notify() ||"),
            ("message.trim()", "message.trim(user())"), ("message.trim()", "message.transform()"),
            ("value={message}", "value={somethingElse}"), ("<input", '<input type="hidden"'),
            ("<input", "<input {...other}"), ("<button", "<button {...options}"),
            ("<button", '<button form="other"'), ("<button", '<button disabled={false}'),
            ("<section>", "<section>{pending && <button>寄出</button>}"),
            ("    <button", "    <i/> <button"), ("<button", "<button hidden"),
            ("<label>寄语", "{pending && <label>寄语"),
        ):
            with self.subTest(after=after):
                source = SINGLE.replace(before, after)
                if after.startswith("{pending"):
                    source = source.replace("</label>", "</label>}")
                self.assertEqual(forms({"f.jsx": source}, "寄出"), [])
        for foreign in ('function Other({message}) {return <input value={message}/>}',
                        'function Other({message}) {return <div>寄出</div>}'):
            self.assertEqual(forms({"f.tsx": SINGLE.replace("value={message}", "") + "\n" + foreign}, "寄出"), [])
        self.assertEqual(forms({"a.tsx": SINGLE, "b.jsx": SINGLE}, "寄出"), [])
        self.assertEqual(forms({"f.tsx": MODES.replace("修改书名", "收进书架")}, "收进书架"), [])
        self.assertEqual(forms({"f.tsx": MODES.replace('phase === "add"', 'phase === "change"')
                                .replace('!["done"]', '!["done","add"]')}, "收进书架"), [])

    def test_tool_isolation_and_limits(self):
        with TemporaryDirectory() as tmp:
            marker = Path(tmp)/"executed"
            effect = f'require("fs").writeFileSync("{marker}", "bad");'
            (Path(tmp)/"addon.cjs").write_text(effect)
            with chdir(tmp), mock.patch.dict(os.environ, {"NODE_OPTIONS": "--require=" + str(Path(tmp)/"addon.cjs")}):
                files = {"f.jsx": 'import "./addon.cjs";\n' + effect + "\n" + SINGLE}
                self.assertTrue(forms(files, "寄出"))
            self.assertFalse(marker.exists())
        self.assertEqual(forms({"f.tsx": SINGLE + "\n}"}, "寄出"), [])
        files = {f"{i}.tsx": SINGLE for i in range(5)}
        with mock.patch.object(ts_preflight.subprocess, "run", side_effect=AssertionError("not a candidate")):
            for data in (files, {"panel.md": SINGLE}, {"../panel.jsx": SINGLE}, {"bad.tsx": None},
                         {"large.tsx": SINGLE + "a" * (4*1024*1024)}):
                self.assertEqual(forms(data, "寄出"), [])
            with mock.patch.object(ts_preflight, "_node", return_value=None):
                self.assertEqual(forms({"panel.jsx": SINGLE}, "寄出"), [])
