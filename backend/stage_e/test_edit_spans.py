"""Protocol fixtures only, no inference, execution or acceptance."""
from unittest import TestCase, mock

from . import edit_spans, surface_author, ts_preflight
from .local_author import RepeatedBehavior, propose


_SOURCE = '''throw Error("project code is never run");
export function Mixer({hot, warm, caution, play, muted}) {
  return <section>
    {hot && warm &&
      <button title="🎛️" onClick={play}>试听作品</button>}
    {caution && <p>不同条件</p>}
  </section>;
}'''.replace("\n", "\r\n")
_FILES = {"mixer.tsx": _SOURCE}
_SCENE = dict(path="mixer.tsx", first=5, last=5, component="Mixer", label="试听作品", kind="action", related=[])
_WISH = "静音状态下也能看到试听作品"


class EditSpans(TestCase):
    def setUp(self):
        self.enterContext(ts_preflight.inspection_scope())

    def apply(self, line, *steps, previous=None):
        calls = self.calls = []
        def infer(system, prompt, schema, limit):
            calls.append(prompt)
            if "locations" in schema["properties"]:
                tag, = [r.split("|")[0] for r in prompt.splitlines() if line in r]
                return dict(locations=[dict(line=tag,purpose="保留现有操作并调整显示")], acceptance=["显示符合要求"])
            step = steps[len(calls)-2]
            if isinstance(step, Exception):
                raise step
            data = []
            for word, code in step:
                if word is None:
                    key = "S9999"
                else:
                    key, = [r.split()[0] for r in prompt.splitlines() if r.startswith("S") and word in r]
                data.append(dict(slot=key,code=code))
            return dict(edits=data)
        return surface_author.plan(_WISH,_FILES,infer,"",dict(understanding=_WISH),previous,_SCENE,spans=True)

    def test_guard_branches_and_exact_source_preserved(self):
        result = self.apply("hot &&", [("放宽条件","muted")])
        self.assertNotIn("caution", self.calls[0])
        self.assertNotIn("throw Error", self.calls[0])
        self.assertEqual(len(self.calls),2)
        self.assertEqual(result["edits"],[dict(path="mixer.tsx", old="    {hot && warm &&\r\n",
                                               new="    {((hot && warm) || (muted)) &&\r\n")])
        self.assertEqual(result["preflight"], "clean")
        with self.assertRaises(RepeatedBehavior):
            self.apply("hot &&", [("放宽条件","muted")], previous=result)
        self.assertEqual(len(self.calls),2)

    def test_astral_characters_and_multiple_edits_one_line(self):
        result = self.apply("🎛", [("改文字", "试听"),("新增一个属性", "disabled={muted}")])
        edit, = result["edits"]
        self.assertEqual(edit["new"], '      <button disabled={muted} title="🎛️" onClick={play}>试听</button>}\r\n')

    def test_reject_unknown_overlapping_and_multiline_answers(self):
        for step in ([(None,"x")],[("改文字","试听"),("改文字","第二次")],
                     [("改文字","换\n行")], [("改文字","试听作品")],
                     [("改花括号","muted"), ("替换一个属性，含属性名「onClick", "onClick={muted}")]):
            with self.subTest(step=step), self.assertRaises(ValueError):
                self.apply("🎛", step, step)
            self.assertEqual(len(self.calls),3)

    def test_no_silent_boundary_escape_or_syntax_bypass(self):
        for step, message in [
            ([("改文字","短<b>额外</b>")], "语法位置"),
            ([("新增一个属性",'id="a" disabled')], "语法位置"),
            ([("新增一个属性",'title="重复"')], "重复设置属性"),
            ([("改花括号","missing")], "未找到变量"),
            ([("改文字","<b>")], "TS"),
        ]:
            with self.subTest(step=step):
                self.apply("🎛", step, [("改文字","试听")])
                self.assertIn(message, self.calls[-1])
                self.assertEqual(len(self.calls),3)

    def test_insert_adjacent_child_and_reject_echo(self):
        result = self.apply("🎛", [("在此之后", "<small>提示</small>")])
        self.assertTrue(result["edits"][0]["new"].endswith("</button>}<small>提示</small>\r\n"))
        spans = edit_spans.read({"a.jsx":"const line = <p><i>一</i></p>"})
        key = next(k for k in spans["a.jsx",1] if k[0]=="after")
        slots = {"S1":("L01",*key)}
        with self.assertRaisesRegex(ValueError, "复写"):
            edit_spans.assemble(dict(edits=[dict(slot="S1",code="<i>一</i>")]),slots,
                                {1:"a.jsx"},{"L01":(1,1)},{(1,1):"const line = <p><i>一</i></p>"})

    def test_uncertain_dispatch_not_retried(self):
        for error in [RuntimeError("outcome unknown"), ValueError("failed")]:
            with self.assertRaises(type(error)):
                self.apply("🎛",error)
            self.assertEqual(len(self.calls),2)

    def test_invalid_parser_offsets_fail_closed(self):
        for row in [[False,5,0,1,"text",0,0], [0,5,1,400,"text",0,0], [0,5,0,1,"or",0,0],
                    [0,4,2,5,"guard",6,5], [0,1,-1,1,"text",0,0]]:
            with mock.patch.object(ts_preflight, "inventory", return_value=(list(_FILES),[row])), self.assertRaises(ValueError):
                edit_spans.read(_FILES)

    def test_protocol_version_and_unchanged_historical_replay(self):
        def infer(system,prompt,schema,limit):
            fields = schema["properties"]
            if "operation" in fields:
                return dict(operation="C",understanding="缩短试听按钮名称")
            if "locations" in fields:
                return dict(locations=[dict(line="L01",purpose="缩短按钮名称")], acceptance=["能看到新名称"])
            keys = fields["edits"]["items"]["properties"]
            if "slot" in keys:
                key, = [r.split()[0] for r in prompt.splitlines() if r.startswith("S") and "改文字" in r]
                return dict(edits=[dict(slot=key, code="试听")])
            return dict(edits=[dict(line="L01",action="replace",code='<button title="🎛️" onClick={play}>试听</button>}')])
        wish = "把试听作品这个按钮名称缩短成试听"
        with mock.patch("stage_e.source_map.connect", side_effect=AssertionError):
            new = propose(wish,_FILES,infer,version=36)
        from .source_map import connect
        with mock.patch("stage_e.source_map.connect", wraps=connect) as pair:
            current = propose(wish,_FILES,infer,version=37)
            pair.assert_called_once()
            self.assertEqual(current, new)
        with mock.patch.object(edit_spans, "read", side_effect=AssertionError):
            for v in (34,35):
                self.assertEqual(new["edits"],propose(wish,_FILES,infer,version=v)["edits"])
