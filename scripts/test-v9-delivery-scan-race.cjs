// Exercise the real hook with a deliberately delayed journal read.
// Run with node scripts/test-v9-delivery-scan-race.cjs.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const ts = require('typescript');
const filename = 'src/stage-e-genui/v9/useDeliveryBook.ts';
let source = fs.readFileSync(filename, 'utf8');
if (process.env.V9_TEST_PREVIOUS === '1') {
  const marker = '      epoch.current++;\n      show(old=>old.map(r=>r.stamp===stamp ? receipt : r));';
  assert.ok(source.includes(marker));
  source = source.replace(marker, '      show(old=>old.map(r=>r.stamp===stamp ? receipt : r));');
}
const js = ts.transpileModule(source, {compilerOptions: {module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022}}).outputText;

const slots = [], effects = [];
let index = 0, first = true;
const react = {
  useState(initial) {const i=index++; if(first) slots[i]=initial; return [slots[i], value=>{slots[i]=typeof value==='function'?value(slots[i]):value;}];},
  useRef(initial) {const i=index++; if(first) slots[i]={current:initial}; return slots[i];},
  useMemo(fn) {const i=index++; if(first) slots[i]=fn(); return slots[i];},
  useEffect(fn) {index++; if(first) effects.push(fn);},
  useLayoutEffect(fn) {index++; if(first) effects.push(fn);},
};
class Changed extends Error {}
class Waiting extends Error {}
class ConversationError extends Error {}
const a={stamp:'a',phase:'failed',due:Date.now()+120000,post:{requestId:'a',room:'a'}};
const b={stamp:'b',phase:'failed',due:Date.now()+120000,post:{requestId:'b',room:'b'}};
let items=[a,b], reads=0, release;
const journal={Changed,Waiting,phaseNote:{},pruneExpired:async()=>{},
  isPending:t=>t.phase==='failed', records:async()=>items.slice(),
  readJournal:async()=>{const snap=items.slice(); if(++reads===2) await new Promise(r=>release=r); return {active:snap,returned:[]};},
  transition:(t,phase)=>({...t,phase,stamp:t.stamp+'-new'}),
  writeTicket:async(_scope,next,prior)=>{assert.ok(items.includes(prior));items=items.map(t=>t===prior?next:t);return next;},
};
const testedModule={exports:{}};
const sandbox={module:testedModule,exports:testedModule.exports,require:name=>name==='react'?react:name==='./deliveryJournal'?journal:{ConversationError},
  navigator:{onLine:true},document:{hidden:false,addEventListener(){},removeEventListener(){}},
  window:{setTimeout(){return 1},addEventListener(){},removeEventListener(){}},clearTimeout(){},
  BroadcastChannel:class {postMessage(){} close(){}},Date,Symbol,Promise,globalThis:{indexedDB:{}},console};
vm.runInNewContext(js,sandbox,{filename});
const scope={box:'test'}, api={registered:async()=>true};
let pending=[],complete=[];
const handlers={pending:p=>pending.push(p.requestId),complete:p=>complete.push(p.requestId),issue:e=>{throw e;}};
function render(){index=0;const hook=testedModule.exports.useDeliveryBook(true,scope,api,handlers);first=false;return hook;}
const tick=()=>new Promise(r=>setImmediate(r));
(async()=>{
  render(); for(const effect of effects) effect(); await tick();
  let hook=render(); assert.equal(hook.entries.length,2);
  // Finishing a different ticket starts a second asynchronous snapshot read.
  await hook.finish(b.post,true); assert.equal(reads,2); assert.equal(typeof release,'function');
  pending=[]; hook=render(); await hook.inspect(a); hook=render();
  assert.equal(hook.entries.find(t=>t.post.requestId==='a').phase,'delivered');
  assert.deepEqual(complete,['a']);
  // Deliver the older snapshot after the manual confirmation.
  release(); await tick(); hook=render();
  assert.equal(hook.entries.find(t=>t.post.requestId==='a').phase,'delivered');
  assert.deepEqual(pending,[]);
  console.log('Delayed journal scan cannot restore a confirmed pending ticket.');
})().catch(e=>{console.error(e);process.exitCode=1;});
