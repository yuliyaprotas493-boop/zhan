"""Source-only form checks. Exercise the editor directly; no model, project or signature."""
import re
from unittest import TestCase
from unittest.mock import Mock

from . import bound_author as local
from .edit_context import pack, related
from .guided_author import _write
from .intent_route import by_action, route
from .interaction_map import controls
from .line_author import _apply


def source(code, path="Panel.tsx"):
    paths, files = {1: path}, {path: code}
    return paths, files, controls(paths, files)


def field(code):
    paths, files, (row,) = source(code)
    return local.field(row, paths, files, {"end": (1, row.last)})


def panel(control):
    return '<form onSubmit={save}>\n' + control + '\n<button type="submit">保存</button>\n</form>'


class LocalButtons(TestCase):
    def test_project_specific_edits_leave_submit_and_original_checks_intact(self):
        for path, label, tag, value, setter, operation, caption in (
            ("news/Story.tsx", "导语", "textarea", "post.memo", "post.setMemo", "trim()", "去掉首尾空白"),
            ("stock/Product.jsx", "货架号", 'input type="text"', "rack", "setRack", "toUpperCase()", "转成大写"),
        ):
            with self.subTest(path=path):
                original = f'''function Edit() {{
  return <form onSubmit={{send}}>
    <{tag} aria-label="{label}" value={{{value}}}
      ref={{editor}} disabled={{busy}} onChange={{e => {setter}(e.currentTarget.value)}} />
    <button type="submit" disabled={{!{value} || busy}}>发送</button>
  </form>;
}}
'''
                paths, files, (row,) = source(original, path)
                code, anchors, visible = pack(paths, files, *related(paths, files, row, label), 2000)
                form = local.field(row, paths, files, anchors)
                expression = value + "." + operation
                self.assertIn(expression, form.expressions)
                select = Mock(return_value=dict(edits=dict(value=expression, label=caption)))
                answer = _write(select, label, dict(locations=local.MODE, rationale="只处理本栏文字。"),
                                {local.MODE: [form.location]}, code, row, anchors, visible,
                                version=16, paths=paths, files=files)
                edit, = _apply(answer, files, paths, anchors, visible)
                self.assertEqual(edit["path"], path)
                actual = original.replace(edit["old"], edit["new"])
                added = (f'      <button type="button" disabled={{busy || !{value}}} '
                         f'onClick={{() => {{ {setter}({expression}); editor.current?.focus(); }}}}>'
                         f'{caption}</button>\n')
                self.assertEqual(actual, original.replace('    <button type="submit"', added+'    <button type="submit"'))

    def test_clear_needs_local_proof_and_no_unlisted_operation(self):
        code = panel('<input value={rack} onChange={e => setRack(e.target.value)} />')
        plain = field(code)
        self.assertNotIn('""', plain.expressions)
        reset = field('function Shelf() { const reset = () => setRack(""); return ' + code + '; }')
        self.assertIn('""', reset.expressions)
        for expression in ('""', 'other.trim()', 'send()'):
            select = Mock(return_value=dict(edits=dict(value=expression, label="整理")))
            self.assertRaises(ValueError, local.compose, select, "", plain)

    def test_binding_owner_and_anchor_must_agree(self):
        control = '<textarea value={a.notes} onChange={e => a.setNotes(e.target.value)} />'
        paths, files, (row,) = source(panel(control))
        self.assertIsNone(local.field(row, paths, files, {"other": (2, row.last)}))
        self.assertIsNone(field(control))
        for wrong in ('readOnly', 'disabled={busy || loading}', '{...common}'):
            self.assertIsNone(field(panel(control.replace('value=', wrong + ' value='))))
        for wrong in ('b.setNotes', 'a.setTitle'):
            self.assertIsNone(field(panel(control.replace('a.setNotes', wrong))))
        different = {"Panel.tsx": panel(control.replace('a.notes', 'a.title'))}
        self.assertIsNone(local.field(row, paths, different, {"end": (1, row.last)}))

    def test_stale_site_or_older_protocol_does_not_offer_the_button(self):
        paths, files, (row,) = source(panel('<input value={key} onChange={e => setKey(e.target.value)} />'))
        code, anchors, visible = pack(paths, files, *related(paths, files, row, "编号"), 2000)
        form = local.field(row, paths, files, anchors)
        design = dict(locations=local.MODE, rationale="只整理编号。")
        infer = Mock(side_effect=AssertionError("unavailable operation"))
        for version, location in ((14, form.location), (16, "elsewhere")):
            with self.assertRaises(ValueError):
                _write(infer, "", design, {local.MODE: [location]}, code, row,
                       anchors, visible, version=version, paths=paths, files=files)
        infer.assert_not_called()

    def test_indistinguishable_controls_are_not_selected_by_position(self):
        paths, files, rows = source('<input aria-label="编号" value={code} />\n' * 2)
        infer = Mock(side_effect=AssertionError("ambiguous choices"))
        self.assertEqual(route("调整编号", "", rows, paths, files, infer, surfaces=2)["entry"], 0)
        infer.assert_not_called()


class SourceAgreement(TestCase):
    def test_original_case_restriction_cannot_be_bypassed_by_a_button(self):
        item = field(panel('<input value={name} onChange={e => { '
                           'if (/^[a-z]+$/.test(e.target.value)) setName(e.target.value); }} />'))
        if item:
            self.assertNotIn("name.toUpperCase()", item.expressions)

    def test_blur_is_not_the_change_event(self):
        self.assertIsNone(field(panel('<input value={name} onChange={e => setPreview(e.target.value.trim())} '
                                      'onBlur={e => setName(e.target.value)} />')))

    def test_another_component_does_not_prove_a_reset(self):
        code = '''const First = () => {
  const [name, setName] = useState("");
  const reset = () => setName("");
  return <button onClick={reset}>重填</button>;
};
const Second = () => {
  const [name, setName] = useState("必填");
  return <form>
    <input required value={name} onChange={e => setName(e.target.value)} />
  </form>;
};'''
        item = field(code)
        if item:
            self.assertNotIn('""', item.expressions)

    def test_caption_numbers_match_after_grouping_equivalent_rows(self):
        paths, files, rows = source('<input aria-label="编号" value={code} />\n' * 2
                                    + '<input aria-label="书名" value={title} />')
        inspect = Mock(side_effect=StopIteration)
        with self.assertRaises(StopIteration):
            route("去掉书名前后的空格", "", rows, paths, files, inspect, surfaces=2)
        _, prompt, schema, _ = inspect.call_args.args
        choices = schema["properties"]["entry"]["enum"]
        title, = [item for item in choices if "书名" in item]
        for ref in re.findall(r"书名（(#\d+)）", prompt):
            self.assertTrue(title.endswith(ref), (title, ref))

    def test_accessible_search_control_stays_a_search_action(self):
        paths, files, rows = source('<input role="searchbox" aria-label="书名" value={query} />\n'
                                    '<textarea aria-label="摘录" value={memo} />')
        inspect = Mock(side_effect=StopIteration)
        with self.assertRaises(StopIteration):
            by_action("根据书名找以前的摘录", "", rows, paths, files, inspect, independent=True, surfaces=2)
        props = inspect.call_args.args[2]["properties"]
        groups = (props.get("operation") or props["entry"])["enum"]
        self.assertTrue(any("检索" in s for s in groups), groups)
