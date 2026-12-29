"""Surface protocol unit tests with synthetic decisions, never live or signed evidence."""
from io import BytesIO
from pathlib import Path
import subprocess
import tarfile
from unittest import TestCase, mock

from . import back_link, interface_actions, ts_preflight
from .local_author import RepeatedBehavior, propose


_ROOM = '''export function Card({m}) {
  const leave = () => {
    m.setPane("desk");
    m.setPage(m.previous.page);
  };
  return m.pane === "letter" ? (
    <section aria-label="便笺编辑">
      <nav onDoubleClick={leave} onTouchEnd={() => leave()}>其他方式</nav>
      <div><button type="button">更多</button>
        <textarea value={m.value} onChange={m.change} />
      </div>
    </section>
  ) : null;
}'''
_WISH = "我想从便笺直接回到上一页。"


class Gestures(TestCase):
    def test_callback_is_reused_by_identity(self):
        for eol in ("\n","\r\n"):
            files = {"letter.jsx": _ROOM.replace("\n",eol)}
            with ts_preflight.inspection_scope(),mock.patch.object(subprocess,"run",wraps=subprocess.run) as run:
                row, = back_link.inventory(files)
                edit, = back_link.compose(files,row)
                self.assertEqual(run.call_count,1)
                self.assertNotIn(b"letter.jsx",run.call_args.kwargs["input"])
                self.assertIn('onClick={leave}',edit["new"])
                self.assertTrue(edit["new"].endswith(eol+edit["old"]))
                changed = {"letter.jsx": files["letter.jsx"].replace(edit["old"],edit["new"])}
                self.assertEqual(back_link.inventory(changed),[])
                with self.assertRaises(ValueError):
                    back_link.compose(changed,row)
                with self.assertRaises(ValueError):
                    back_link.compose(files,dict(row,handler="open"))
                with self.assertRaises(ValueError):
                    back_link.compose({k:v+" " for k,v in files.items()},row)

    def test_stops_on_uncertain_binding_or_action(self):
        for original,alternative in (
            ("const leave","let leave"), ('"desk"','"letter"'), ('m.setPane','saveAndLeave'),
            ("m.previous.page","m.archive()"),("m.setPage","m.setProject"),
            ('{leave}', '{m.leave}'), ("onTouchEnd","onChange"), ("onDoubleClick","onClick"),
            ("<div>","<div hidden>"), ("<textarea","<textarea disabled"),
            ("<div>","<div onClick={leave}>"), ("<button ", "<button onClick={leave} "),
            ("<textarea ","<textarea />\n        <textarea "),
            ("<section ", "<section {...props} "),
        ):
            with self.subTest(alternative=alternative):
                self.assertEqual(back_link.inventory({"a.tsx":_ROOM.replace(original,alternative)}),[])
        with self.assertRaises(ValueError):
            interface_actions.options(_WISH,{"a.tsx":_ROOM,"b.tsx":_ROOM})

    def test_decision_is_mandatory_and_cannot_grant_new_scope(self):
        files = {"card.tsx":_ROOM}
        infer = mock.Mock(return_value=dict(understanding="返回编辑前的页面。",operation="X"))
        with self.assertRaises(ValueError):
            propose(_WISH,files,infer,version=31)
        self.assertEqual(infer.call_count,1)
        self.assertIn("便笺编辑",infer.call_args.args[1])
        self.assertEqual(infer.call_args.args[2]["properties"]["operation"]["enum"],["A","X"])
        infer.return_value=dict(understanding="增加单击返回的方式。",operation="A")
        result=propose(_WISH,files,infer,version=31)
        self.assertEqual(len(result["edits"]),1)
        with self.assertRaises(RepeatedBehavior):
            propose(_WISH,files,infer,feedback="仍然看不清",previous=result,version=31)
        self.assertEqual(infer.call_count,3)

    def test_public_fixtures_have_a_single_bound_action(self):
        root=Path(__file__).resolve().parents[2]
        data=subprocess.check_output(["git","archive","87f4447","src/stage-e-genui/v9"],cwd=root)
        with tarfile.open(fileobj=BytesIO(data)) as archive:
            files={m.name:archive.extractfile(m).read().decode() for m in archive if m.isfile()}
        self.assertEqual(len(files),36)
        with ts_preflight.inspection_scope():
            for n,expected in [(9,"onClick={closeBook}"),(10,"aria-pressed={m.prefs.theme === val}"),(11,"{rows.length}")]:
                wish=(root/"docs/batch3/round22-audit"/f"blind{n}/wish.txt").read_text()
                infer=mock.Mock(return_value=dict(understanding="沿用现有操作和状态。",operation="A"))
                proposal=propose(wish,files,infer,version=31)
                edit,=proposal["edits"]
                self.assertIn(expected,edit["new"])
                self.assertEqual(infer.call_count,1)
                self.assertEqual(proposal["preflight"],"clean")
            self.assertFalse(interface_actions.options("说说返回车站的路线。",files))
            self.assertFalse(interface_actions.options("统计本月薪水。",files))
