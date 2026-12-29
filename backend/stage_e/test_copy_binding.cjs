"use strict";
const test = require("node:test");
const assert = require("node:assert/strict");
const ts = require("typescript");
const extract = require("./copy_binding.cjs");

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

function apply(source,row,file) {
  assert.equal(row.kind,"copy");
  assert.equal(row.edits.length,1);
  const [{old,new:replacement}] = row.edits;
  assert.ok(old.length <= 3000 && replacement.length <= 3000);
  assert.equal(source.split(old).length,2);
  const next = source.replace(old,() => replacement);
  assert.deepEqual(collect(next,file),[]);
  return next;
}

const panel = `import {useState} from "react";
export function DocumentView({blocked, pending, edit}: Props) {
  const [draft, setDraft] = useState<Article | null>(null);
  const editable = !blocked;
  const make = (caption: string, action: () => void, main = false) =>
    <button type="button" disabled={blocked || !!pending}
      className={main ? "primary" : "plain"} onClick={action}>{caption}</button>;
  if (!draft) return null;
  return <main>
    <article>
      <h2>{draft.title}</h2>
      {draft.feedback && <p>{draft.feedback}</p>}
      {editable && <div>{make("编辑文章", () => edit())}</div>}
    </article>
    <section><p>{draft.description}</p></section>
  </main>;
}`;

test("one captured string and the same guarded local button, without reading adjacent content", () => {
  const rows = collect(panel);
  assert.equal(rows.length,1);
  const [row] = rows;
  assert.equal(row.component,"DocumentView");
  assert.equal(row.first,11);
  assert.equal(row.label,"文章");
  const next = apply(panel,row);
  assert.ok(next.includes('{editable && <div>{make("编辑文章", () => edit())}'));
  assert.ok(next.includes('make("复制文章", async () => {'));
  assert.match(next,/<h2>\{displayedText\}<\/h2>/);
  assert.equal(next.split("draft.title").length,2);
  assert.equal(next.split("writeText(").length,2);
  assert.ok(next.includes("await navigator.clipboard.writeText(displayedText)"));
  assert.match(next,/catch \{\s*window\.alert\("未能复制/);
  assert.doesNotMatch(next,/textContent|innerText|innerHTML|\.trim\(|readText|fetch\(|已复制|sendBeacon/);
  assert.equal(next.split("edit()").length,2);
  assert.ok(next.includes("disabled={blocked || !!pending}"));
  assert.ok(next.includes("<section><p>{draft.description}</p></section>"));
});

const direct = `const Message = ({item,ready,locked,show}) => ready && (
  <section>
    <p>{item.body}</p>
    <button type="button" disabled={locked} className="edit" onClick={show}>Edit message</button>
  </section>
);`;

test("direct JSX buttons preserve presentation, disabled state, outer guard and CRLF", () => {
  const source = direct.replaceAll("\n","\r\n");
  const [row] = collect(source,"unit.jsx");
  assert.equal(row.label,"message");
  const next = apply(source,row,"unit.jsx");
  assert.ok(next.includes('ready && ('));
  assert.ok(next.includes('type="button" className="edit" disabled={locked} onClick={async'));
  assert.ok(next.includes('{"Copy message"}'));
  assert.doesNotMatch(next,/(?<!\r)\n/);
  assert.equal(next.split("item.body").length,2);
  const clash = direct.replace('<section>','<section id="displayedText">');
  assert.match(apply(clash,collect(clash)[0]),/writeText\(displayedText_\)/);
});

test("unknown or hidden fields, extra targets and editor or ancestor handlers are not copied", () => {
  for (const input of [
    ...["item.password","item.token","item.raw","item.details.text","item[which]","item?.body",
      "item.body.trim()","item.body + item.title","getBody()","unknown.text","42"]
      .map(x => direct.replace("item.body",x)),
    ...["hidden","style={{display:'none'}}","className='sr-only'","aria-hidden","ref={field}",
      "{...props}","contentEditable","aria-label='Other'"].map(p => direct.replace("<p>","<p "+p+">")),
    ...["onClick={close}","inert","hidden","{...props}"].map(p => direct.replace("<section>","<section "+p+">")),
    direct.replace("<p>","<p>Label "), direct.replace("{item.body}","<span>{item.body}</span>"),
    direct.replace("<p>","<h3>{item.title}</h3><p>"),
    direct.replace("Edit message","Edit password"),
    direct.replace("<button","<button type='button' onClick={show}>Edit title</button><button"),
    direct.replace("Edit message","Delete message"), direct.replace("item","navigator,item"),
    direct.replace("item","window,item"), direct.replaceAll("item","credential"),
    direct.replace("locked} className","check()} className"), direct.replace('type="button"','type="submit"'),
    direct.replace("<section>","<section><button>Copy message</button>"),
    direct.replace("item,ready","password:item,ready"),
    direct.replace("<section>","<section><p>"+"x".repeat(3000)+"</p>"),
    'function Bad({password}) {const text = password; return <section><p>{text}</p><button type="button" onClick={edit}>Edit body</button></section>}',
  ]) assert.deepEqual(collect(input),[],input);
});

test("unverified factories, altered permissions, stale or untrusted inputs are declined", () => {
  for (const input of [
    panel.replace("react","local"), panel.replace("null);","readSecret());"),
    panel.replace("{caption}","{caption + extra}"), panel.replace("onClick={action}","onClick={wrap(action)}"),
    panel.replace("blocked || !!pending","blocked || main"), panel.replace("main = false","main = enabled()"),
    panel.replace("make(\"编辑文章\"","make(label"), panel.replace("() => edit()","edit()"),
    panel.replace("{make(","{other("), panel.replace("blocked || !!pending","check()"),
    panel.replace('className={main', 'aria-hidden className={main'),
    panel.replace("type=\"button\"","{...config} type=\"button\""),
  ]) assert.deepEqual(collect(input),[],input);
});
