"use strict";
const test = require("node:test");
const assert = require("node:assert/strict");
const ts = require("typescript/lib/typescript.js");
const extract = require("./ui_focus.cjs");

function parse(source,ext = "tsx") {
  const file = "unit."+ext;
  const sf = ts.createSourceFile(file,source,ts.ScriptTarget.Latest,true);
  const options = {noResolve:true,noLib:true,types:[],allowJs:true,noEmit:true,jsx:ts.JsxEmit.Preserve};
  const host = {
    getSourceFile:name => name === file ? sf : undefined,
    getCurrentDirectory:() => "/", getDefaultLibFileName:() => "",
    getCanonicalFileName:name => name, useCaseSensitiveFileNames:() => true,
    fileExists:() => false, readFile:() => undefined, getNewLine:() => "\n",
    writeFile:() => assert.fail("unexpected emit"),
  };
  const program = ts.createProgram([file],options,host);
  const checker = program.getTypeChecker(), errors = [...program.getSyntacticDiagnostics(sf),...sf.bindDiagnostics];
  assert.deepEqual(errors.map(d => d.code),[]);
  return {sf,checker,errors};
}

function collect(source,others = {},ext = "tsx") {
  const first = parse(source,ext), rows = [];
  const units = [first,...Object.values(others).map(s => parse(s))];
  const links = Object.fromEntries(Object.keys(others).map((name,i) => ["./"+name,i+1]));
  units.forEach(u => { u.links = {...links,"./Editor":0}; });
  extract(ts,first.sf,first.checker,r => rows.push(r),units);
  return rows;
}

function apply(source,row,ext = "tsx") {
  assert.equal(row.kind,"keyFocus");
  assert.ok(row.edits.length <= 6);
  for (const {old,new:replacement} of row.edits) {
    assert.equal(source.split(old).length,2);
    assert.ok(old.length <= 4096 && replacement.length <= 4096);
    source = source.replace(old,() => replacement);
  }
  assert.equal(source.split("__ZHAN_TRIGGER__").length,2);
  const edited = source.replace("__ZHAN_TRIGGER__",JSON.stringify("/"));
  assert.deepEqual(collect(edited,{},ext),[]);
  return edited;
}

// Cases use synthetic component fixtures. All project inputs are parsed, never executed.
const simple = `import {useState as store} from "react";
export const Notes = () => {
  const [body, change] = store("");
  return <section aria-label="Draft">
    <textarea placeholder="Your note" value={body} onChange={e => change(e.target.value)} />
  </section>;
};`;

const reveal = `import {useState} from "react";
export function Catalog() {
  const [shown,reveal] = useState(false);
  const [words,edit] = useState("");
  return <>
    <button type="button" onClick={() => reveal(true)}>筛选</button>
    {shown && <input type="search" aria-label="快速定位" value={words}
      onChange={e => edit(e.currentTarget.value)} onKeyDown={e => { if(e.key === "Enter") select(); }} />}
  </>;
}`;

const pane = `import {useRef} from "react";
export function Editor({store}) {
  return <>
    {store.phase === "home" || store.phase === "help" ?
      <button type="button" aria-label="资料库" ref={store.origin} onClick={store.browse}/> : null}
    {store.phase === "lookup" ?
      <aside aria-label="已保存">
        {store.selected !== null && store.allowed ? <Details/> : <>
          <input type="search" aria-label="检索摘要" value={store.term}
            onKeyDown={e => { if(e.key === "ArrowDown") store.next(); }}
            onChange={e => store.rename(e.currentTarget.value)} />
        </>}
      </aside> : null}
  </>;
}`;

const parent = `import {Editor as Panel} from "./Editor";
import {useLibrary} from "./logic";
export function App() {
  const state = useLibrary();
  const store = {...state, count:1};
  return <div><Panel store={store}/></div>;
}`;
const logic = `import {useState,useRef,useEffect} from "react";
export function useLibrary() {
  const [phase,go] = useState("home");
  const [selected,pick] = useState(null);
  const [term,rename] = useState("");
  const [chapter,jump] = useState("intro");
  const history = useRef(null);
  const origin = useRef(null);
  const browse = () => {
    history.current = {chapter, restoring:false};
    pick(null);
    go("lookup");
  };
  useEffect(() => {
    const handle = (e) => {
      if (e.key !== "Escape" || e.defaultPrevented) return;
      go("home");
    };
    window.addEventListener("keydown",handle);
    return () => window.removeEventListener("keydown",handle);
  },[]);
  return {phase,selected,term,rename,browse,origin};
}`;

test("controlled mounted textarea and state-gated search retain existing keys and line endings", () => {
  for (const [sample,component,label,context] of [
    [simple,"Notes","Your note","Draft"],
    [reveal,"Catalog","快速定位","筛选"],
    [reveal.replaceAll("Catalog","Glossary").replaceAll("reveal","display")
      .replaceAll("shown","active").replaceAll("快速定位","Find a word"),"Glossary","Find a word","筛选"],
  ]) {
    for (const ext of ["tsx","jsx"]) {
      const source = sample.replaceAll("\n","\r\n");
      const rows = collect(source,{},ext);
      assert.equal(rows.length,1);
      const [row] = rows;
      assert.equal(row.component,component);
      assert.equal(row.label,label);
      assert.equal(row.context,context);
      assert.equal(row.first,source.slice(0,source.indexOf(label)).split("\n").length);
      const next = apply(source,row,ext);
      assert.doesNotMatch(next,/(?<!\r)\n|\.click\(|\.submit\(|stopPropagation|autoFocus|fetch\(/);
      if (sample !== simple) assert.ok(next.includes('onKeyDown={e => { if(e.key === "Enter") select(); }}'));
      assert.equal(next.match(/window\.addEventListener/g).length,1);
      assert.equal(next.match(/window\.removeEventListener/g).length,1);
    }
  }
});

test("sibling hook, unique parent and exact ref and state writes support a conditional field", () => {
  const rows = collect(pane,{parent,logic});
  assert.equal(rows.length,1);
  const [row] = rows;
  assert.equal(row.label,"检索摘要");
  assert.equal(row.context,"资料库 已保存");
  const edited = apply(pane,row);
  assert.match(edited,/store\.browse\(\);/);
  assert.match(edited,/store\.phase === "home"/);
  assert.ok(edited.includes('ref={store.origin} onClick={store.browse}'));
  assert.ok(edited.includes('onKeyDown={e => { if(e.key === "ArrowDown") store.next(); }}'));
  assert.doesNotMatch(edited,/\.click\(|\.submit\(|stopPropagation|autoFocus|fetch\(/);
});

test("do not infer opening authority from names, partial paths, or an unchecked handler", () => {
  assert.deepEqual(collect(pane),[]);
  assert.deepEqual(collect(pane,{logic}),[]);
  assert.deepEqual(collect(pane,{parent,unrelated:logic}),[]);
  for (const source of [
    parent.replace("...state","...state, browse:send"),
    parent.replace("...state","...state,...extra"),
    parent.replace("...state","...other"),
    parent.replace("<Panel","<Panel store={store}/><Panel"),
    parent.replace("store={store}","store={unrelated}"),
    parent.replace("./Editor","./Other"),
    parent.replace("<div>",'<div onFocus={send}>'),
  ]) assert.deepEqual(collect(pane,{parent:source,logic}),[],source);
  for (const source of [
    logic.replace('"lookup"','"other"'),
    logic.replace("pick(null);",""),
    logic.replace("pick(null);","send(); pick(null);"),
    logic.replace("pick(null);","pick(selected);"),
    logic.replace("chapter, restoring:false","chapter, restoring:post()"),
    logic.replace("from \"react\"","from \"fake\""),
    logic.replace("rename,browse,origin","rename,browse:post,origin"),
    logic.replace("Escape","/"),
  ]) assert.deepEqual(collect(pane,{parent,logic:source}),[],source);
});

test("reject unsupported targets and conflicts, including targets outside this component", () => {
  for (const key of ["disabled","readOnly","hidden","inert","contentEditable","aria-disabled","ref={other}",
    'onFocus={submit}','onBlurCapture={send}','{...rest}','aria-label="Duplicate"','aria-keyshortcuts="/"'])
    assert.deepEqual(collect(reveal.replace("<input","<input "+key)),[],key);
  for (const sample of [
    reveal.replace('type="button"','type="submit"'),
    reveal.replace('type="search"','type="password"'),
    reveal.replace("value={words}","defaultValue={words}"),
    reveal.replace("value={words}","value={shown}"),
    reveal.replace("edit(e.currentTarget.value)","send(e.currentTarget.value)"),
    reveal.replace("reveal(true)","{send();reveal(true)}"),
    reveal.replace("reveal(true)","reveal(false)"),
    reveal.replace("reveal(true)","other(true)"),
    reveal.replace("return <>","if (busy) return null; return <>"),
    reveal.replace("Catalog()","Catalog(window)"),
    reveal.replace("<>","<Container>").replace("</>","</Container>"),
    reveal.replace("shown &&","check() &&"),
    reveal.replace("</>",'<input aria-label="快速定位" /></>'),
    reveal+'\nwindow.addEventListener("keydown",onPress)',
    reveal+'\nwindow.onkeydown = fire',
    reveal+'\ndocument.addEventListener("focusin", send)',
    reveal+'\nwindow.addEventListener("focus", send, true)',
    simple.replace("<section",'<section role="dialog"'),
    simple.replace("<section",'<section onFocusCapture={send}'),
    simple.replace("onChange","onInput"),
    simple.replace("Your note","Your\u200bnote"),
  ]) assert.deepEqual(collect(sample),[],sample);
  assert.deepEqual(collect(simple,{other:'function Example(){ return <input aria-label="YOUR NOTE"/>; }'}),[]);
});

test("reject mutation of a proven prop and hidden local actions", () => {
  for (const mutation of ["store.browse = send;", "state.browse = send;", "patch(store);", "store['browse'] = send;"])
    assert.deepEqual(collect(pane,{parent:parent.replace("return <div>",mutation+" return <div>"),logic}),[]);
  for (const mutation of ["useEffect(() => { if(shown) send(); }, [shown]);", "const hidden = useCommand(shown);"])
    assert.deepEqual(collect(reveal.replace("return <>",mutation+"return <>")),[]);
  assert.deepEqual(collect(reveal.replaceAll("reveal","event")),[]);
  assert.deepEqual(collect(reveal.replace("value={words}","value={undefined}")),[]);
});

// Execute only the newly generated hook body from this fixed synthetic test.
// The DOM double uses separate commits to catch premature focus, delayed
// focus theft, duplicate listeners and unconditional focus on normal clicks.
test("a plain key opens once and focuses only the next eligible commit", () => {
  const source = apply(reveal,collect(reveal,{},"jsx")[0],"jsx");
  const effect = source.slice(source.indexOf("const keyFocusId"),source.indexOf("const [shown"));
  let pending = {current:false}, triggerCount = 0, focusCount = 0, listener, cleanup;
  let choices = [], overlay = false, disabled = false, hidden = false, inert = false;
  class HTMLButtonElement {
    type = "button";
    matches(s) { return s === ":disabled" && disabled; }
    closest() { return inert; }
    checkVisibility() { return !hidden; }
    getBoundingClientRect() { return {left:0,top:0,width:12,height:10}; }
    contains(top) { return this === top; }
    getAttribute() { return "unique"; }
  }
  const trigger = new HTMLButtonElement();
  const field = Object.assign(Object.create(trigger),{focus(){ focusCount++; }});
  const body = {closest:()=>false,isContentEditable:false};
  let covered = false;
  const document = {body,activeElement:body,querySelector:()=>overlay,querySelectorAll:()=>choices,
    elementFromPoint:(x,y)=>x === 6 && y === 5 && !covered ? choices[0] : body};
  const window = {
    addEventListener(key,fn) { assert.equal(key,"keydown"); assert.equal(listener,undefined); listener=fn; },
    removeEventListener(key,fn) { assert.equal(key,"keydown"); assert.equal(listener,fn); listener=undefined; },
  };
  const environment = {
    HTMLButtonElement,document,window,useKeyFocusId:()=>"unique",
    useKeyFocusLayout:fn=>{cleanup=fn();},reveal:opened=>{assert.equal(opened,true); triggerCount++;},
  };
  function render(shown) {
    cleanup?.();
    choices = [shown ? field : trigger];
    require("node:vm").runInNewContext(effect,{...environment,shown,
      useKeyFocusRef:value=>value === false ? pending : {current:shown ? field : null}});
  }
  function press(args={},accepted=false) {
    let prevented = false;
    listener({key:"/",isTrusted:true,cancelable:true,target:body,preventDefault(){prevented=true;},...args});
    assert.equal(prevented,accepted);
  }
  render(false);
  for (const key of ["isComposing","altKey","shiftKey","ctrlKey","metaKey","repeat","defaultPrevented"])
    press({[key]:true});
  for (const arg of [{key:"Escape"},{keyCode:229},{isTrusted:false},{target:field},{cancelable:false}]) press(arg);
  document.activeElement=field; press(); document.activeElement=body;
  body.isContentEditable=true; press(); body.isContentEditable=false;
  overlay=true; press(); overlay=false;
  covered=true; press(); covered=false;
  disabled=true; press(); disabled=false;
  hidden=true; press(); hidden=false;
  inert=true; press(); inert=false;
  choices=[trigger,trigger]; press(); choices=[trigger];
  assert.equal(triggerCount,0);
  press({},true); press();
  assert.equal(triggerCount,1);
  assert.equal(focusCount,0);
  render(true);
  assert.equal(focusCount,1);
  render(true);
  field.readOnly=true; press(); field.readOnly=false;
  assert.equal(focusCount,1);
  press({},true);
  assert.equal(focusCount,2);
  render(false); render(true);
  assert.equal(focusCount,2);
  render(false); press({},true);
  overlay=true; render(true); overlay=false; render(true);
  assert.equal(focusCount,2);
  cleanup();
  assert.equal(listener,undefined);
});

test("global key ownership is conservative, existing field-level handlers remain untouched", () => {
  const esc = 'window.addEventListener("keydown", e => { if(e.key !== "Escape") return; close(); });';
  assert.equal(collect(reveal,{global:esc}).length,1);
  for (const action of [
    esc.replace("Escape","/"), esc.replace("Escape","z"),
    'window["addEventListener"]("keydown", send);',
    'const listen = document.addEventListener; listen("keydown", send);',
    'document.addEventListener(eventType, send);',
    'document["onkeydown"] = send;',
    'window.addEventListener("keyup", e => { if(e.key === "/") select(); });',
  ]) assert.deepEqual(collect(reveal,{global:action}),[],action);
});
