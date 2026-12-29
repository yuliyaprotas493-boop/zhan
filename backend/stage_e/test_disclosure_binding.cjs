"use strict";

const assert = require("node:assert/strict");
const test = require("node:test");
const ts = require("typescript");
const extract = require("./disclosure_binding.cjs");

function candidates(text, file = "example.tsx") {
  const sf = ts.createSourceFile(file,text,ts.ScriptTarget.Latest,true);
  const program = ts.createProgram([file],{
    noResolve:true, noLib:true, types:[], noEmit:true, allowJs:true, jsx:ts.JsxEmit.Preserve,
  },{
    getSourceFile:name => name === file ? sf : undefined,
    getCurrentDirectory:() => "/", getDefaultLibFileName:() => "",
    getCanonicalFileName:name => name, useCaseSensitiveFileNames:() => true,
    fileExists:() => false, readFile:() => undefined, getNewLine:() => "\n",
    writeFile:() => assert.fail("no compiler output expected"),
  });
  const checker = program.getTypeChecker(), found = [];
  assert.deepEqual([...program.getSyntacticDiagnostics(sf),...sf.bindDiagnostics].map(x=>x.code),[]);
  extract(ts,sf,checker,site => found.push(site));
  return found;
}

function apply(source,site,file) {
  assert.equal(site.kind,"disclosure");
  assert.ok(site.edits.length > 0 && site.edits.length <= 4);
  const edits = site.edits.map(e => {
    const pos = source.indexOf(e.old);
    assert.ok(pos >= 0 && source.lastIndexOf(e.old) === pos);
    assert.ok(e.old.length <= 3000 && e.new.length <= 3000);
    return {...e,pos};
  }).sort((a,b) => b.pos-a.pos);
  let limit = source.length;
  for (const e of edits) {
    assert.ok(e.pos + e.old.length <= limit);
    source = source.slice(0,e.pos)+e.new+source.slice(e.pos+e.old.length);
    limit = e.pos;
  }
  candidates(source,file);
  return source;
}

const view = `export function Gallery({ groups }: Props) {
  const groupHeading = "prefix";
  const show = (list: Card[], caption: string) => (
    <section aria-label={caption}>
      <h3>{caption} · {list.length}</h3>
      {list.map(item => <button onClick={() => select(item)}>{groupHeading}{item.title}</button>)}
    </section>
  );
  return <div>{groups && <>
    {show(groups.red, "Red team")}
    {show(groups.blue, "Blue team")}
  </>}</div>;
}`;

test("one opted-in call, one copy of the list, original heading and other calls survive", () => {
  const found = candidates(view);
  assert.deepEqual(found.map(s => [s.component,s.label,s.first]),[
    ["Gallery","Red team",10], ["Gallery","Blue team",11],
  ]);
  const next = apply(view,found[1]);
  assert.ok(next.includes('show(groups.red, "Red team")'));
  assert.ok(next.includes('show(groups.blue, "Blue team", true)'));
  assert.match(next,/collapsible = false/);
  assert.match(next,/collapsible \? <details open><summary[^>]*>\{groupHeading_\}<\/summary>/);
  assert.match(next,/<section aria-label=\{caption\}>/);
  assert.match(next,/<h3[^>]*>\{caption\} · \{list.length\}<\/h3>/);
  assert.equal(next.split("list.map(").length,2);
  assert.ok(next.includes('<button onClick={() => select(item)}>{groupHeading}{item.title}</button>'));
});

test("independent section stays addressable and surrounding JSX stays byte-identical", () => {
  const outer = '<section><h4>Nearby</h4><p>Untouched</p></section>';
  const source = `const Feed = () => <main>
  <section id="log" aria-label="Updates">
    <h2 className="title">Updates · {items.length}</h2>
    <ol>{items.map(renderLink)}</ol>
  </section>
  ${outer}
</main>`;
  const [first,second] = candidates(source,"example.jsx");
  assert.equal(first.label,"Updates");
  assert.equal(first.first,3);
  const next = apply(source,first,"example.jsx");
  assert.ok(next.includes(outer));
  assert.ok(next.includes('<section id="log" aria-label="Updates">'));
  assert.match(next,/<details open><summary[^>]*><h2 className="title"[^>]*>Updates · \{items.length\}<\/h2><\/summary>\s*<ol>\{items.map\(renderLink\)\}<\/ol>/);
  assert.equal(second.label,"Nearby");
  assert.deepEqual(candidates(next).map(x => x.label),["Nearby"]);
});

test("literal bindings, trailing commas, block returns and a conditional render", () => {
  const source = `const caption = 'ニュース';
function News() {
  const render = (name, data,) => { return <section><h3>{name}</h3><ul>{data.map(print)}</ul></section>; };
  return busy ? null : <div>{render(caption, rows,)}</div>;
}`;
  const [site] = candidates(source,"example.jsx");
  assert.equal(site.label,"ニュース");
  assert.ok(apply(source,site,"example.jsx").includes("render(caption, rows, true,)"));
});

test("ambiguous rendered labels remain separate for the caller", () => {
  const same = view.replace("Blue team","Red team");
  assert.deepEqual(candidates(same).map(x => x.label),["Red team","Red team"]);
});

test("reject unbound, hidden, nested, escaped and non-rendered targets", () => {
  for (const source of [
    view.replace(/"(Red|Blue) team"/g,"activeName"),
    view.replace("list.map","other.map"),
    view.replace("{list.map", "<button onClick={() => list.map(print)}>Action</button>{other.map"),
    view.replace("{list.map", "{other.map(print)}{list.map"),
    view.replace("groups &&", "false &&"),
    view.replace("list.length","other.length"),
    view.replace("aria-label={caption}",'aria-label="Different"'),
    view.replace("<h3>","<h3 hidden>"),
    view.replace("<h3>","<h2>Extra</h2><h3>"),
    view.replace("return <div>","const f = show; return <div>"),
    view.replace("return <div>","send(show); return <div>"),
    view.replace("return <div>","return <div hidden>"),
    view.replace("return <div>","return <div aria-hidden>"),
    view.replace("return <div>","return <div onClick={() => null}>"),
    view.replace("return <div>","return <div className='sr-only'>"),
    view.replace("return <div>","return <div {...attrs}>"),
    view.slice(0,view.indexOf("return <div>")) + "return <div title={show(groups.red, 'Title')}></div>; }",
    'function Card(){return <section><h2><button>Toggle</button></h2><p>Body</p></section>}',
    'function Card(){return <section><h2>A</h2><details><summary>B</summary></details></section>}',
    'function Card(){return <section><h2>A</h2><p>'+"a".repeat(3000)+'</p></section>}',
  ]) assert.deepEqual(candidates(source),[],source);
});
