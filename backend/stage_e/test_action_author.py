"""Data-only protocol tests. No inference, host or signer."""
import unittest
from unittest.mock import patch

from . import action_author as author, action_focus, action_map, ts_preflight
from .local_author import propose, RepeatedBehavior

_APP = """import { useRef, useEffect, useState } from "react";
export function Garage() {
  const [view, choose] = useState<string>("park");
  useEffect(() => {
    function onKey(e: KeyboardEvent) {
      if (e.key !== "F4") return;
      if (view !== "park") {
        choose("park");
      }
    }
    window.addEventListener("keyup", onKey);
    return () => window.removeEventListener("keyup", onKey);
  }, [view]);
  return <>
    <button
      aria-label="检查胎压"
      onClick={() => { choose("tyres"); }}
    >出发</button>
    {view === "tyres" ? <aside>轮胎</aside> : null}
  </>;
}
"""
_FILES = {"shop.tsx": _APP}
_WISH = "从“检查胎压”进去按 F4 退出时，还想接着用刚才的按钮。"


def _intent(op=author._RESTORE):
    return dict(operation=op, understanding="关闭后可以继续使用原来的按钮")


def _answers(end=author._BACK):
    return iter([_intent(), dict(locations=author._SAME, rationale="保留原有快捷键顺序",
                                acceptance=["按键关闭后回到按钮","其他入口不影响焦点"]), dict(edits=end)])


def _plan(answers=None, files=None, *, version=24, **options):
    items = _answers() if answers is None else answers
    def infer(system, prompt, schema, limit):
        row = next(items)
        if set(row) != set(schema["required"]):
            raise AssertionError(schema["required"])
        if version>=25:
            if "operation" in row:
                assert schema["required"] == ["understanding","operation"]
            for field in schema["properties"].values():
                assert all(option in prompt for option in field.get("enum",[]))
        return row
    return propose(_WISH, files or _FILES, infer, version=version, **options)


class ActionProposal(unittest.TestCase):
    def test_strict_source_cardinality_is_independent_of_prompt_budget(self):
        wish = _WISH+"焦点就在按钮上。"
        def accept(*a):
            return _intent("A")
        self.assertEqual(len(propose(wish,_FILES,accept,version=29)["edits"]),3)
        for other in ('{view === "tyres" && <section>重复</section>}',
                      '{view === "tyres" && <section>'+("x"*10000)+'</section>}',
                      '<button aria-label="检查 胎压" onClick={() => choose("tyres")}>另一个</button>'):
            files = {"shop.tsx":_APP.replace("  </>;", "    "+other+"\n  </>;")}
            with self.assertRaisesRegex(ValueError,"不唯一"):
                propose(wish,files,lambda *a:self.fail("不应调用模型"),version=29)

    def test_bound_return_reuses_trigger_not_generated_names(self):
        calls=[]
        def intent(*args):
            calls.append(args)
            return _intent("A")
        wish = _WISH+"焦点就在按钮上。"
        with ts_preflight.inspection_scope():
            r = propose(wish,_FILES,intent,version=27)
            self.assertEqual(len(calls),1)
            self.assertEqual(r["edits"],_plan(version=24)["edits"])
            self.assertIn("F4",r["acceptance"][0])
            self.assertIn("检查胎压",r["acceptance"][0])
            for other in (_WISH,wish.replace("F4","F12")):
                with self.assertRaises(ValueError):
                    propose(other,_FILES,intent,version=27)

    def test_short_choice_codes_are_checked_at_every_transition(self):
        def coded(index=None):
            rows = list(_answers())
            for i,k in enumerate(("operation","locations","edits")):
                rows[i][k] = "X" if i==index else "A"
            return iter(rows)
        with ts_preflight.inspection_scope():
            self.assertEqual(_plan(version=24)["edits"],_plan(coded(),version=26)["edits"])
            for i in range(3):
                with self.assertRaises(ValueError):
                    _plan(coded(i),version=26)

    def test_visible_options_and_typed_location(self):
        self.assertEqual(_plan(version=25)["edits"], _plan(version=24)["edits"])
        valid = [dict(line="1:16",purpose="调整说明")]
        change = dict(edits=[dict(line="1:16",action="after",code='title="明细"')])
        for loc in (valid, [dict(line="1:1",purpose="修改导入")], ["1:16| 说明"]):
            rows = iter([_intent(author._OTHER),dict(locations=loc,acceptance=["看到说明"]),change])
            if loc == valid:
                self.assertEqual(_plan(rows,version=25)["rationale"],"1:16 调整说明")
            else:
                with self.assertRaises(ValueError):
                    _plan(rows,version=25)

    def test_local_uses_existing_hotkey_and_state(self):
        r = _plan()
        self.assertEqual(r["selection"]["action"], dict(path="shop.tsx", line=15, component="Garage"))
        self.assertEqual(len(r["edits"]), 3)
        self.assertEqual(r["preflight"], "clean")
        changed = _APP
        for e in r["edits"]:
            changed = changed.replace(e["old"], e["new"])
        self.assertIn('view === "tyres" && openerFocus.current.opened', changed)
        self.assertIn('view === "park" && origin.restore', changed)
        self.assertEqual(changed.count("addEventListener"),1)
        self.assertNotIn("querySelector",changed)
        self.assertNotIn("Escape",changed)
        self.assertIn("if (e.key !==",changed)
        self.assertIn('opened = true; choose("tyres");',changed)
        self.assertNotIn("opened = true",changed[:changed.index("onClick=")])

    def test_line_edits_are_tied_to_actual_action(self):
        rows = iter([_intent(author._OTHER), dict(locations=["只调整原按钮的说明"], acceptance=["查看提示"]),
                     dict(edits=[dict(line="1:16",action="after",code='title="显示四轮胎压"')])])
        r = _plan(rows)
        self.assertEqual(len(r["edits"]),1)
        self.assertIn('title="显示四轮胎压"', r["edits"][0]["new"])

    def test_namespace_and_crlf(self):
        files={"van.tsx": _APP.replace("Garage()", "Garage(openerFocus: unknown)").replace("\n","\r\n")}
        edits = _plan(files=files)["edits"]
        for e in edits:
            self.assertIn("openerFocus1",e["new"])
            self.assertNotIn("\n", e["new"].replace("\r\n",""))

    def test_unchanged_result_or_unrelated_origin_is_refused(self):
        with ts_preflight.inspection_scope():
            r = _plan()
            with self.assertRaises(RepeatedBehavior):
                _plan(feedback="仍未回到入口",previous=r)
            with self.assertRaisesRegex(ValueError, "原入口"):
                _plan(_answers(author._ALWAYS))
            with self.assertRaisesRegex(ValueError, "操作"):
                _plan(iter([_intent(author._SKIP)]))

    def test_ref_or_ambiguous_button_never_silently_replaced(self):
        for src in (_APP.replace("<button", "<button ref={existing}"),
                    _APP.replace('choose("tyres")','choose("else")'),
                    _APP.replace("useRef, ",""), _APP.replace("useEffect, ","")):
            self.assertIsNone(action_focus.binding({"shop.tsx":src}, action_map.locate({"shop.tsx":src},_WISH)))
        with self.assertRaisesRegex(ValueError, "不唯一"):
            _plan(iter([]),{"shop.tsx":_APP, "repair.tsx":_APP})

    def test_unquoted_full_not_partial_and_inspection_cache(self):
        with patch.object(action_map.subprocess, "run", wraps=action_map.subprocess.run) as invoke:
            with ts_preflight.inspection_scope():
                self.assertIsNone(action_map.match(_FILES,"胎压"))
                self.assertEqual(action_map.match(_FILES,"检查胎压的话")[0], "检查胎压")
                self.assertEqual(invoke.call_count,1)
                twice=action_map.match({"new.tsx":_APP},_WISH)
                self.assertEqual(twice[1][0]["path"],"new.tsx")
                self.assertEqual(invoke.call_count,2)
            self.assertTrue(action_map.match(_FILES, _WISH))
            self.assertEqual(invoke.call_count,3)

    def test_other_action_cannot_edit_unseen_import(self):
        rows=iter([_intent(author._OTHER),dict(locations=["在头部增加内容"],acceptance=["显示提示"]),
                   dict(edits=[dict(line="1:1",action="after",code="const other = 1;")])])
        with self.assertRaisesRegex(ValueError,"不可用的行号"):
            _plan(rows)

    def test_legacy_branch_does_not_consult_action_graph(self):
        with patch.object(action_map,"match", side_effect=AssertionError), \
             patch("stage_e.guided_author.plan",return_value={"legacy":True}):
            self.assertTrue(propose(_WISH,_FILES,None,version=23)["legacy"])


if __name__ == "__main__":
    unittest.main()
