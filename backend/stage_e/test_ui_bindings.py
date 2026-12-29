"""Compiler tests. Source strings are fixtures, never executed or reviewed as orders."""
from pathlib import Path
from unittest import TestCase, mock

from . import ts_preflight, ui_bindings
from .guided_author import _revised, _validate
from .interface_actions import propose
from .scope_guard import check


_BOOKS = '''function excerpt(book) {
  if (book.locked) return "不可展示";
  return "摘录 " + book.quote;
}
export function Shelf({books,current,brief}) {
  const areas = brief ? [["最近",books.slice(0, 5)]]
    : [["已读书目",books.filter(x=>x.read)],["其他书籍",books.filter(x=>!x.read)]];
  return <>
    {areas.map(([title,list])=><section key={title}>
      <h3>{title}</h3>
      <div>{list.map(row=><button type="button" key={row.id} aria-expanded={current === row.id}>
        <span><b>{row.title}</b></span>
        {current === row.id && <span className="extra">{excerpt(row)}</span>}
      </button>)}</div>
    </section>)}
  </>;
}'''
_QUERY = "已读书目里的摘录，能不能直接显示在标题旁边？"
_FORM = '''export function Compose({save,text,change}) {
  const keep = () => save(text);
  return <form><textarea value={text} onChange={change} />
    <button type="button" onClick={() => keep()}>留作草稿</button></form>;
}'''


class BoundUI(TestCase):
    def setUp(self):
        self.enterContext(ts_preflight.inspection_scope())

    def test_uses_only_existing_summary_on_full_view(self):
        for nl in ("\n", "\r\n"):
            files = {"Library.jsx": _BOOKS.replace("\n",nl)}
            option, = ui_bindings.options(_QUERY, files).values()
            self.assertEqual((option["kind"],option["label"]),("summary","已读书目"))
            edits = ui_bindings.compose(files, option)
            changed = _revised(edits, files)
            self.assertEqual(_validate(edits, files), "clean")
            check(files,changed)
            text = changed["Library.jsx"]
            self.assertIn('!brief && title === "已读书目" && !(current === row.id)',text)
            self.assertEqual(text.count("excerpt(row)"), 2)
            self.assertEqual(text.count("book.quote"), 1)
            self.assertEqual(text.count(nl), _BOOKS.count("\n"))
            self.assertEqual(text.replace(edits[0]["new"], edits[0]["old"]), files["Library.jsx"])
            with self.assertRaises(ValueError):
                ui_bindings.compose(files, dict(option,edits=[{"old":"brief","new":"true"}]))

    def test_refuses_side_effect_permit_and_ambiguous_summary(self):
        for a,b in (
            ('book.quote;', 'fetch(book.quote);'), ('book.locked','test(book)'),
            ('{excerpt(row)}','{excerpt(other)}'), ('{excerpt(row)}','{data.private}'),
            ('{current === row.id &&', '{allow && current === row.id &&'),
            ('aria-expanded={current === row.id}', 'aria-expanded={current === row.key}'),
            ('className="extra"', 'hidden'), ('title,list', 'title,title'),
            ('<button type', '<button aria-hidden="true" type'),
        ):
            with self.subTest(b=b):
                self.assertIn(a,_BOOKS)
                self.assertEqual(ui_bindings.options(_QUERY, {"page.tsx":_BOOKS.replace(a,b)}),{})
        with self.assertRaises(ValueError):
            ui_bindings.options(_QUERY, {"a.jsx":_BOOKS, "b.jsx":_BOOKS})
        for text in ("已读书目里搜一下","请在其他地方显示摘录，不要动已读书目"):
            self.assertFalse(ui_bindings.options(text,{"page.tsx":_BOOKS}))

    def test_key_identity_matches_only_one_explicit_chord_and_control(self):
        files={"mail.jsx":_FORM}
        for key, spelling in (("Meta","⌘+Enter"),("Shift","shift 加回车"),("Ctrl","Ｃｔｒｌ＋Ｅｎｔｅｒ"),
                             ("Alt","Option + Enter")):
            with self.subTest(spelling=spelling):
                choice,=ui_bindings.options(f"用{spelling}触发留作草稿",files).values()
                self.assertEqual(choice["key"],key+"+Enter")
                edits=ui_bindings.compose(files,choice)
                self.assertEqual(_validate(edits,files),"clean")
                self.assertEqual(len(edits),2)
        for chord in ("Ctrl+Shift+Enter","Ctrl+S","Enter","Ctrl + Enter 或 Alt + Enter","Ctrl+EnterKey"):
            self.assertFalse(ui_bindings.options(f"用{chord}留作草稿",files))
        self.assertFalse(ui_bindings.options("Ctrl+Enter 提交",files))

    def test_old_protocol_never_loads_new_catalog(self):
        with mock.patch.object(ui_bindings,"options",side_effect=AssertionError):
            self.assertIsNone(propose(_QUERY,{"page.jsx":_BOOKS},None,"",None))

    def test_navigation_omission_requires_order_and_unique_caption(self):
        a = dict(label="项目快捷导航",kind="roving")
        b = dict(label="项目分组导航",kind="roving")
        self.assertEqual(ui_bindings._targets("项目导航可以按方向键选择", [a]),[0])
        self.assertEqual(ui_bindings._targets("别改项目导航里的方向键选择", [a]),[])
        self.assertEqual(ui_bindings._targets("导航项目可以方向键选择", [a]),[])
        self.assertEqual(ui_bindings._targets("项目导航可以按方向键选择", [dict(a,kind="copy")]),[])
        self.assertEqual(ui_bindings._targets("请改项目快捷导航", [a,b]),[0])
        with self.assertRaises(ValueError):
            ui_bindings._targets("项目导航请加上键盘选择", [a,b])

    def test_v33_does_not_consider_direct_actions(self):
        with mock.patch.object(ts_preflight,"inventory",side_effect=AssertionError):
            for wish in ("工作菜单里按左右方向键来回挑","我想复制这个书名"):
                self.assertFalse(ui_bindings.options(wish, {"s.tsx":_BOOKS}))

    def test_actual_base_inventory_without_model_or_execution(self):
        import subprocess, tarfile
        from io import BytesIO
        root = Path(__file__).resolve().parents[2]
        if not (root/".git").exists():
            self.skipTest("source checkout required")
        raw = subprocess.run(["git","archive","87f4447","src/stage-e-genui/v9"], cwd=root,
                             capture_output=True,check=True).stdout
        with tarfile.open(fileobj=BytesIO(raw)) as arc:
            files = {p.name:arc.extractfile(p).read().decode("utf8") for p in arc if p.isfile()}
        for text,kind in (("能否收起这一组常驻 BOT？","disclosure"),
                          ("在有了选择的列表直接显示摘要。","summary"),
                          ("能否用Ctrl加回车进入仅讨论？","shortcut"),
                          ("快捷轮盘请允许我用左右键选择，回车进入","roving"),
                          ("我想单独复制当前讨论里自己的想法。","copy")):
            with self.subTest(kind=kind):
                row,=ui_bindings.options(text,files,direct=True).values()
                self.assertEqual(row["kind"],kind)
                edits=ui_bindings.compose(files,row)
                self.assertEqual(_validate(edits,files),"clean")
                output=_revised(edits,files)
                check({p:files[p] for p in output},output)
