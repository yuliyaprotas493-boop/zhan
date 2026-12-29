"use strict";

// Source only. The optional batch contains isolated compiler trees and a table
// of unambiguous sibling imports. No project module is loaded or executed.
module.exports = function focus(ts, sf, checker, emit, units = [{sf,checker}]) {
  const K = ts.SyntaxKind, text = sf.text;
  const marker = "data-key-focus";
  if (!/<(?:textarea|input)\b/.test(text)) return;
  const one = list => list?.length === 1 ? list[0] : undefined;
  const id = n => n && ts.isIdentifier(n) ? n.text : "";
  const named = n => /^[$A-Z_a-z][$\w]*$/.test(id(n));
  const str = n => n && ts.isStringLiteralLike(n) ? n.text : null;
  const bare = n => n && ts.isParenthesizedExpression(n) ? bare(n.expression) : n;
  const member = n => n && ts.isPropertyAccessExpression(n) && !n.questionDotToken && named(n.name);
  const head = n => ts.isJsxElement(n) ? n.openingElement : n;
  const jsx = n => ts.isJsxSelfClosingElement(n) || ts.isJsxElement(n);
  const tag = n => id(head(n).tagName);
  const attrs = n => head(n).attributes.properties;
  const attr = (n,k) => attrs(n).find(a => id(a.name) === k);
  function value(n,k) {
    const v = attr(n,k)?.initializer;
    return v && ts.isJsxExpression(v) ? bare(v.expression) : v;
  }
  function caption(n) {
    const label = str(value(n,attr(n,"aria-label") ? "aria-label" : "placeholder"))?.trim();
    return label && label.length <= 80 && !/[\p{C}]|&[#\w]+;/u.test(label) ? label.replace(/\s+/gu," ") : "";
  }
  const norm = s => s.normalize("NFKC").toLowerCase().replace(/[\s\p{P}]/gu,"");
  const files = new Map(units.map(u => [u.sf,u]));
  const file = n => files.get(n.getSourceFile());
  const symbol = n => file(n).checker.resolveName(id(n),n,ts.SymbolFlags.Value | ts.SymbolFlags.Alias,false);
  const decl = n => id(n) && one(symbol(n)?.declarations);
  const simpleBinding = e => ts.isBindingElement(e) && named(e.name) && !e.dotDotDotToken && !e.initializer && !e.propertyName;
  function local(n,owner) {
    const d = decl(n);
    return d && ts.isVariableDeclaration(d) && (d.parent.flags & ts.NodeFlags.Const) &&
      d.parent.parent.parent === owner.body && bare(d.initializer);
  }
  function imported(n) {
    const d = decl(n);
    if (!d || !ts.isImportSpecifier(d) || ts.isTypeOnlyImportDeclaration(d)) return;
    const path = str(d.parent.parent.parent.moduleSpecifier);
    const links = file(n).links;
    return {path,name:id(d.propertyName || d.name),unit:links && Object.hasOwn(links,path) ? units[links[path]] : null};
  }
  const react = (call,name) => {
    if (!call || !ts.isCallExpression(call) || call.questionDotToken) return false;
    const spec = imported(call.expression);
    return spec?.path === "react" && spec.name === name;
  };
  function state(n,owner,index) {
    const d = decl(n);
    if (!d || !ts.isBindingElement(d) || !ts.isArrayBindingPattern(d.parent)) return;
    const binding = d.parent.parent, pair = d.parent.elements;
    if (pair.length !== 2 || pair[index] !== d || !pair.every(simpleBinding) ||
        !ts.isVariableDeclaration(binding) || !(binding.parent.flags & ts.NodeFlags.Const) ||
        binding.parent.parent.parent !== owner.body || !react(binding.initializer,"useState")) return;
    return {key:pair[0],set:pair[1],initial:one(binding.initializer.arguments)};
  }
  function result(fn) {
    if (!fn?.body || !ts.isBlock(fn.body) || fn.modifiers?.some(x => x.kind === K.AsyncKeyword) || fn.asteriskToken) return;
    const body = fn.body.statements, end = body.at(-1);
    if (end && ts.isReturnStatement(end) && body.slice(0,-1).every(s =>
      ts.isVariableStatement(s) || ts.isExpressionStatement(s) || ts.isFunctionDeclaration(s)))
      return bare(end.expression);
  }
  function exported(fn) {
    return fn?.modifiers?.some(x => x.kind === K.ExportKeyword) &&
      !fn.modifiers.some(x => x.kind === K.DefaultKeyword);
  }

  // A global listener may already own a printable key. Only a leading
  // negative guard for a known non-printable key proves it is unrelated.
  function excludesPrint(n) {
    if (id(n)) {
      const d = decl(n);
      n = d && ts.isVariableDeclaration(d) && d.parent.flags & ts.NodeFlags.Const ? bare(d.initializer) : d;
    }
    if (!n || !(ts.isArrowFunction(n) || ts.isFunctionDeclaration(n)) || !n.body || !ts.isBlock(n.body)) return false;
    const first = n.body.statements[0], p = one(n.parameters);
    if (!p || !named(p.name) || !first || !ts.isIfStatement(first) || !ts.isReturnStatement(first.thenStatement) ||
        first.thenStatement.expression) return false;
    let guard = bare(first.expression);
    while (ts.isBinaryExpression(guard) && guard.operatorToken.kind === K.BarBarToken) guard = bare(guard.left);
    return ts.isBinaryExpression(guard) && guard.operatorToken.kind === K.ExclamationEqualsEqualsToken &&
      member(guard.left) && id(guard.left.name) === "key" && decl(guard.left.expression) === p &&
      /^(Escape|Enter|Tab|Arrow(?:Left|Right|Up|Down))$/.test(str(guard.right));
  }
  const labels = new Map(), sites = [];
  function inventory(n) {
    if (jsx(n)) {
      if (/^(input|textarea)$/.test(tag(n))) {
        const label = norm(caption(n));
        if (label) labels.set(label,(labels.get(label) || 0)+1);
      } else if (/^[A-Z]/.test(tag(n))) sites.push(n);
      if (attr(n,"aria-keyshortcuts") || attr(n,"accessKey")) return true;
    }
    if (ts.isCallExpression(n)) {
      const call = bare(n.expression);
      const method = ts.isElementAccessExpression(call) ? str(call.argumentExpression) : id(call) || id(call.name);
      const event = str(n.arguments[0]);
      if (method === "addEventListener" && (event === null || event === "focusin" ||
          event === "focus" && n.arguments.length > 2) ||
          /^key(?:down|press|up)$/.test(event) && method !== "removeEventListener" &&
          (method !== "addEventListener" || !excludesPrint(n.arguments[1]))) return true;
    }
    if (/^(?:useKeyFocus(?:Ref|Id|Layout)|keyFocus(?:Field|Id|Pending))$/.test(id(n))) return true;
    if (/^onkey(?:down|press|up)$/.test(ts.isElementAccessExpression(n) ? str(n.argumentExpression) : id(n))) return true;
    return ts.forEachChild(n,inventory);
  }
  if (units.some(u => u.errors?.length || u.sf.parseDiagnostics.length || u.sf.bindDiagnostics?.length ||
      u.sf.text.toLowerCase().includes(marker) || u.sf.text.includes("__ZHAN_TRIGGER__") || inventory(u.sf))) return;

  // Before following an object through the render, rule out reassignment,
  // mutation and calls taking an alias of the model, including computed keys.
  function plainUses(owner,name) {
    const d = decl(name);
    function conflict(n) {
      if (id(n) === id(name) && decl(n) === d) {
        const p = n.parent;
        if (p === d || p.name === n && (ts.isJsxAttribute(p) || ts.isPropertyAccessExpression(p)) ||
            ts.isJsxExpression(p) && ts.isJsxAttribute(p.parent) ||
            ts.isSpreadAssignment(p) && p.expression === n) return false;
        if (!member(p) || p.expression !== n) return true;
        const use = p.parent;
        if (ts.isDeleteExpression(use) || ts.isPostfixUnaryExpression(use) ||
            ts.isBinaryExpression(use) && use.left === p &&
            use.operatorToken.kind >= K.FirstAssignment && use.operatorToken.kind <= K.LastAssignment) return true;
      }
      return ts.forEachChild(n,conflict);
    }
    return !conflict(owner.body);
  }
  // Follow a single named import into a direct JSX use. Prove the prop is
  // a fresh object spread from one local hook, with no overrides of the
  // relevant fields. A matching function name alone is never evidence.
  function model(fn,base) {
    const param = one(fn.parameters);
    if (!param || !ts.isObjectBindingPattern(param.name) || param.initializer || !exported(fn)) return;
    const part = one(param.name.elements);
    if (!part || !simpleBinding(part) || decl(base) !== part) return;
    const use = one(sites.filter(n => {
      const spec = imported(head(n).tagName);
      return spec?.unit?.sf === sf && spec.name === id(fn.name);
    }));
    if (!use || !ts.isJsxSelfClosingElement(use) || attrs(use).length !== 1) return;
    const host = ts.findAncestor(use,ts.isFunctionLike);
    if (!host || !result(host) || path(use,result(host),true)?.guards.length !== 0) return;
    const prop = value(use,id(base)), obj = local(prop,host);
    if (!obj || !ts.isObjectLiteralExpression(obj) || !plainUses(host,prop) || !plainUses(fn,base)) return;
    const [spread,...rest] = obj.properties;
    if (!spread || !ts.isSpreadAssignment(spread) || !rest.every(p =>
      (ts.isShorthandPropertyAssignment(p) || ts.isPropertyAssignment(p)) && named(p.name))) return;
    const call = local(spread.expression,host);
    if (!call || !ts.isCallExpression(call) || call.questionDotToken || !plainUses(host,spread.expression)) return;
    const spec = imported(call.expression);
    if (!spec?.unit || !/^use[A-Z]/.test(spec.name)) return;
    const hook = one(spec.unit.sf.statements.filter(s => ts.isFunctionDeclaration(s) && id(s.name) === spec.name));
    const out = result(hook);
    if (!exported(hook) || !out || !ts.isObjectLiteralExpression(out) ||
        out.properties.some(p => !(ts.isShorthandPropertyAssignment(p) || ts.isPropertyAssignment(p)) || !named(p.name))) return;
    return {
      owner:hook,
      resolve(n) {
        if (!member(n) || decl(n.expression) !== part || rest.some(p => id(p.name) === id(n.name))) return;
        const field = one(out.properties.filter(p => id(p.name) === id(n.name)));
        return field && ts.isShorthandPropertyAssignment(field) && field.name;
      },
    };
  }

  // Only a direct JSX path can establish the exact gates controlling mount.
  // No mapped elements, render props, component wrappers or spread attributes.
  function path(n,root,childComponent = false) {
    const guards = [], context = [], leaf = n;
    for (;;) {
      if (jsx(n) && !(childComponent && n === leaf)) {
        const keys = attrs(n).map(a => id(a.name));
        if (!/^(?:div|section|main|aside|header|footer|nav|article|span|label|form|input|button|textarea)$/.test(tag(n)) ||
            new Set(keys).size !== keys.length || keys.some(k => !k ||
              /^(hidden|inert|disabled|readOnly|aria-(?:hidden|disabled|readonly|modal|labelledby)|style|autoFocus|contentEditable|on(?:Focus|Blur).*|dangerouslySetInnerHTML|popover|form)$/i.test(k)) ||
            attr(n,"role") && !/^(?:search|searchbox|textbox|group|region|navigation)$/.test(str(value(n,"role")))) return;
        if (caption(n)) context.push(caption(n));
      }
      if (n === root) return {guards:guards.reverse(),context};
      const p = n.parent;
      if (ts.isConditionalExpression(p) && p.condition !== n)
        guards.push({test:bare(p.condition),positive:p.whenTrue === n});
      else if (ts.isBinaryExpression(p) && p.operatorToken.kind === K.AmpersandAmpersandToken && p.right === n)
        guards.push({test:bare(p.left),positive:true});
      else if (!(ts.isJsxElement(p) || ts.isJsxFragment(p) || ts.isParenthesizedExpression(p) ||
                 ts.isJsxExpression(p) && !p.dotDotDotToken)) return;
      n = p;
    }
  }
  const primitive = n => n?.kind === K.TrueKeyword ? true : n?.kind === K.FalseKeyword ? false :
    n?.kind === K.NullKeyword ? null : str(n) ?? undefined;
  const refText = n => named(n) ? id(n) : member(n) && named(n.expression) ? id(n.expression)+"."+id(n.name) : "";
  function gate(g) {
    if (!g) return;
    let test = g.test;
    if (!g.positive && ts.isPrefixUnaryExpression(test) && test.operator === K.ExclamationToken)
      return {key:bare(test.operand),to:true};
    if (refText(test)) return {key:test,to:g.positive};
    if (!ts.isBinaryExpression(test) || test.operatorToken.kind !==
        (g.positive ? K.EqualsEqualsEqualsToken : K.ExclamationEqualsEqualsToken)) return;
    return {key:bare(test.left),to:primitive(test.right)};
  }
  function transition(fn,guards) {
    if (!guards.length || guards.length > 2) return;
    const first = gate(guards[0]);
    if (!first || !refText(first.key) || !(first.to === true || typeof first.to === "string")) return;
    const src = member(first.key) ? model(fn,first.key.expression) : {owner:fn,resolve:n => n};
    if (!src) return;
    // Do not turn a local state setter into an implicit effect or a new
    // request through an unexamined hook depending on this state.
    if (src.owner === fn && fn.body.statements.some(s => ts.isExpressionStatement(s) ||
        ts.isVariableStatement(s) && s.declarationList.declarations.some(d =>
          d.initializer && ts.isCallExpression(d.initializer) &&
          !react(d.initializer,"useState") && !react(d.initializer,"useRef")))) return;
    const primary = state(src.resolve(first.key),src.owner,0), initial = primitive(primary?.initial);
    if (!primary || initial === first.to || typeof initial !== typeof first.to ||
        [initial,first.to].some(v => typeof v === "string" && (!v || v.length > 80 || /[\p{C}]/u.test(v)))) return;
    const expected = new Map([[primary.set,first.to]]);
    if (guards.length === 2) {
      // The secondary branch is suppressed by resetting its leading nullable
      // selection. Short-circuiting guarantees no further operand is needed.
      if (guards[1].positive) return;
      let test = guards[1].test;
      while (ts.isBinaryExpression(test) && test.operatorToken.kind === K.AmpersandAmpersandToken) test = bare(test.left);
      const second = gate({test,positive:false});
      const reset = second && state(src.resolve(second.key),src.owner,0);
      if (!reset || second.to !== null || primitive(reset.initial) !== null || reset.key === primary.key) return;
      expected.set(reset.set,null);
    }
    return {src,expected,primary,initial,key:refText(first.key)};
  }

  // In a gated panel, prove the field is bound to distinct text state,
  // and that ordinary edits feed that state's setter. The opener may
  // neither replace the content nor submit through the change handler.
  function separateField(t,controlled,change) {
    const {src,expected} = t;
    const pair = state(src.resolve(controlled),src.owner,0);
    if (!pair || expected.has(pair.set) || str(pair.initial) === null ||
        !ts.isArrowFunction(change) || change.modifiers?.length) return false;
    const param = one(change.parameters), call = bare(change.body);
    if (!param || !named(param.name) || !ts.isCallExpression(call) || call.questionDotToken ||
        decl(src.resolve(call.expression)) !== pair.set) return false;
    const v = one(call.arguments);
    return member(v) && id(v.name) === "value" && member(v.expression) &&
      /^(currentTarget|target)$/.test(id(v.expression.name)) && decl(v.expression.expression) === param;
  }
  function opener(n,root,t) {
    const route = path(n,root);
    if (!route || route.guards.length > 1 || str(value(n,"type")) !== "button" ||
        attr(n,"formAction") || attr(n,"popovertarget") || attr(n,"command")) return;
    const {src,initial,primary,key} = t;
    if (route.guards.length) {
      // A disjunction on the opener must contain the initial state first.
      let {test,positive} = route.guards[0];
      while (ts.isBinaryExpression(test) && test.operatorToken.kind === K.BarBarToken) test = bare(test.left);
      const g = gate({test,positive});
      const negated = ts.isPrefixUnaryExpression(test) && test.operator === K.ExclamationToken;
      if (!(positive && initial === false && negated && refText(test.operand) === key) &&
          !(g && g.to === initial && refText(g.key) === key)) return;
    }
    const event = value(n,"onClick");
    if (!event) return;
    const direct = ts.isArrowFunction(event);
    const action = direct ? event : local(src.resolve(event),src.owner);
    if (!action || !ts.isArrowFunction(action) || action.parameters.length || action.modifiers?.length ||
        !direct && !refText(event)) return;
    const body = bare(action.body);
    const steps = ts.isBlock(body) ? body.statements.map(s => ts.isExpressionStatement(s) && bare(s.expression)) : [body];
    const missing = new Map(t.expected);
    let invoke = direct ? "" : refText(event)+"()";
    for (const [i,s] of steps.entries()) {
      if (!s) return;
      // A local ref may remember the origin for Escape. No calls, property
      // reads or computed keys are allowed in that bookkeeping record.
      if (!direct && !i && ts.isBinaryExpression(s) && s.operatorToken.kind === K.EqualsToken &&
          member(s.left) && id(s.left.name) === "current" && ts.isObjectLiteralExpression(s.right)) {
        const ref = local(s.left.expression,src.owner);
        if (!react(ref,"useRef") || primitive(one(ref.arguments)) !== null || s.right.properties.length !== 2 ||
            !s.right.properties.every(p => ts.isShorthandPropertyAssignment(p) && state(p.name,src.owner,0) ||
              ts.isPropertyAssignment(p) && named(p.name) && primitive(p.initializer) === false)) return;
        continue;
      }
      if (!ts.isCallExpression(s) || s.questionDotToken || s.typeArguments || !named(s.expression)) return;
      const target = decl(s.expression), literal = primitive(one(s.arguments));
      if (!missing.has(target) || missing.get(target) !== literal || (target === primary.set) !== (i === steps.length-1)) return;
      missing.delete(target);
      if (direct) {
        if (steps.length !== 1 || src.owner !== ts.findAncestor(n,ts.isFunctionLike)) return;
        invoke = id(s.expression)+"("+JSON.stringify(literal)+")";
      }
    }
    if (missing.size || [invoke,key].some(x =>
        /^(?:handleKey|event|item|field|target|available)(?:\.|\(|$)/.test(x))) return;
    const title = caption(n) || (ts.isJsxElement(n) && n.children.find(c => ts.isJsxText(c) && c.text.trim())?.text.trim());
    return {n,invoke,title,ready:key+" === "+JSON.stringify(initial)};
  }

  // A single instance must own the live field or the proven opener. Request
  // focus for one commit only, never on a normal click, with no polling or
  // asynchronous focus theft. Respect edits and other global key handlers.
  function hook(field,open,indent) {
    const typed = sf.scriptKind === ts.ScriptKind.TSX;
    const dom = tag(field) === "input" ? "HTMLInputElement" : "HTMLTextAreaElement";
    const lines = [
      'const keyFocusId = useKeyFocusId();',
      'const keyFocusField = useKeyFocusRef'+(typed ? '<'+dom+'>' : '')+'(null);',
      ...(open ? ['const keyFocusPending = useKeyFocusRef(false);'] : []),
      'useKeyFocusLayout(() => {',
      '  const available = () => document.activeElement === document.body && !document.body.isContentEditable &&',
      '    !document.body.closest("[contenteditable], [inert], [aria-hidden=true], [role=textbox]") &&',
      '    !document.querySelector("dialog[open], [role=dialog], [role=alertdialog], [aria-modal=true], [role=menu], [popover], [aria-haspopup][aria-expanded=true]");',
      '  const target = () => {',
      '    const fields = document.querySelectorAll("[data-key-focus]");',
      '    if (fields.length !== 1) return;',
      '    const item = fields[0];',
      '    if (item.getAttribute("data-key-focus") !== keyFocusId || item.matches(":disabled") ||',
      '        item.closest("[hidden], [inert], [contenteditable], [aria-disabled=true], [aria-hidden=true], [aria-readonly=true]") ||',
      '        !item.checkVisibility?.({checkOpacity: true, checkVisibilityCSS: true})) return;',
      '    const rect = item.getBoundingClientRect();',
      '    const top = document.elementFromPoint(rect.left + rect.width / 2, rect.top + rect.height / 2);',
      '    if (rect.width > 0 && rect.height > 0 && top && item.contains(top)) return item;',
      '  };',
      ...(open ? [
        '  if (keyFocusPending.current) {',
        '    keyFocusPending.current = false;',
        '    const field = keyFocusField.current;',
        '    if (field && !field.readOnly && available() && field === target()) field.focus();',
        '  }',
      ] : []),
      '  const handleKey = (event'+(typed ? ': KeyboardEvent' : '')+') => {',
      '    if (!event.isTrusted || event.defaultPrevented || !event.cancelable || event.repeat || event.isComposing || event.keyCode === 229 ||',
      '        event.altKey || event.ctrlKey || event.metaKey || event.shiftKey || event.key !== __ZHAN_TRIGGER__ ||',
      '        event.target !== document.body || !available()) return;',
      '    const item = target();',
      '    if (!item) return;',
      '    const field = keyFocusField.current;',
      '    if (field && item === field && !field.readOnly) {',
      '      event.preventDefault();',
      '      field.focus();',
      '    }'+(open ? ' else if (!field && item instanceof HTMLButtonElement && item.type === "button" &&' : ''),
      ...(open ? [
        '        !keyFocusPending.current && '+open.ready+') {',
        '      event.preventDefault();',
        '      keyFocusPending.current = true;',
        '      '+open.invoke+';',
        '    }',
      ] : []),
      '  };',
      '  window.addEventListener("keydown", handleKey);',
      '  return () => window.removeEventListener("keydown", handleKey);',
      '});',
    ];
    return lines.join((text.includes("\r\n") ? "\r\n" : "\n")+indent);
  }

  function edits(fn,statement,field,open) {
    const start = statement.getStart(sf), end = fn.body.getStart(sf)+1;
    const indent = text.slice(text.lastIndexOf("\n",start-1)+1,start).match(/^[ \t]*/)[0]+"  ";
    const nl = text.includes("\r\n") ? "\r\n" : "\n";
    const prefix = text.slice(start,end);
    const imports = 'import { useId as useKeyFocusId, useRef as useKeyFocusRef, useLayoutEffect as useKeyFocusLayout } from "react";';
    const parts = [[start,end,imports+nl+prefix+nl+indent+hook(field,open,indent)+nl+indent]];
    for (const el of open ? [field,open.n] : [field]) {
      const n = head(el), pos = n.getStart(sf), at = n.tagName.end;
      const ref = el === field ? " ref={keyFocusField}" : "";
      const mark = el === field ? "keyFocusId" : open.ready+" ? keyFocusId : void 0";
      parts.push([pos,n.end,text.slice(pos,at)+' data-key-focus={'+mark+'}'+ref+text.slice(at,n.end)]);
    }
    const changes = [];
    for (const [a,b,next] of parts) {
      const old = text.slice(a,b);
      if (!old || old.length > 4096 || next.length > 4096 ||
          text.indexOf(old) !== a || text.lastIndexOf(old) !== a) return;
      changes.push({old,new:next});
    }
    if (changes.reduce((n,e) => n+e.new.split("__ZHAN_TRIGGER__").length-1,0) === 1) return changes;
  }

  function inspect(fn,statement,component) {
    const root = result(fn);
    if (!root || !(jsx(root) || ts.isJsxFragment(root)) || !/^[A-Z][$\w]*$/.test(component)) return;
    if (["window","document","HTMLButtonElement","KeyboardEvent","HTMLInputElement","HTMLTextAreaElement"].some(
          name => checker.resolveName(name,fn.body,ts.SymbolFlags.Value | ts.SymbolFlags.Type | ts.SymbolFlags.Alias,false))) return;
    const fields = [], buttons = [];
    function visit(n) {
      if (jsx(n)) {
        if (/^(?:input|textarea)$/.test(tag(n))) fields.push(n);
        if (tag(n) === "button") buttons.push(n);
      }
      if (!ts.isFunctionLike(n)) ts.forEachChild(n,visit);
    }
    visit(root);
    for (const field of fields) {
      const label = caption(field), route = path(field,root);
      if (!route || !label || labels.get(norm(label)) !== 1 || attr(field,"ref") || attr(field,"list") ||
          attr(field,"type") && (tag(field) !== "input" || !/^(?:search|text)$/.test(str(value(field,"type")))) ||
          !refText(value(field,"value")) || attr(field,"defaultValue")) continue;
      const controlled = value(field,"value");
      if (!decl(member(controlled) ? controlled.expression : controlled)) continue;
      const change = value(field,"onChange");
      if (!change || !refText(change) && !ts.isArrowFunction(change)) continue;
      let open;
      if (route.guards.length) {
        const t = transition(fn,route.guards);
        if (!t || !separateField(t,controlled,change)) continue;
        open = one(buttons.map(n => opener(n,root,t)).filter(Boolean));
        if (!open) continue;
      }
      const context = [...new Set([open?.title,...route.context,str(value(field,"placeholder"))]
        .filter(s => s && s !== label && s.length <= 80 && !/[\p{C}]|&[#\w]+;/u.test(s)))].join(" ").slice(0,160);
      const changes = edits(fn,statement,field,open);
      if (changes) emit({kind:"keyFocus",label,context,component,
        first:sf.getLineAndCharacterOfPosition(field.getStart(sf)).line+1,edits:changes});
    }
  }
  for (const s of sf.statements) {
    if (ts.isFunctionDeclaration(s)) inspect(s,s,id(s.name));
    if (ts.isVariableStatement(s) && s.declarationList.flags & ts.NodeFlags.Const) {
      const d = one(s.declarationList.declarations), fn = bare(d?.initializer);
      if (fn && ts.isArrowFunction(fn)) inspect(fn,s,id(d.name));
    }
  }
};
