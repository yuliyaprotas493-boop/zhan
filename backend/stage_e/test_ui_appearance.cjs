"use strict";
const assert = require("node:assert/strict");
const test = require("node:test");
const ts = require("typescript/lib/typescript.js");
const extract = require("./ui_appearance.cjs");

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

// Fixtures are synthetic. No supplied project code is evaluated.
const cabin = {
  "memory.ts": `const slot = "reading.preferences";
const palettes = new Set(["light", "dark", "ink"]);
export function seed() {
  return { tint: "light", width: 3 };
}
export function restore() {
  const user = seed();
  try {
    const bytes = localStorage.getItem(slot);
    if (!bytes) return user;
    const value = JSON.parse(bytes);
    if (palettes.has(value.tint)) {
      user.tint = value.tint;
    }
    if (value.width) user.width = value.width;
    return user;
  } catch { return user; }
}
export function keep(value) {
  localStorage.setItem(slot, JSON.stringify(value));
}`,
  "signal.ts": `import {useState as remember, useEffect as after} from "react";
import {restore as read, keep as persist} from "./memory";
export function useReading() {
  const [settings, update] = remember(() => read());
  after(() => { persist(settings); }, [settings]);
  return { settings, update };
}`,
  "picker.tsx": `import {seed as defaults} from "./memory";
export function Ink({panel}) {
  return <article><div><span>调色板</span>
    {([["light","Day"],["dark","Night"],["ink","Ink"]] as const).map(([v,label]) =>
      <button key={v} type="button" className={panel.settings.tint === v ? "chosen" : ""}
        onClick={() => panel.update(prev => ({ ...prev, tint: v }))}>{label}</button>)}
  </div>
    <button onClick={() => panel.update(last => ({ ...last, width: 7 }))}>Resize</button>
    <button onClick={() => panel.update(defaults())}>Reset</button>
  </article>;
}`,
  "shell.tsx": `import {Ink as Selector} from "./picker";
import {useReading as useData} from "./signal";
export function Reader() {
  const data = useData();
  const displayed = { ...data, ready: true };
  return <article data-theme={data.settings.tint}><Selector panel={displayed} /></article>;
}`,
};

function apply(files, count=6) {
  const rows = inventory(files);
  assert.equal(rows.length,1);
  const [r] = rows;
  assert.equal(r.kind,"appearance");
  assert.equal(r.label,"调色板");
  assert.equal(r.context,"Day Night Ink");
  const next = {...files};
  assert.equal(r.edits.length,count);
  for (const {index,old,new:code} of r.edits) {
    const name = Object.keys(files)[index];
    assert.ok(old.length<=3000 && code.length<=3000);
    assert.equal(files[name].split(old).length,2);
    next[name] = next[name].replace(old,()=>code);
  }
  assert.deepEqual(inventory(next),[]);
  return next;
}

function replace(path,before,after) {
  assert.ok(cabin[path].includes(before));
  return {...cabin,[path]:cabin[path].replace(before,after)};
}

test("different modules, identifiers, option labels, aliases, CRLF and prop forwarding",()=>{
  apply(cabin);
  apply(replace("picker.tsx","panel.update(defaults())","undefined"),5);
  const variant = replace("shell.tsx","panel={displayed}","panel={data}");
  const renamed = Object.fromEntries(Object.entries(variant).reverse().map(([k,v])=>[
    k.replace("memory","disk"),v.replaceAll("./memory","./disk").replaceAll("tint","scheme")
      .replaceAll("settings","appearance").replaceAll("update","revise").replaceAll("\n","\r\n")]));
  const output = apply(renamed);
  assert.ok(Object.values(output).every(s=>!/(?<!\r)\n/.test(s)));
});

test("no proposal with missing, unrelated, ambiguous or unverified facts",()=>{
  for (const [name,before,after] of [
    ["picker.tsx","onClick","onMouseEnter"],
    ["picker.tsx","panel.update","panel.other"],
    ["picker.tsx","tint: v","tint: label"],
    ["picker.tsx","<button","<button hidden"],
    ["picker.tsx","panel.update(defaults())","panel.update(custom())"],
    ["picker.tsx","onClick={() => panel.update(defaults())}","onFocus={() => panel.update(defaults())}"],
    ["picker.tsx","...last, width: 7","width: 7"],
    ["picker.tsx",'"light"','"yellow"'],
    ["shell.tsx","data.settings.tint","data.settings.width"],
    ["shell.tsx","ready: true","update: () => false"],
    ["shell.tsx","<Selector panel={displayed} />","<Selector panel={displayed} /><Selector panel={data} />"],
    ["signal.ts","persist(settings)","persist({ ...settings })"],
    ["signal.ts",'from "react"','from "alternative"'],
    ["signal.ts","[settings]","[]"],
    ["memory.ts","setItem(slot,",'setItem("other",'],
    ["memory.ts","JSON.parse(bytes)","JSON.parse(foo)"],
    ["memory.ts","palettes.has(value.tint)","true"],
    ["memory.ts","user.tint = value.tint","user.tint = value.width"],
    ["memory.ts",'new Set(["light", "dark", "ink"])','new Set(["light", "dark"])'],
    ["memory.ts","const slot","const window = {}; const slot"],
    ["memory.ts","const slot","/* prefers-color-scheme */ const slot"],
    ["memory.ts","const slot","const slot = ; const slot"],
  ]) assert.deepEqual(inventory(replace(name,before,after)),[],before);
});

// Exercise the generated hook and actual picker callbacks from the fixed
// fixture. Simulate React's functional setters, effect dependencies and cleanup.
function mount(files, saved, dark) {
  const listeners = new Set(), effects = [];
  const media = {matches:dark, addEventListener:(name,f)=>listeners.add(f), removeEventListener:(name,f)=>listeners.delete(f)};
  const store = {getItem:key=>saved[key], setItem:(key,value)=>{saved[key]=value;}};
  let state, index;
  const react = {
    useState:init=>[state??=init(), fn=>{state=typeof fn==="function" ? fn(state) : fn;}],
    useEffect:(fn,deps)=>{
      const i = index++;
      if (effects[i]?.deps[0]===deps[0]) return;
      effects[i]?.cleanup?.();
      effects[i] = {deps,cleanup:fn()};
    },
    createElement:(tag,props,...children)=>({tag,props,children}),
  };
  const modules = {react};
  for (const fileName of ["memory.ts","signal.ts","picker.tsx"]) {
    const js = ts.transpileModule(files[fileName], {fileName,compilerOptions:{
      module:ts.ModuleKind.CommonJS,target:ts.ScriptTarget.ES2022,jsx:ts.JsxEmit.React,
    }}).outputText;
    const exports = {};
    new Function("exports","require","localStorage","window","React",js)(
      exports,name=>modules[name],store,{matchMedia:()=>media},react);
    modules["./"+fileName.split(".")[0]] = exports;
  }
  function render() {
    index = 0;
    return modules["./signal"].useReading();
  }
  const read = () => render().settings.tint;
  return {read,listeners,
    toggle(v) { media.matches=v; for (const fn of [...listeners]) fn(); return read(); },
    choose(i) {
      const panel = render();
      modules["./picker"].Ink({panel}).children[0].children[1][i].props.onClick();
      return read();
    },
    resize() { modules["./picker"].Ink({panel:render()}).children[1].props.onClick(); return read(); },
    reset() { modules["./picker"].Ink({panel:render()}).children[2].props.onClick(); return read(); },
    stop() { effects.forEach(e=>e.cleanup?.()); },
  };
}

test("before and after, live changes, unrelated preference, remount, same-color click and cleanup",()=>{
  const original = mount(cabin,{},false);
  assert.equal(original.read(),"light");
  assert.equal(original.toggle(true),"light");
  const files = apply(cabin), saved = {};
  let app = mount(files,saved,true);
  assert.equal(app.read(),"dark");
  assert.equal(app.toggle(false),"light");
  assert.equal(app.resize(),"light");
  assert.equal(app.toggle(true),"dark");
  assert.deepEqual(JSON.parse(saved["reading.preferences"]),{width:7});
  app.stop();
  assert.equal(app.listeners.size,0);
  app = mount(files,saved,false);
  assert.equal(app.read(),"light");
  assert.equal(app.toggle(true),"dark");
  const stale = [...app.listeners][0];
  assert.equal(app.choose(1),"dark");
  assert.equal(app.listeners.size,0);
  app.toggle(false);
  stale();
  assert.equal(app.read(),"dark");
  assert.deepEqual(JSON.parse(saved["reading.preferences"]),{width:7,tint:"dark"});
  for (const [index,tint] of ["light","dark","ink"].entries()) {
    assert.equal(app.choose(index),tint);
    assert.equal(app.toggle(false),tint);
    app.stop();
    app = mount(files,saved,tint!=="dark");
    assert.equal(app.read(),tint);
    assert.equal(app.listeners.size,0);
    assert.equal(app.toggle(true),tint);
    assert.equal(app.toggle(false),tint);
  }
});

test("existing explicit values win, malformed or unrecognized values do not lock automatic mode",()=>{
  const files = apply(cabin);
  for (const [saved,expected] of [['{"tint":"light"}',"light"],['{"tint":"ink"}',"ink"],
    ['{"tint":"invalid"}',"dark"],["corrupt","dark"]]) {
    const app = mount(files,{"reading.preferences":saved},true);
    assert.equal(app.read(),expected);
    assert.equal(app.toggle(false),expected==="dark"?"light":expected);
  }
});

test("partial updates preserve explicit selection, only full reset restores live following",()=>{
  const files = apply(cabin), saved = {};
  const app = mount(files,saved,true);
  assert.equal(app.choose(2),"ink");
  assert.equal(app.resize(),"ink");
  assert.equal(app.toggle(false),"ink");
  assert.deepEqual(JSON.parse(saved["reading.preferences"]),{tint:"ink",width:7});
  assert.equal(app.toggle(true),"ink");
  assert.equal(app.reset(),"dark");
  assert.equal(app.listeners.size,1);
  assert.equal(app.resize(),"dark");
  assert.equal(app.reset(),"dark");
  assert.deepEqual(JSON.parse(saved["reading.preferences"]),{width:3});
  assert.equal(app.toggle(false),"light");
  app.stop();
  assert.equal(app.listeners.size,0);
});
