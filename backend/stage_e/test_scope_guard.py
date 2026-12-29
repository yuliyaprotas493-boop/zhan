"""Offline lexical safety checks. Submitted JSX is never evaluated."""
import subprocess
from unittest import TestCase, mock

from . import scope_guard, ts_preflight


BASE = '''import {useState as slot} from "react";
import * as Icons from "./absent";
import type {Card} from "./absent";
export function Shelf({book: item}: {book: Card}) {
  const [draft, update] = slot(item.title);
  const render = () => ambient(item);
  return <article>
    <input value={draft} onChange={e => update(e.currentTarget.value)} />
    <Icons.Mark aria-hidden />
  </article>;
}'''


def edit(text):
    return scope_guard.check({"panel.tsx": BASE}, {"panel.tsx": text})


class LexicalTests(TestCase):
    def test_local_value_import_dom_and_event_bindings(self):
        extra = '''    <section>
      <button onClick={() => {if (window.confirm("Go?")) update("");}}>reset</button>
      <button onClick={event => {
        const record = {draft, customKey: event.currentTarget.id};
        const {customKey: name} = record;
        requestAnimationFrame(() => document.getElementById(name)?.focus());
        console.log(JSON.stringify(record), ambient(item), new Map());
      }}>Go</button>
      {Array.from(draft).map((x, i) => <span key={i}>{x}</span>)}
      <shelf-item data-n={draft.length} />
    </section>'''
        self.assertIsNone(edit(BASE.replace("  </article>",extra+"\n  </article>")))

    def test_missing_values_at_use_site(self):
        for expr, name in [
            ("<button onClick={() => setDraft('')} />","setDraft"),
            ("<button onClick={saveEdit} />","saveEdit"),
            ("<HintBox />","HintBox"),
            ("<Missing.Mark />","Missing"),
            ("<Card />","Card"),
            ("<p>{typed.trim()}</p>","typed"),
            ("<input {...attrs}/>","attrs"),
            ("<p>{JSON.stringify({oops})}</p>","oops"),
            ("<p>{item[missingKey]}</p>","missingKey"),
            ("<p>{e.type}</p>","e"),
        ]:
            with self.subTest(name=name), self.assertRaisesRegex(ValueError, "第 9 行.*"+name):
                edit(BASE.replace("<Icons.Mark aria-hidden />",expr))
        with self.assertRaisesRegex(ValueError, "第 8 行.*update"):
            edit(BASE.replace("[draft, update]", "[draft, revise]"))

    def test_duplicate_explicit_props_only(self):
        new = BASE.replace("aria-hidden", "aria-hidden\n      {...item} aria-hidden={false}")
        with self.assertRaisesRegex(ValueError, "第 10 行.*重复.*aria-hidden"):
            edit(new)
        self.assertIsNone(scope_guard.check({"p.tsx":new}, {"p.tsx":"\n"+new}))
        self.assertIsNone(edit(BASE.replace("aria-hidden","aria-hidden {...item} aria-label='m'")))
        with self.assertRaisesRegex(ValueError, "重复.*onClick"):
            edit(BASE.replace("aria-hidden","onClick={render} onClick={render}"))

    def test_prior_unresolved_values_are_file_local(self):
        before = {"a.js":"throw Error('never evaluated'); legacy();", "b.jsx":"function B() {}",
                  "c.ts":"interface Shape {name: string}", "d.tsx":BASE}
        self.assertIsNone(scope_guard.check(before, {**before,"a.js":"legacy();\nlegacy();"}))
        with self.assertRaisesRegex(ValueError, r"b\.jsx 第 2 行.*legacy"):
            scope_guard.check(before, {**before,"b.jsx":"function B() {\n return <b>{legacy()}</b>; }"})

    def test_reject_malformed_inputs_or_missing_tool(self):
        old = {"a.ts":"const a = 1;"}
        for bad in ({}, {"../a.ts":""}, {"a.ts":None}, {"notes.txt":""}, {"a.ts":"数"*1398102},
                    {str(i)+".ts":"" for i in range(5)}):
            with self.assertRaises(ValueError):
                scope_guard.check(bad,bad)
        with self.assertRaises(ValueError):
            scope_guard.check(old,{"b.ts":""})
        with self.assertRaisesRegex(ValueError, "第 1 行.*TS"):
            scope_guard.check(old,{"a.ts":"const a = ;"})
        with mock.patch.object(ts_preflight,"_node",return_value=None), self.assertRaises(ValueError):
            scope_guard.check(old,old)
        for data in (b"",b"[]",b'[{"kind":"clean","index":false}]',b'[{}]'):
            with mock.patch.object(subprocess,"run",return_value=mock.Mock(stdout=data)), self.assertRaises(ValueError):
                scope_guard.check(old,old)

    def test_cache_lifetime_and_no_paths(self):
        with mock.patch.object(subprocess,"run",wraps=subprocess.run) as run:
            with ts_preflight.inspection_scope():
                edit("\n"+BASE)
                edit("\n"+BASE)
                self.assertEqual(run.call_count,1)
                self.assertNotIn(b"panel.tsx",run.call_args.kwargs["input"])
                with self.assertRaisesRegex(ValueError,"oops"):
                    edit(BASE.replace("ambient(item)","oops(item)"))
                self.assertEqual(run.call_count,2)
            edit("\n"+BASE)
            self.assertEqual(run.call_count,3)
