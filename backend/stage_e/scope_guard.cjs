"use strict";

// No lib files or project modules are resolved. Recognize common ECMAScript
// and browser globals explicitly, independent of the Node host's globals.
const globals = new Set(`
  undefined NaN Infinity globalThis arguments eval isFinite isNaN parseFloat parseInt
  decodeURI decodeURIComponent encodeURI encodeURIComponent escape unescape
  Object Function Boolean Symbol Error AggregateError EvalError RangeError ReferenceError
  SyntaxError TypeError URIError Number BigInt Math Date String RegExp Array Map Set
  WeakMap WeakSet ArrayBuffer SharedArrayBuffer Atomics DataView JSON Promise Proxy
  Reflect FinalizationRegistry WeakRef Intl WebAssembly Uint8Array Uint8ClampedArray
  Int8Array Uint16Array Int16Array Uint32Array Int32Array Float16Array Float32Array
  Float64Array BigInt64Array BigUint64Array Iterator
  window self document navigator location history screen console performance
  localStorage sessionStorage indexedDB crypto customElements CSS visualViewport
  alert prompt confirm open close print focus blur matchMedia getComputedStyle
  requestAnimationFrame cancelAnimationFrame requestIdleCallback cancelIdleCallback
  setTimeout clearTimeout setInterval clearInterval queueMicrotask structuredClone
  addEventListener removeEventListener dispatchEvent postMessage getSelection
  scroll scrollBy scrollTo innerHeight innerWidth outerHeight outerWidth scrollX scrollY
  devicePixelRatio origin parent top frames opener atob btoa fetch
  AbortController AbortSignal Blob File FileList FileReader FormData Headers Request
  Response URL URLSearchParams TextEncoder TextDecoder Worker WebSocket EventSource
  BroadcastChannel MessageChannel MessagePort ReadableStream WritableStream
  TransformStream XMLHttpRequest Audio Image Option Notification DOMParser
  XMLSerializer DOMException Node NodeList Element HTMLElement Document DocumentFragment
  HTMLInputElement HTMLTextAreaElement HTMLSelectElement HTMLButtonElement HTMLFormElement
  HTMLCanvasElement HTMLImageElement HTMLVideoElement HTMLAudioElement SVGElement
  MutationObserver ResizeObserver IntersectionObserver Range DOMRect EventTarget
  Event CustomEvent KeyboardEvent MouseEvent PointerEvent TouchEvent FocusEvent
  InputEvent SubmitEvent DragEvent ClipboardEvent WheelEvent ClipboardItem
`.trim().split(/\s+/));

module.exports = function guard(ts, inspect, pairs) {
  function reference(n) {
    const p = n.parent;
    if (ts.isJsxOpeningElement(p) || ts.isJsxSelfClosingElement(p))
      return p.tagName === n && !ts.isIntrinsicJsxName(n.text);
    if (ts.isPropertyAccessExpression(p)) return p.expression === n;
    if (ts.isShorthandPropertyAssignment(p)) return true;
    if (ts.isMetaProperty(p) || ts.isDeclarationName(n)) return false;
    return ts.isInExpressionContext(n);
  }

  function scan(ext, source, baseline) {
    const {sf, checker, errors} = inspect(ext, source);
    const line = pos => sf.getLineAndCharacterOfPosition(pos).line + 1;
    if (errors.length) return {kind:"syntax", line:line(errors[0].start), name:"TS" + errors[0].code};
    const names = new Set(), duplicates = new Map();
    function issue(kind, n, name) {
      return {kind, line:line(n.getStart(sf)), name:name.slice(0,96)};
    }
    function visit(n) {
      if (ts.isJsxClosingElement(n) || ts.isTypeNode(n) && !ts.isExpressionWithTypeArguments(n)) return;
      if (ts.isJsxAttributes(n)) {
        const seen = new Set();
        for (const attr of n.properties) {
          if (!ts.isJsxAttribute(attr)) continue;
          const name = attr.name.getText(sf);
          if (seen.has(name)) {
            const key = n.parent.tagName.getText(sf) + ":" + name;
            const count = (duplicates.get(key) || 0) + 1;
            if (baseline && count > (baseline.duplicates.get(key) || 0))
              return issue("duplicate", attr.name, name);
            duplicates.set(key, count);
          }
          seen.add(name);
        }
      }
      if (ts.isIdentifier(n) && !globals.has(n.text) && reference(n)) {
        // Resolve only a lexical value or import alias. Looking up the symbol
        // of a shorthand key directly would find the property itself.
        const symbol = checker.resolveName(n.text,n,ts.SymbolFlags.Value | ts.SymbolFlags.Alias,false);
        if (!symbol || symbol.declarations?.every(ts.isTypeOnlyImportDeclaration)) {
          if (baseline && !baseline.names.has(n.text)) return issue("missing",n,n.text);
          names.add(n.text);
        }
      }
      return ts.forEachChild(n, visit);
    }
    return visit(sf) || (baseline ? {kind:"clean"} : {names,duplicates});
  }
  return pairs.map(([ext,before,after], index) => {
    const prior = scan(ext,before);
    return {index,...(prior.kind ? prior : scan(ext,after,prior))};
  });
};
