"use strict";
const test = require("node:test");
const assert = require("node:assert/strict");
const ts = require("typescript/lib/typescript.js");
const extract = require("./ui_regions.cjs");

function collect(source,file = "unit.tsx") {
  const sf = ts.createSourceFile(file,source,ts.ScriptTarget.Latest,true);
  const program = ts.createProgram([file],{
    noResolve:true,noLib:true,types:[],allowJs:true,noEmit:true,jsx:ts.JsxEmit.Preserve,
  },{
    getSourceFile:name => name===file ? sf : undefined, getDefaultLibFileName:() => "",
    getCurrentDirectory:() => "/",getCanonicalFileName:name => name,useCaseSensitiveFileNames:() => true,
    fileExists:() => false,readFile:() => undefined,getNewLine:() => "\n",
    writeFile:() => assert.fail("unexpected compiler output"),
  });
  const checker = program.getTypeChecker(), rows=[];
  assert.deepEqual([...program.getSyntacticDiagnostics(sf),...sf.bindDiagnostics].map(d=>d.code),[]);
  extract(ts,sf,checker,r=>rows.push(r));
  return rows;
}

function apply(source,row) {
  assert.equal(row.edits.length,1);
  const [{old,new:next}] = row.edits;
  assert.equal(source.split(old).length,2);
  assert.ok(old.length<=4096 && next.length<=4096);
  const changed = source.replace(old,()=>next);
  assert.ok(!collect(changed).some(r=>r.kind===row.kind));
  assert.ok(!/\.click\(|\.submit\(|requestSubmit|\.value\s*=|document\.|window\.|clipboard|fetch\(/.test(next));
  return changed;
}

const directory = `function Atlas({active, data}) {
  const area = useRef(null);
  return <>
    <div ref={area} hidden={Boolean(active)} role="region" aria-label="Islands">
      {!data ? <p>Loading</p> : <>
        <button type="button" onClick={() =>
          area.current?.querySelector('[aria-label="South"]')?.scrollIntoView({block:"start"})}>
          Explore coast
        </button>
        <section aria-label="South">{data.map(i => <p key={i}>{i}</p>)}</section>
        <section hidden><button>Secret</button></section>
        <section className="sr-only"><button>Hidden</button></section>
        <Panel fallback={<button>Private</button>}/>
      </>}
      <button type="button" onClick={reload}>Refresh</button>
    </div>
    {active && <Details/>}
  </>;
}`;

test("a guarded region with a scoped jump keeps the original controls, focus and visibility",()=>{
  const rows = collect(directory);
  assert.deepEqual(rows.map(r=>r.kind),["scrollStart","scrollEnd"]);
  for (const row of rows) {
    assert.equal(row.component,"Atlas");
    assert.equal(row.label,"Islands");
    assert.equal(row.first,4);
    assert.equal(row.context,"Explore coast · South · Refresh");
    const changed = apply(directory,row);
    assert.ok(changed.endsWith(directory.slice(directory.indexOf("{!data"))));
    assert.match(changed,/hidden=\{Boolean\(active\)\}[^>]*>\s*<button type="button"/);
    assert.match(changed,/position:"sticky"/);
    assert.match(changed,/event\.currentTarget\.parentElement/);
    assert.doesNotMatch(changed,/\.focus\(|\.blur\(|tabIndex|autoFocus/);
    assert.ok(changed.includes("region.scrollTop = "+(row.kind==="scrollStart"?"0":"region.scrollHeight")+";"));
  }
  const existing=directory.replace("<Details/>",'<button onClick={()=>area.current?.scrollTo({top: 0})}>Up</button>');
  assert.deepEqual(collect(existing).map(r=>r.kind),["scrollEnd"]);
});

const gallery = 'const Reel = () => <section aria-label="Frames" style={{overflowY:"auto"}}><p>Slide</p></section>;';
test("native overflow is sufficient, unrelated scroll effects and ambiguous sites are not",()=>{
  const positive = collect(gallery,"unit.jsx");
  assert.equal(positive.length,2);
  positive.forEach(row=>apply(gallery,row));
  const observed=gallery.replace('style={{overflowY:"auto"}}','onScroll={evt=>keep(evt.currentTarget.scrollTop)}');
  assert.equal(collect(observed).length,2);
  for (const source of [
    observed.replace("evt.currentTarget","other.currentTarget"),
    observed.replace("scrollTop","scrollLeft"),
    directory.replace("area.current","elsewhere.current"),
    directory.replace("area.current","other.current").replace("const area", "const other = useRef(null); const area"),
    directory.replace("<Details/>","<div ref={area}/>"),
    directory.replace("hidden={Boolean(active)}","hidden"),
    gallery.replace("overflowY","overflowX"),gallery.replace("auto","hidden"),
    gallery.replace("auto","visible"),gallery.replace("Reel","render"),
    gallery.replace("<section","<button><section").replace("</section>","</section></button>"),
    gallery+"const same = '"+positive[0].edits[0].old+"';",
    ...["{...props}",'aria-label="Other"','aria-hidden','inert','contentEditable','role="button"','hidden={"yes"}',
      'onClick={send}', 'onKeyDown={save}', 'className="sr-only"'].map(a=>gallery.replace("<section","<section "+a)),
  ]) assert.deepEqual(collect(source),[],source);
});

const counter = `const cap=3;
export function Editor({ model, blocked }) {
  const rest = cap - [...model.body].length;
  return <form onSubmit={publish}>
    <div><label htmlFor="body">Note</label>
      <output htmlFor="body" aria-live="polite">
        {rest < 0 ? \`Extra \${-rest} characters\` : \`Remaining \${rest}\`}
      </output>
    </div>
    <textarea id="body" value={model.body} disabled={blocked}
      onChange={e => model.write(e.currentTarget.value)}/>
  </form>;
}`;

test("only the existing overflow branch receives the UTF-16 tail selection",()=>{
  const rows=collect(counter);
  assert.deepEqual(rows.map(r=>r.kind),["focus","selectAll","selectExcess"]);
  for (const row of rows) {
    assert.equal(row.component,"Editor");
    assert.equal(row.first,6);
    assert.equal(row.context,"Note");
    const changed=apply(counter,row);
    assert.ok(changed.endsWith(counter.slice(counter.indexOf("</output>"))));
    assert.match(changed,/<button type="button" aria-controls="body" disabled=\{blocked\}/);
    assert.match(changed,/matches\(":disabled"\)/);
    assert.match(changed,/field\.focus\(\)/);
    assert.equal(changed.includes("field.select()"),row.kind==="selectAll");
    assert.equal(changed.includes("setSelectionRange"),row.kind==="selectExcess");
    if (row.kind==="selectExcess") {
      assert.equal(row.label,"Extra characters");
      assert.match(changed,/rest < 0 \? <button/);
      assert.match(changed,/<\/button> : `Remaining \$\{rest\}`/);
      assert.match(changed,/points = \[\.\.\.field\.value\]/);
      assert.match(changed,/points\.slice\(0, 3\)\.join\(""\)\.length/);
      assert.match(changed,/setSelectionRange\(offset, field\.value\.length\)/);
    }
  }
});

test("code point lengths, direct comparisons, complements and alternate visible text",()=>{
  for (const condition of ["count > cap","cap < count","count - cap > 0","0 > cap - count","count <= cap","cap >= count"]) {
    const source=counter.replace("cap - [...model.body].length","Array.from(model.body).length")
      .replace("const rest","const count").replace("rest < 0",condition)
      .replaceAll("rest","count").replaceAll("textarea",'input').replaceAll("Extra","Plus").replaceAll("\n","\r\n");
    const row=collect(source,"unit.jsx").find(r=>r.kind==="selectExcess");
    assert.equal(row.label,condition.includes("=")?"Remaining":"Plus characters");
    assert.doesNotMatch(apply(source,row),/(?<!\r)\n/);
  }
  for (const invalid of ["model.body.length","[...model.other].length","[...model.body.trim()].length",
    "Array.from(model.body, transform).length","guess(model.body)","[...model.body, 'x'].length"])
    assert.deepEqual(collect(counter.replace("[...model.body].length",invalid)).map(r=>r.kind),["focus","selectAll"]);
});

test("never cross render guards, choose conflicting bindings or add a second operation",()=>{
  for (const source of [
    counter.replace("<output","{blocked && <output").replace("</output>","</output>}"),
    counter.replace("<textarea","{blocked && <textarea").replace("/>","/>}"),
    counter.replace("<textarea","<input id='body'/><textarea"),
    counter.replace("<output","<output htmlFor='body'>Other</output><output"),
    counter.replace("id=\"body\"","id=\"other\""),
    counter.replace("value={model.body}","defaultValue={model.body}"),
    counter.replace("disabled={blocked}","disabled={busy()}"),
    counter.replace("disabled={blocked}","disabled"),
    counter.replace("onChange={e => model.write(e.currentTarget.value)}","onChange={null}"),
    counter.replace("<textarea","<textarea onScroll={send}"),
    counter.replace("blocked })","blocked, HTMLTextAreaElement })"),
    counter.replace("onChange=","onInput="),counter.replace("textarea",'input type="password"'),
    counter.replace("<div>","<div hidden>"),
    counter.replace("<div>","<aside onClick={publish}>").replace("</div>","</aside>"),
    counter.replace("<div>","<Dialog>").replace("</div>","</Dialog>"),
    counter.replace("<output","<output onClick={discard}"),
    counter.replace("<output","<output className=\"invisible\""),
    counter.replace("<textarea","<textarea {...props}"),counter.replace("<textarea","<textarea onFocus={save}"),
    counter.replace("<textarea","<textarea readOnly"),counter.replace("<textarea","<textarea id='duplicate'"),
    counter.replace("`Extra ${-rest} characters`","<button>Other action</button>"),
  ]) assert.deepEqual(collect(source),[],source);
});
