"use strict";

const assert = require("node:assert/strict");
const test = require("node:test");
const ts = require("typescript");
const extract = require("./shortcut_binding.cjs");

// Parse data in memory only. Do not resolve imports, emit or run input.
function collect(text, file = "unit.tsx") {
  const sf = ts.createSourceFile(file, text, ts.ScriptTarget.Latest, true);
  const options = {noResolve:true, noLib:true, types:[], noEmit:true, allowJs:true, jsx:ts.JsxEmit.Preserve};
  const host = {
    getSourceFile: name => name === file ? sf : undefined,
    getDefaultLibFileName: () => "", getCurrentDirectory: () => "/",
    useCaseSensitiveFileNames: () => true, getCanonicalFileName: name => name,
    fileExists: () => false, readFile: () => undefined, getNewLine: () => "\n",
    writeFile: () => assert.fail("emit"),
  };
  const checker = ts.createProgram([file], options, host).getTypeChecker();
  assert.equal(sf.parseDiagnostics.length, 0);
  const rows = [];
  extract(ts, sf, checker, row => rows.push(row));
  return rows;
}

const source = `export function Panel({p}: Props) {
  const save = async (yes: boolean) => { if (p.ready) await p.save(yes); };
  const cancel = () => p.close();
  return <>
    <form onSubmit={e => { e.preventDefault(); void save(false); }}>
      <textarea disabled={p.busy} value={p.value} onChange={p.onChange}/>
      <div>
        <button type="button" disabled={p.busy} onClick={cancel}>取消</button>
        {p.allowed && <button type="button" disabled={!p.ready} onClick={() => void save(true)}>记草稿</button>}
        <button type="submit">{p.busy ? "等待" : "发布"}</button>
      </div>
    </form>
  </>;
}`;

test("one named action per modifier, preserving actual DOM state and click", () => {
  const rows = collect(source);
  assert.equal(rows.length, 8);
  const choices = rows.filter(r => r.label === "记草稿");
  assert.deepEqual(choices.map(r => r.key), ["Ctrl+Enter","Meta+Enter","Shift+Enter","Alt+Enter"]);
  for (const row of choices) {
    assert.equal(row.component, "Panel");
    assert.equal(row.first, 9);
    assert.equal(row.kind, "shortcut");
    let next = source;
    for (const {old, new:after} of row.edits) {
      assert.equal(source.split(old).length, 2);
      assert.ok(old.length <= 3000 && after.length <= 3000);
      next = next.replace(old, () => after);
    }
    assert.match(next, /p.allowed && <button data-editor-shortcut="" type="button" disabled=\{!p.ready\} onClick=\{\(\) => void save\(true\)\}>记草稿/);
    assert.equal(next.split("save(true)").length, 2);
    assert.ok(next.includes("event.nativeEvent.isComposing") && next.includes("event.nativeEvent.keyCode === 229"));
    assert.ok(next.includes("field.ownerDocument.activeElement !== field"));
    assert.ok(next.indexOf("event.preventDefault()") < next.indexOf("event.repeat"));
    assert.ok(next.indexOf("event.repeat") < next.indexOf("action.click()"));
    assert.ok(next.includes("action.form !== field.form") && next.includes('action.matches(":disabled")'));
    assert.ok(next.includes("action.checkVisibility?.("));
    for (const key of ["ctrl","meta","shift","alt"]) {
      const selected = row.key.toLowerCase().startsWith(key);
      assert.ok(next.includes("!event." + key + "Key") === selected);
      assert.ok(next.includes("event." + key + "Key"));
    }
    assert.deepEqual(collect(next), []);
  }
});

const compact = `const Editor = () => {
  function note() { log(); }
  return <form><input type="text"/><button type="button" onClick={note}>{"Keep"}</button></form>;
};`;
test("JSX with a single-line editor and CRLF", () => {
  const js = compact.replaceAll("\n", "\r\n");
  const rows = collect(js, "unit.jsx");
  assert.equal(rows.length, 4);
  assert.equal(rows[0].label, "Keep");
  assert.doesNotMatch(rows[0].edits[0].new, /(?<!\r)\n/);
  assert.equal(collect(compact.replace(' type="text"', "")).length, 4);
});
test("unsafe or ambiguous forms have no suggestions", () => {
  const button = '<button type="button" onClick={note}>{"Keep"}</button>';
  for (const replacement of [
    button + '<button type="button" onClick={note}>Keep</button>',
    button + '<button>{ok ? "Keep" : "Back"}</button>',
    button + '<button><span>Keep</span></button>',
    button + "<textarea/>", button + "<Custom/>",
    "<div hidden>" + button + "</div>", "<div style={{display:'none'}}>" + button + "</div>",
    "{run() && " + button + "}", "{items.map(x => " + button + ")}",
    "<form>" + button + "</form>",
    ...["form='other'", "hidden", "inert", "disabled", "disabled={check()}", "aria-hidden",
      "type='button'", "{...rest}", "aria-label='Other'"].map(p => button.replace("<button", "<button " + p)),
    ...["event => note(event)", "run()", "() => note(execute())", "() => { note(); next(); }",
      "() => fetch('url')", "() => p.note()", "() => (note(), other())"].map(x => button.replace("{note}", "{" + x + "}")),
    button.replace('{"Keep"}', "{untrusted}"), button.replace('type="button"', 'type="submit"'),
  ]) assert.deepEqual(collect(compact.replace(button, replacement)), [], replacement);
  for (const replacement of ['type="password"', "type={kind}", "onKeyDown={handle}", "onKeyUpCapture={handle}",
    "readOnly", "form='elsewhere'", "disabled", "{...rest}", 'list="matches"'])
    assert.deepEqual(collect(compact.replace('type="text"', replacement)), [], replacement);
  assert.deepEqual(collect(compact.replace("<form>", "<><form>").replace(button, "</form><form>" + button).replace("</form>;", "</form></>;")), []);
  assert.deepEqual(collect(compact.replace("<form>", "<form onKeyDown={handle}>")), []);
  assert.deepEqual(collect(compact.replace("note()", "note(event)")), []);
  assert.deepEqual(collect(compact.replace("function note", "const HTMLButtonElement = fake; function note")), []);
  assert.deepEqual(collect(compact + '\nconst duplicate = \'<input type="text"/>\';'), []);
});
