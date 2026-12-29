"""Only static AST analysis of supplied text. No user projects, builds or inference."""
from pathlib import Path
import subprocess
from unittest import TestCase, mock

from . import ts_preflight as tool
from .list_structure import targets


SHELVES = '''import {useState as state} from "react";
type Volume = {title: string; ordinal: number};
export const Shelf = ({books}: {books: Volume[]}) => {
  return <section>
    <h2>借阅书目</h2>
    {books.map(b => <article key={b.ordinal}>
      <b>{b.title}</b><span aria-hidden="true">{b.ordinal}</span>
      <button onClick={() => choose(b.ordinal)}>借阅</button>
    </article>)}
  </section>;
};'''

STOCK = '''import * as UI from "react";
function Inventory({catalog, complete = true}) {
  const bins = !complete ? [["少量", catalog.slice(0, 2)]]
    : [["已有", catalog.filter(p => p.available)], ["待补", catalog.filter(p => !p.available)]];
  return <>
    {bins.map(([name, entries]) => <div key={name}>
      <h3>📦{name}</h3><section>{entries.map(product =>
        <p key={product.barcode}>{product.description}</p>)}</section>
    </div>)}
  </>;
}'''


class ListTests(TestCase):
    def test_simple_and_grouped_in_one_pass(self):
        files={"a.tsx":SHELVES,"inventory.jsx":STOCK,
               "page.jsx":"const app=<><Inventory /><Inventory complete={false}/></>"}
        with tool.inspection_scope(), mock.patch.object(tool.subprocess,"run",wraps=tool.subprocess.run) as run:
            simple, grouped = targets(files)
            simple["labels"].clear()
            fresh = targets(dict(reversed(files.items())))
            self.assertEqual(run.call_count,1)
            self.assertEqual(fresh[0],dict(path="a.tsx",kind="simple",component="Shelf",hook="state",
                hookLine=4,returnLine=4,line=6,column=5,mapLine=6,mapColumn=5,source="books",rows="books",
                item="b",field="title",guard="",labels=["借阅书目"],hints=[]))
            self.assertEqual(grouped,dict(path="inventory.jsx",kind="grouped",component="Inventory",hook="UI.useState",
                hookLine=3,returnLine=5,line=6,column=5,mapLine=7,mapColumn=STOCK.splitlines()[6].index("{entries")+1,
                source="bins",rows="entries",item="product",field="description",guard="complete",
                labels=["已有","待补"],hints=[]))
            files["page.jsx"]=files["page.jsx"].replace("false","unknown")
            self.assertEqual(targets(files),fresh[:1])
            self.assertEqual(run.call_count,2)

    def test_both_committed_snapshots(self):
        for ref, anchors in (("e2aab1b61b35e998fdecc1a1045a086510700450",(108,117,123,125)),
                             ("77bedf6d8985c65d87447aa4e307cfa9c60b088e",(127,136,142,144))):
            files = {name:subprocess.check_output(["git","show",ref+":src/stage-e-genui/v9/"+name],
                      cwd=Path(__file__).resolve().parents[2],text=True) for name in ("Wishes.tsx","SpaceViews.tsx")}
            row, = targets(files)
            self.assertEqual(tuple(row[k] for k in ("hookLine","returnLine","line","mapLine")),anchors)
            self.assertEqual((row["component"],row["source"],row["field"],row["guard"]),
                             ("WishList","groups","text","!recent"))
            self.assertEqual(len(row["labels"]),5)
            self.assertNotIn("最近的想法",row["labels"])

    def test_ambiguous_or_already_filtered(self):
        for old, new in (
            ('<h2>', '<input type="search"/><h2>'), ("<b>", "<b hidden>"), ("<b>", "<b style={mode}>"),
            (' aria-hidden="true"', ''), ("{b.title}", "{b.ordinal}"), ("b.title", "pick(b)"),
            ("b.title", "b[chosen]"), ("{b.title}", "{allowed && b.title}"),
            ("{books.map", "{books.filter(b => b.title.includes(query)).map"),
            ("{books.map", "{books.map(y => <div>{y.title}</div>)}{books.map"),
            ("<section>", "<section {...config}>"), ('from "react"', 'from "./store"'),
            ("<h2>", "<h2>{"), ("  return", "  const state = other;\n  return"),
        ):
            with self.subTest(new=new):
                self.assertIn(old,SHELVES)
                self.assertEqual(targets({"panel.tsx":SHELVES.replace(old,new)}),[])
        for old,new in (
            ("!complete ?","decide() ?"), ("catalog.slice(0, 2)","catalog"),
            ("p.available","p.name.includes(term)"), ("entries.map","unrelated.map"),
            ("</div>)}","</div>)}<textarea/>"), ("catalog.slice(0, 2)","catalog.slice(1, 2)"),
        ):
            with self.subTest(new=new):
                self.assertEqual(targets({"tray.jsx":STOCK.replace(old,new)}),[])

    def test_unavailable(self):
        with mock.patch.object(tool,"_node",return_value=None):
            self.assertEqual(targets({"tray.jsx":STOCK}),[])
        for files in ({},{"a.tsx":None},{"../x.tsx":SHELVES},{"x.ts":"const n=1"}):
            self.assertEqual(targets(files),[])
