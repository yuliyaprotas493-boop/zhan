"use strict";
const test = require("node:test");
const assert = require("node:assert/strict");
const ts = require("typescript");
const extract = require("./roving_binding.cjs");

function collect(text, file = "unit.tsx") {
  const sf = ts.createSourceFile(file,text,ts.ScriptTarget.Latest,true);
  const options = {noResolve:true,noLib:true,types:[],allowJs:true,noEmit:true,jsx:ts.JsxEmit.Preserve};
  const host = {
    getSourceFile:name => name === file ? sf : undefined,
    getCurrentDirectory:() => "/", getDefaultLibFileName:() => "",
    getCanonicalFileName:name => name, useCaseSensitiveFileNames:() => true,
    fileExists:() => false, readFile:() => undefined, getNewLine:() => "\n",
    writeFile:() => assert.fail("unexpected emit"),
  };
  const program = ts.createProgram([file],options,host);
  const checker = program.getTypeChecker(), rows = [];
  assert.deepEqual([...program.getSyntacticDiagnostics(sf), ...sf.bindDiagnostics].map(d => d.code), []);
  extract(ts,sf,checker,r => rows.push(r));
  return rows;
}

function apply(text,row) {
  assert.equal(row.kind,"roving");
  for (const {old,new:replacement} of row.edits) {
    assert.equal(text.split(old).length,2);
    assert.ok(old.length <= 3000 && replacement.length <= 3000);
    text = text.replace(old,() => replacement);
  }
  assert.deepEqual(collect(text),[]);
  return text;
}

const popup = `export function Picker({ui}: Props) {
  return <>
    <button type="button" aria-expanded={ui.panel === "pages"} onClick={ui.toggle}>Open</button>
    {ui.panel === "pages" ? <>
      <div onClick={ui.dismiss}/>
      <div role="dialog" aria-modal="true" aria-label="Destinations">
        <span aria-hidden="true"/>
        {([["a", 1],["b", 2]] as [string, number][]).map(([route,i]) => (
          <button type="button" key={route} disabled={!ui.allowed[i]} onClick={() => {
            ui.visit(route);
            ui.dismiss();
          }}>
            <svg><circle/></svg><span>{ui.titles[route]}</span>
          </button>
        ))}
      </div>
    </> : null}
    <textarea onKeyDown={ui.edit}/>
  </>;
}`;

test("a popup and its matching sibling opener, preserving the mapped buttons verbatim", () => {
  const rows = collect(popup);
  assert.equal(rows.length,1);
  const [row] = rows;
  assert.equal(row.label,"Destinations");
  assert.equal(row.component,"Picker");
  assert.equal(row.first,6);
  assert.equal(row.edits.length,2);
  const next = apply(popup,row);
  assert.ok(next.endsWith(popup.slice(popup.indexOf('role="dialog"'))));
  assert.match(next,/data-arrow-opener="" type="button"/);
  assert.match(next,/:focus-visible/);
  assert.match(next,/!group.isConnected/);
  assert.doesNotMatch(next,/\.click\(|addEventListener|stopPropagation|tabIndex/);
  assert.equal(next.match(/event\.preventDefault\(\)/g).length,1);
  assert.ok(next.indexOf('event.key !== "ArrowRight"') < next.indexOf("event.preventDefault()"));
  assert.match(next,/event\.nativeEvent\.isComposing/);
  assert.match(next,/event\.nativeEvent\.keyCode === 229/);
  for (const mod of ["ctrl","alt","shift","meta"]) assert.ok(next.includes("event."+mod+"Key"));
  assert.match(next,/items\.length < 2/);
  assert.match(next,/\.matches\(":disabled"\)/);
  assert.match(next,/checkVisibility/);
  assert.match(next,/\.closest\(.*aria-disabled/);
});

const one = '<button type="button" onClick={back}>Previous</button>';
const two = '<button type="button" onClick={forward}>Next</button>';
const bar = `const Actions = () => <section role="toolbar" aria-label={"Pages"}>
  ${one}
  ${two}
</section>;`;

test("permanent toolbars and navigation are scoped to the active button, without focus entry", () => {
  for (const sample of [bar,bar.replace('role="toolbar"','role="navigation"'),
    bar.replaceAll("section","nav").replace('role="toolbar"','')]) {
    const input = sample.replaceAll("\n","\r\n");
    const rows = collect(input,"unit.jsx");
    assert.equal(rows.length,1);
    const [row] = rows;
    assert.equal(row.label,"Pages");
    assert.equal(row.edits.length,1);
    const next = apply(input,row);
    assert.match(next,/event\.target !== active/);
    assert.match(next,/button\.parentElement === group/);
    assert.doesNotMatch(next,/ref=|autoFocus|data-arrow-opener|(?<!\r)\n/);
    assert.deepEqual(collect(next,"unit.jsx"),[]);
  }
});

test("unsupported, ambiguous or conflicting structures are skipped", () => {
  for (const replacement of [
    "", "<input/>" + two, "<textarea/>" + two, "{more}" + two, "<Card/>" + two,
    '<div>'+two+'</div>', '<button type="button">Next</button>',
    two.replace('type="button"', 'type="submit"'), two.replace("Next","<input/>"),
    ...["{...rest}","aria-expanded={open}","onKeyDown={handle}","contentEditable",
      "role='slider'","onFocus={act}","onBlur={act}","tabIndex={-1}","autoFocus","form='elsewhere'"]
      .map(x=>two.replace("<button","<button "+x)),
  ]) assert.deepEqual(collect(bar.replace(two,replacement)),[],replacement);
  for (const key of ["{...rest}","onKeyDownCapture={key}","ref={ref}","contentEditable",
    "hidden","inert","aria-hidden","aria-label='Other'","onClick={open}","aria-activedescendant={id}"])
    assert.deepEqual(collect(bar.replace("<section","<section "+key)),[],key);
  for (const x of [
    bar.replace('role="toolbar"',''), bar.replace('{"Pages"}','{title}'),
    bar.replace('{"Pages"}','{"a\u200db"}'), bar.replace('{"Pages"}','{"'+"a".repeat(81)+'"}'),
    bar.replace('() =>','(Array) =>'), bar.replace("Actions","render"),
    bar.replace("<section","<form><section").replace("</section>","</section></form>"),
    bar.replace("<section","<div contentEditable><section").replace("</section>","</section></div>"),
    bar+"\nconst duplicate = '<section role=\"toolbar\" aria-label={\"Pages\"}>';",
    popup.replace("map(","forEach("), popup.replace("<span aria-hidden=\"true\"/>",one),
    popup.replace("aria-expanded=",'aria-controls="other" aria-expanded='),
    popup.replace("ui.toggle}>Open</button>",'ui.toggle}>Open</button><button type="button" aria-expanded={ui.panel === "pages"} onClick={ui.toggle}>Again</button>'),
  ]) assert.deepEqual(collect(x),[],x);
});

test("an unrelated disclosure cannot receive the focus marker", () => {
  const source = popup.replace('aria-expanded={ui.panel === "pages"}','aria-expanded={ui.other}');
  const [row] = collect(source);
  assert.equal(row.edits.length,1);
  assert.doesNotMatch(apply(source,row),/data-arrow-opener|ref=/);
});
