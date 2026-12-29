"""Unit tests of selection and edits without an engine, approvals or signatures."""
from copy import deepcopy
from unittest import TestCase
from unittest.mock import patch

from . import ui_program as program
from .guided_author import _revised, _validate
from .interface_actions import propose as choose
from .local_author import RepeatedBehavior, propose
from .ts_preflight import _siblings, inspection_scope

_PANE = 'const Reel = () => <section aria-label="镜头列表" style={{overflowY:"auto"}}><p>Slide</p></section>;'
_FORM = '''const limit = 7;
export function Compose({ payload, locked }) {
  const space = limit - [...payload.line].length;
  return <form onSubmit={publish}>
    <div><label htmlFor="tail">日记</label>
      <output htmlFor="tail">{space < 0 ? `多出 ${-space} 字` : `剩下 ${space} 字`}</output>
    </div>
    <textarea id="tail" value={payload.line} disabled={locked}
      onChange={e => payload.write(e.currentTarget.value)} />
  </form>;
}'''
_FIND = '''import {useState as store} from "react";
export const Notes = () => {
  const [text, change] = store("");
  return <section aria-label="写作">
    <textarea placeholder="随手记事" value={text} onChange={e => change(e.target.value)} />
  </section>;
};'''


class Program(TestCase):
    def test_empty_navigation_only_offers_identified_views_and_uses_original_binding(self):
        source = "const pane = <div>{rows.map(show)}</div>;"
        files = {"reader.tsx": source}
        expected = dict(old="rows.map(show)", new='rows.length ? rows.map(show) : <button>回书架</button>')
        row = dict(index=0, kind="emptyNav", first=1, component="Books", label="收藏", context="书架",
                   edits=[expected])
        wish = "收藏是空的时告诉我，点一下就能回到书架。"
        with patch.object(program, "inventory", return_value=(list(files),[row])) as read:
            self.assertFalse(program.options(wish,files))
            self.assertFalse(program.options("收藏是空的", files, navigation=True))
            read.assert_not_called()
            self.assertFalse(program.options(wish.replace("书架","主页"),files,navigation=True))
            self.assertFalse(program.options(wish.replace("收藏","书签"),files,navigation=True))
            item, = program.options(wish,files,navigation=True).values()
            self.assertEqual(program.compose(files,item),[dict(path="reader.tsx",**expected)])
            self.assertEqual(read.call_args.args[1],"--ui-empty")
            with self.assertRaises(ValueError):
                program.compose(files,dict(item,context="主页"))
            read.return_value = (list(files),[row,row])
            with self.assertRaises(ValueError):
                program.options(wish,files,navigation=True)

    def test_theme_is_one_rederived_multifile_choice_or_none(self):
        # The real TypeScript extractor is covered with variants in test_ui_appearance.cjs.
        files={"screen.tsx":"const picker = 'day';", "save.ts":"const pref = 'night';"}
        paths = sorted(files)
        row = dict(index=1, first=1, component="Colors", kind="appearance", label="色彩", context="昼 夜",
                   edits=[dict(index=i,old=files[p],new=files[p]+" // local change") for i,p in enumerate(paths)])
        wish = "未手选时自动跟随设备的深色模式"
        with patch.object(program, "inventory", return_value=(paths,[row])) as inspect:
            self.assertFalse(program.options(wish,files))
            self.assertFalse(program.options("删除偏好记录",files,appearance=True))
            inspect.assert_not_called()
            item, = program.options(wish,files,appearance=True).values()
            edits = program.compose(files,item)
            self.assertEqual([e["path"] for e in edits], paths)
            self.assertEqual([e["old"] for e in edits], [files[p] for p in paths])
            for key in ("old", "new", "path"):
                other = deepcopy(item)
                other["edits"][0][key] = "outside"
                with self.assertRaises(ValueError):
                    program.compose(files,other)
            for bad in (True, -1, 2, "0"):
                invalid = deepcopy(row)
                invalid["edits"][0]["index"] = bad
                inspect.return_value = (paths,[invalid])
                with self.assertRaises(ValueError):
                    program.options(wish,files,appearance=True)
            inspect.return_value = (paths,[row,row])
            with self.assertRaises(ValueError):
                program.options(wish,files,appearance=True)

    def test_height_changes_stay_on_the_evidenced_field_and_do_not_rewrite_older_recipes(self):
        source = '''const Panel = ({body,save}) =>
          <label>练习笔记<textarea rows="2" value={body} onChange={e => save(e.target.value)}/></label>'''
        files={"notes.jsx":source}
        question = "在练习笔记里，内容增多时自动长高，最多六行，删回一行时恢复。"
        with inspection_scope():
            self.assertFalse(program.options(question,files))
            row, = program.options(question,files,layout=True).values()
            self.assertEqual((row["label"],row["kind"],row["key"]),("练习笔记","autoRows",6))
            edit, = program.compose(files,row)
            self.assertIn("Math.max(2,",edit["new"])
            self.assertNotIn("__ZHAN_ROWS__",edit["new"])
            self.assertIn("onChange={e => save(e.target.value)}",edit["new"])
            self.assertEqual(_validate([edit],files),"clean")
            for value in (True,2,0,13,"8","6+1"):
                with self.assertRaises(ValueError):
                    program.compose(files,dict(row,key=value))
            self.assertFalse(program.options("下一页的行高自动增高",files,layout=True))
            with self.assertRaises(ValueError):
                program.compose(files,dict(row,component="Elsewhere"))

    def test_height_upper_limit_refuses_ambiguous_and_invalid_values(self):
        self.assertIsNone(program._row_limit("帮我列出有多少行文字"))
        for ask in ("高度自适应，第七行或第六行", "随文字增高至 40 行", "随内容变高到零行"):
            with self.assertRaises(ValueError):
                program._row_limit(ask)
        for ask,num in (("输入时能自动伸缩吗",6),("伸缩到 ３ 行",3),("变高到十二行",12)):
            self.assertEqual(program._row_limit(ask),num)

    def test_bounded_sibling_table(self):
        paths=["a/z.ts","b/z.ts","a/z.tsx","b/use.ts","b/deeper/other.ts","a/use.ts"]
        links=_siblings(paths)
        self.assertNotIn("./z",links[5])
        self.assertEqual(links[5],{"./z.ts":0,"./z.tsx":2})
        self.assertEqual(links[3]["./z"],1)
        self.assertEqual(links[4],{})

    def test_no_key_inference_or_chords(self):
        for request in ("快捷键定位", "按 Ctrl + / 搜索","按 k 或 j 搜索","输入 a/b", "搜索 B + 2"):
            self.assertNotIn("key",program.families(request)[0])
        self.assertEqual(program.families("输入时按 j 聚焦")[1],"j")

    def test_focus_accepts_only_literal_safe_keys(self):
        files={"views/notes.tsx":_FIND}
        with inspection_scope():
            row,=program.options("能否用 n 键聚焦随手记事？",files).values()
            self.assertEqual(row["kind"],"keyFocus")
            edits=program.compose(files,row)
            self.assertEqual(_validate(edits,files),"clean")
            text=next(iter(_revised(edits,files).values()))
            self.assertIn('event.key !== "n"',text)
            self.assertNotIn("__ZHAN_TRIGGER__",text)
            for other in ("Ctrl","Escape",'"', "\n", "n()"):
                with self.assertRaises(ValueError):
                    program.compose(files,dict(row,key=other))

    def test_choose_opposite_directions_and_decline(self):
        scope={"gallery.jsx":_PANE}
        question="在镜头列表里添加到最上面的按钮。"
        calls=[]
        def decision(system, prompt, schema, limit):
            calls.append((prompt,list(schema["properties"])))
            self.assertNotIn("gallery.jsx",prompt)
            self.assertIn("前往末尾",prompt)
            target=next(s for s in prompt.splitlines() if "回到开头" in s)
            return dict(understanding="把列表滚动到开头",operation=target[0])
        with inspection_scope():
            result=propose(question,scope,decision,version=35)
            self.assertEqual(len(calls),1)
            self.assertIn("operation",calls[0][1])
            self.assertEqual(result["preflight"],"clean")
            self.assertEqual(result["selection"]["action"]["component"],"Reel")
            self.assertIn("region.scrollTop = 0",result["edits"][0]["new"])
            with self.assertRaises(RepeatedBehavior):
                propose(question,scope,decision,version=35,previous=result,feedback="需要不同的改动")
            with self.assertRaises(ValueError):
                choose(question,scope,lambda *_:dict(understanding="不确定",operation="X"),"",None,programs=True)

    def test_stale_and_duplicate_bindings_cannot_be_selected(self):
        files={"journal.tsx":_FORM}
        with inspection_scope():
            controls=program.options("日记的字数提示上，希望只选中多余的字。",files)
            self.assertEqual({r["kind"] for r in controls.values()},{"selectExcess","focus","selectAll"})
            row=next(r for r in controls.values() if r["kind"]=="selectExcess")
            edits=program.compose(files,row)
            self.assertEqual(_validate(edits,files),"clean")
            self.assertIn("setSelectionRange",edits[0]["new"])
            altered=deepcopy(row)
            altered["edits"][0]["new"]+=" "
            with self.assertRaises(ValueError):
                program.compose(files,altered)
            with self.assertRaises(ValueError):
                program.compose({"journal.tsx":_FORM.replace("tail","edited")},row)
            with self.assertRaisesRegex(ValueError,"同名"):
                program.options("日记字数提示上单击全选",{**files,"copy.tsx":_FORM})

    def test_old_protocol_and_unrelated_text(self):
        with patch.object(program,"options",side_effect=AssertionError("old protocol drift")):
            self.assertIsNone(choose("按 / 直接聚焦随手记事",{"note.tsx":_FIND},None,"",None,
                                     bindings=True,direct=True))
        with patch.object(program,"_read",side_effect=AssertionError("out of scope")):
            self.assertEqual(program.options("比较当月两种报价",{"note.tsx":_FIND}),{})
            self.assertEqual(program.options("帮我输入搜索文字",{"hello.py":"pass"}),{})
