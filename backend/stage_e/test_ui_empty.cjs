"use strict";
const assert = require("node:assert/strict");
const test = require("node:test");
const ts = require("typescript/lib/typescript.js");
const extract = require("./ui_empty.cjs");

function inventory(files) {
  const names = Object.keys(files);
  const units = names.map((name,i) => {
    const file = "unit." + name.split(".").at(-1);
    const sf = ts.createSourceFile(file, files[name], ts.ScriptTarget.Latest, true);
    const opts = {noEmit:true, noResolve:true, noLib:true, types:[], jsx:ts.JsxEmit.Preserve, target:ts.ScriptTarget.Latest};
    const program = ts.createProgram([file], opts, {
      getSourceFile:n=>n===file ? sf : undefined, getDefaultLibFileName:()=>"", getCurrentDirectory:()=>"/",
      getCanonicalFileName:n=>n, useCaseSensitiveFileNames:()=>true, fileExists:()=>false, readFile:()=>undefined,
      getNewLine:()=>"\n", writeFile:()=>assert.fail(),
    });
    const checker = program.getTypeChecker();
    const links = Object.fromEntries(names.flatMap((n,j)=>i===j ? [] : [["./"+n.replace(/\.tsx?$/,""),j]]));
    return {sf, checker, errors:[...program.getSyntacticDiagnostics(sf), ...sf.bindDiagnostics], links};
  });
  return extract(ts,units);
}

// Fixtures are synthetic. Only the short Gallery fixture below is evaluated.
const project = {
  "data.ts": `import {useState as cell} from "react";
export function useShelf() {
  const [section, change] = cell("desk");
  const [books] = cell([]);
  const [open, toggle] = cell(null);
  return { section, change, books, open, toggle };
}`,
  "names.ts": 'export const tabs = {desk:"书桌", saved:"收藏", catalog:"书目", more:"更多"};',
  "title.tsx": `import {tabs as labels} from "./names";
export function Title({data: d}) {
  const alt = d.section === "more" && d.offline;
  return <header><h2>{alt ? "离线" : labels[d.section]}</h2></header>;
}`,
  "gallery.tsx": `export function Gallery({cards: x}) {
  return <main>
    {x.section === "desk" ? <aside>去读书</aside> : null}
    {x.section === "more" ? <aside>其他</aside> : null}
    {x.section === "catalog" || x.section === "saved" ? (
      <section>
        {x.section === "saved" && x.ready && (!x.books.length ? <div className="notice">
          <strong>还没收藏</strong>
          <button className="back" type="button" onClick={()=>{ x.change("desk"); x.toggle(null); }}>回到书桌</button>
        </div> : <span>收藏书目</span>)}
        {x.books.map(book => {
          const active = x.open === book.code;
          return <p key={book.code}>{active ? book.author : book.title}</p>;
        })}
      </section>
    ) : null}
  </main>;
}`,
  "app.tsx": `import {Gallery as Preview} from "./gallery";
import {Title} from "./title";
import {useShelf as useStore} from "./data";
export function Home({ready}) {
  const model = useStore();
  const pack = { ...model, ready };
  return <section><Title data={pack}/><Preview cards={pack}/></section>;
}`,
};

function alter(from,to,base=project) {
  const paths = Object.keys(base).filter(k=>base[k].includes(from));
  assert.equal(paths.length,1,from);
  const [name] = paths;
  return {...base,[name]:base[name].replace(from,()=>to)};
}

function apply(base,label,context) {
  const rows = inventory(base);
  assert.equal(rows.length,1);
  const [row] = rows;
  assert.equal(row.kind,"emptyNav");
  assert.equal(row.label,label);
  assert.equal(row.context,context);
  const name = Object.keys(base)[row.index];
  assert.equal(row.edits.length,1);
  const [{old,new:code}] = row.edits;
  assert.equal(base[name].split(old).length,2);
  assert.equal(base[name].split(old)[0].split("\n").length,row.first);
  const next = {...base,[name]:base[name].replace(old,()=>code)};
  assert.equal(next[name].replace(code,()=>old),base[name]);
  assert.deepEqual(inventory(next),[]);
  assert.equal(ts.createSourceFile(name,next[name],ts.ScriptTarget.Latest,true).parseDiagnostics.length,0);
  return next[name];
}

test("aliases, reversed cases, different languages, layout, direct model, one setter, strict zero and CRLF",()=>{
  apply(project,"书目","书桌");
  const variant = Object.fromEntries(Object.entries(project).reverse().map(([k,v])=>[
    k.replace("gallery","result"),v.replaceAll("gallery","result").replaceAll("Gallery","Board")
      .replaceAll("books","baskets").replaceAll("catalog","market").replaceAll("section","page")
      .replaceAll("<page>","<div>").replaceAll("</page>","</div>").replaceAll("书目","Market")
      .replaceAll("书桌","Home").replaceAll("回到","Back to ").replaceAll("change","route")
      .replaceAll("{pack}","{model}").replace("!x.baskets.length","x.baskets.length === 0")
      .replace('x.page === "market" || x.page === "saved"','x.page === "saved" || x.page === "market"')
      .replace('{ x.route("desk"); x.toggle(null); }','x.route("desk")').replaceAll("\n","\r\n")]));
  const output = apply(variant,"Market","Home");
  assert.doesNotMatch(output,/(?<!\r)\n/);
  assert.match(output,/Back to Home/);
  const direct = alter(" && (!x.books.length ? "," && !x.books.length && ");
  apply(alter(" : <span>收藏书目</span>)","",direct),"书目","书桌");
});

// JSX renderer for a closed fixture. Retain child array positions and
// compare both the visible results and the original map callback's behavior.
function mount(text) {
  const js = ts.transpileModule(text,{fileName:"gallery.tsx",compilerOptions:{
    target:ts.ScriptTarget.ES2022,jsx:ts.JsxEmit.React,module:ts.ModuleKind.CommonJS,
  }}).outputText;
  const exports = {};
  const react = {createElement:(tag,props,...children)=>({tag,props,children})};
  new Function("exports","React",js)(exports,react);
  return (section,books,ready,open)=>{
    const actions = [];
    const cards = {section,books,ready,open,change:key=>actions.push(key),toggle:key=>actions.push(key)};
    const tree = exports.Gallery({cards});
    const button = tree.children[2]?.children[1]?.children?.[0]?.children?.[1];
    return {tree,button,actions};
  };
}

test("only the missing empty state changes, and one click navigates without changing the list",()=>{
  const before = mount(project["gallery.tsx"]), after = mount(apply(project,"书目","书桌"));
  for (const view of ["saved","more","desk","catalog"]) for (const ready of [true,false])
    for (const open of [null,5]) for (const books of [[],[{code:5,title:"Moon",author:"Sun"}]]) {
      const now = after(view,books,ready,open);
      assert.deepEqual(now.actions,[]);
      if (view==="catalog" && books.length===0) {
        assert.match(JSON.stringify(now.tree),/没有内容/);
        assert.equal(now.button.tag,"button");
        assert.equal(now.button.props.type,"button");
        assert.deepEqual(now.button.children,["回到书桌"]);
        now.button.props.onClick();
        assert.deepEqual(now.actions,["desk",null]);
        assert.deepEqual(books,[]);
      } else {
        const prior = before(view,books,ready,open);
        assert.equal(JSON.stringify(now.tree),JSON.stringify(prior.tree));
      }
    }
});

test("abstain on existing content, ambiguous facts, unrelated lists and unverified actions",()=>{
  for (const [from,to] of [
    ["x.books.map","x.other.map"], ["!x.books.length","!x.other.length"],
    ["!x.books.length","x.books.length < 3"], ["x.books.map","x.books?.map"],
    ['x.section === "saved" && x.ready','(x.section === "saved" || x.section === "catalog") && x.ready'],
    ['x.section === "catalog" ||','x.section === "more" || x.section === "catalog" ||'],
    ["{x.books.map",'<p>已经有提示</p>{x.books.map'],
    ["{x.books.map",'{!x.books.length && <p>没有数据</p>}{x.books.map'],
    ["<main>",'<main><aside>{x.note}</aside>'], ["<main>",'<main aria-hidden="true">'],
    ["<main>",'<main onClick={act}>'], ['<section>\n','<section {...x.props}>\n'],
    ["<aside>去读书</aside>","null"], ["<button ", "<button disabled "],
    ["<button ", "<button onFocus={run} "], ["<button ", "<button hidden "],
    ["回到书桌","回到其他"], ['x.change("desk");','x.change("more");'],
    ["x.change","x.run"], ["x.change","execute"], ["x.change","x.change.bind(x)"],
    ["x.toggle(null)","x.erase(null)"], ["x.toggle(null)","x.toggle(1)"],
    ["x.toggle(null)","x.toggle(null); run()"], ["x.toggle(null)","x.toggle(null); submit()"],
    ['x.change("desk")','x.change(other)'], ['x.change("desk")','x.change("desk", submit())'],
    ["book.code;","book.other;"], ["x.open ===","x.approved ==="], ["cell(null)","cell(12)"],
    ["section, change, books","section, change: payment, books"],
    ["const [section, change]", "const [section]"],
    ["const [section, change]", "const [section, change = run]"],
    ['from "react"','from "helpers"'], ["{ ...model, ready }","{ ...model, change }"],
    ["{ ...model, ready }","{ ...model, change: run }"],
    ["<Preview cards={pack}/>","<Preview cards={pack}/><Preview cards={other}/>"],
    ["<Preview cards={pack}/>","<Preview cards={pack} {...other}/>"],
    ["<Title data={pack}/>","<Title data={other}/>"], ["labels[d.section]","labels[d.mode]"],
    ['catalog:"书目"','catalog:"收藏"'], ['catalog:"书目"','catalog:unknown'],
    ['d.section === "more"','d.section === "catalog"'], ["alt ?","true ?"],
    ["<h2>", "<h2 hidden>"], ["const model = useStore();","const model = useStore(); model.change=run;"],
    ["return <main>","if (!x.books.length) return <p>已提示</p>; return <main>"],
    ["<header>","<header hidden>"], ["cell([])","cell(9)"],
    ["<section><Title","<section onClick={submit}><Title"],
    ["return <main>","x.change=act; return <main>"], ["return <main>","return <main"],
  ]) assert.deepEqual(inventory(alter(from,to)),[],from+" => "+to);
});
