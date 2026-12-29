"use strict";
const assert = require("node:assert/strict");
const test = require("node:test");
const ts = require("typescript/lib/typescript.js");
const extract = require("./ui_textarea.cjs");

function unit(source,ext="tsx") {
  const file = "unit."+ext;
  const sf = ts.createSourceFile(file,source,ts.ScriptTarget.Latest,true);
  const options = {target:ts.ScriptTarget.Latest,jsx:ts.JsxEmit.Preserve,allowJs:true,
    noEmit:true,noResolve:true,noLib:true,types:[],strict:true};
  const host = {
    getSourceFile:name => name === file ? sf : undefined,
    getCurrentDirectory:() => "/", getDefaultLibFileName:() => "",
    getCanonicalFileName:name => name, useCaseSensitiveFileNames:() => true,
    fileExists:() => false, readFile:() => undefined, getNewLine:() => "\n",
    writeFile:() => assert.fail("unexpected emit"),
  };
  const program = ts.createProgram([file],options,host);
  const checker = program.getTypeChecker();
  const errors = [...program.getSyntacticDiagnostics(sf),...sf.bindDiagnostics];
  return {sf,checker,errors,program};
}
function collect(source,others={},ext="tsx") {
  const files = {Entry:source,...others};
  const units = Object.values(files).map(s => unit(s,ext));
  units.forEach((u,i) => {
    u.links = Object.fromEntries(Object.keys(files).flatMap((k,j)=>i === j ? [] : [["./"+k,j]]));
  });
  const rows = [];
  extract(ts,units[0].sf,units[0].checker,r=>rows.push(r),units);
  return rows;
}
function apply(source,row,max,ext="tsx") {
  assert.deepEqual(Object.keys(row).sort(),["component","context","edits","first","kind","label"]);
  assert.equal(row.kind,"autoRows");
  assert.equal(row.edits.length,1);
  const [{old,new:next}] = row.edits;
  assert.ok(old.length <= 4096 && next.length <= 4096);
  assert.equal(source.split(old).length,2);
  assert.equal(next.split("__ZHAN_ROWS__").length,2);
  const filled = next.replace("__ZHAN_ROWS__",String(max));
  const edited = source.replace(old,()=>filled);
  assert.equal(edited.split(filled).length,2);
  assert.equal(edited.replace(filled,()=>old),source);
  assert.deepEqual(unit(edited,ext).errors.map(d=>d.code),[]);
  assert.deepEqual(collect(edited,{},ext),[]);
  return edited;
}

const local = `import {useState as useField} from "react";
export function Log() {
  const [note, revise] = useField("");
  return <main aria-label="Journal"><h2>Record</h2>
    <textarea rows={1} aria-label="Field notes" placeholder="New observation"
      value={note} onChange={e => revise(e.currentTarget.value)}
      onKeyDown={e => { if (e.key === "Enter") publish(); }} />
    <button onClick={publish}>Save</button>
  </main>;
}`;

test("one reversible change preserves every other byte, including bindings and keyboard actions",()=>{
  for (const ext of ["tsx","jsx"]) for (const eol of ["\n","\r\n"]) {
    const source = local.replaceAll("\n",eol);
    const rows = collect(source,{},ext);
    assert.equal(rows.length,1);
    const [row] = rows;
    assert.equal(row.label,"Field notes");
    assert.equal(row.first,5);
    assert.equal(row.component,"Log");
    for (const word of ["New observation","Journal","Record","Save"]) assert.ok(row.context.includes(word));
    const next = apply(source,row,5,ext);
    assert.equal(next.replace(/rows=\{Math\.max\(1, [^}]+\)\}/,"rows={1}"),source);
  }
});

test("the isolated generated expression counts logical lines, preserving blanks and limiting allocation",()=>{
  // Only this fixed synthetic expression runs. Neither a component nor an event handler is evaluated.
  for (const [min,max] of [[1,4],[2,3],[3,12]]) {
    const source = local.replace("rows={1}","rows={"+min+"}");
    const edited = apply(source,collect(source)[0],max);
    const code = edited.match(/rows=\{([^}]+)\}/)[1];
    assert.ok(code.includes('text.split(/\\r\\n?|\\n/, '+max+').length'));
    const expr = new (require("node:vm").Script)(code);
    for (const [note,count] of [["",1],["x".repeat(4000),1],["a\nb",2],["x\r\ny\rz\n",4],
      ["\n\n",3],["\n".repeat(2000),2001],["back",1],[null,1],[{split(){assert.fail();}},1]])
      assert.equal(expr.runInNewContext({note}),Math.max(min,Math.min(max,count)));
  }
});

test("named callbacks, conditional renders, alternate React imports, and labels",()=>{
  const named = `import * as State from "react";
    export const Memo = function ({open}) {
      const [body,set] = State.useState<string>("start");
      function update(event) { set(event.target.value); }
      return <>{open && <form><label htmlFor="item">现场记录</label>
        <textarea id="item" rows = { 2 } value={body} onChange={update}></textarea></form>}</>;
    };`;
  const [row] = collect(named);
  assert.equal(row.label,"现场记录");
  assert.match(apply(named,row,6),/rows=\{Math.max\(2,/);
  const prop = 'const Panel = ({body,save}) => <label>Summary<textarea rows="3" value={body} onChange={e => save(e.target.value)}/></label>';
  assert.equal(collect(prop,{},"jsx")[0].label,"Summary");
  assert.match(apply(prop,collect(prop)[0],4),/rows=\{Math.max\(3,/);
  assert.equal(collect(named.replace("* as State","State"))[0].label,"现场记录");
});

test("strict TSX props still type-check without an ambient runtime helper",()=>{
  const sample = `interface String { split(pattern:RegExp,limit:number):{length:number} }
    interface RegExp {}
    declare const Math: { max(a:number,b:number):number };
    declare namespace JSX {
      interface IntrinsicElements {
        textarea:{ rows:number, placeholder:string, value:string, onChange:(e:{target:{value:string}})=>void }
      }
    }
    type Props = { entry:string, write:(s:string)=>void };
    const Caption = (props: Props) => <textarea placeholder="Caption" rows={2}
      value={props.entry} onChange={event => props.write(event.target.value)}/>;`;
  // The isolated inventory has no standard library and must reject local Math.
  const globals = sample.slice(0,sample.indexOf("type Props"));
  const source = sample.slice(globals.length);
  const [row] = collect(source);
  const edited = apply(source,row,9);
  for (const s of [source,edited]) {
    const {sf,program} = unit(globals+s);
    assert.deepEqual(program.getSemanticDiagnostics(sf).map(d => d.messageText),[]);
  }
  assert.deepEqual(collect(sample),[]);
  for (const type of ["number","string | null","unknown"])
    assert.deepEqual(collect(source.replace("entry:string","entry:"+type)),[]);
});

test("use only a uniquely associated visible heading or region as a fallback",()=>{
  const source = local.replace('aria-label="Field notes" placeholder="New observation"',"");
  assert.equal(collect(source)[0].label,"Journal");
  assert.equal(collect(source.replace('aria-label="Journal"',""))[0].label,"Record");
  const linked = source.replace("<h2>",'<h2 id="topic">').replace("<textarea",'<textarea aria-labelledby="topic"');
  assert.equal(collect(linked)[0].label,"Record");
  for (const sample of [
    linked.replace('<h2 id="topic">',"<h2>"),
    linked.replace("<textarea",'<span id="topic">Other</span><textarea'),
    source.replace("<textarea","<input/><textarea"),
    source.replace("<textarea","<textarea readOnly/><textarea"),
    source.replace('aria-label="Journal"',"").replace("<h2>Record</h2>",""),
  ]) assert.deepEqual(collect(sample),[]);
});

const pane = `export function Compose({data}) {
  return <>{data.open ? <section aria-label="通讯">
    <div><textarea placeholder={data.busy ? "等待" : data.place ? \`寄往\${data.place}…\` : "写一张明信片"}
      rows={1} value={data.draft} onChange={ev => data.update(ev.target.value)}/>
    <button aria-label="贴邮票" onClick={data.mail}>✉</button></div>
  </section> : null}</>;
}`;
const parent = `import {Compose as Box} from "./Entry";
import {useStore} from "./logic";
export function Page() {
  const state = useStore();
  const data = {...state,open:true};
  return <div><Box data={data}/></div>;
}`;
const logic = `import {useState} from "react";
export function useStore() {
  const [draft,update] = useState("");
  return {draft,update,mail};
}`;

test("trace a plain record to sibling hook state, keep display fragments out of the expression",()=>{
  const [row] = collect(pane,{parent,logic});
  assert.equal(row.label,"写一张明信片");
  for (const word of ["通讯","等待","寄往","贴邮票"]) assert.ok(row.context.includes(word));
  assert.doesNotMatch(row.context,/busy|place|mail/);
  const edited = apply(pane,row,7);
  assert.match(edited,/\(data\.draft\)\)\}/);
  assert.equal(edited.replace(/rows=\{[^}]+\}/,"rows={1}"),pane);
  assert.deepEqual(collect(pane),[]);
  for (const sample of [
    parent.replace("./logic","./other"),parent.replace("...state","...state,draft:override"),
    parent.replace("...state","...state,...rest"),parent.replace("<Box","<Box data={data}/><Box"),
    parent.replace("...state","...state,get draft(){return next()}"),
    parent.replace("return <div>","state.update = mail; return <div>"),
    parent.replace("return <div>","patch(data); return <div>"),
  ]) assert.deepEqual(collect(pane,{parent:sample,logic}),[]);
  for (const sample of [
    logic.replace('useState("")','useState(0)'), logic.replace("react","other"),
    logic.replace("draft,update,mail","draft,update:mail"),logic.replace("draft,update,mail","...rest,draft,update"),
  ]) assert.deepEqual(collect(pane,{parent,logic:sample}),[]);
  for (const expr of ["data = other;", "data.draft = next;", "Object.defineProperty(data,'draft',descriptor);"])
    assert.deepEqual(collect(pane.replace("return <>",expr+" return <>"),{parent,logic}),[]);
});

test("decline ambiguous, malformed, hidden, dynamic or uncontrolled fields",()=>{
  for (const attr of ["{...attrs}","readOnly","readonly","disabled={busy}","aria-readonly","hidden","inert",
    "defaultValue='x'","rows={1}","value={other}","ref={box}","style={{height:50}}","aria-label='Other'"])
    assert.deepEqual(collect(local.replace("<textarea","<textarea "+attr)),[],attr);
  for (const val of ["0","-1","12","1.5","0x2","count","two ? 2 : 1","1+1","next()","/*keep*/1"])
    assert.deepEqual(collect(local.replace("rows={1}","rows={"+val+"}")),[],val);
  for (const sample of [
    local.replace("rows={1}",""),local.replace("note}","other}"),local.replace("note}","note.trim()}"),
    local.replace("note}","obj?.note}"),local.replace("note}","pool[0]}"),local.replace("note}","(side(),note)}"),
    local.replace("onChange","onInput"), local.replace("revise(e","send(e"), local.replace("e.currentTarget","other.target"),
    local.replace("e => revise","revise => revise"),local.replace("Log()","Log(Math)"),
    local.replace("return <main","const Math = custom; return <main"),local.replace("useField(\"\")","useField([])"),
    local.replace("react","shim"),local.replace("<main","<main {...attrs}"),local.replace("Field notes","a\u200bb").replace('placeholder="New observation"',""),
    local.replace(" />"," >child</textarea>"),
    local.replace("<main","<Region").replace("</main>","</Region>"),
    local+"\n// __ZHAN_ROWS__",local+"\nfunction Bad( {",local.replace("note}","note + 1}"),
    local.replace("</main>",'<textarea placeholder="FIELD-NOTES" readOnly/></main>'),
    local.replace("<textarea","<textarea data-note={'__ZHAN_TRIGGER__'}"),
    local+"\n/* "+local.match(/<textarea[^]*?\/>/)[0]+" */",
  ]) assert.deepEqual(collect(sample),[],sample);
  assert.deepEqual(collect(local,{other:'const Duplicate=()=> <textarea aria-label="Field Notes" />'}),[]);
});
