"use strict";

// Only the rows attribute changes. The host supplies a bounded integer after
// re-deriving the binding. No user wording or JSX caption becomes code.
module.exports = function textarea(ts, sf, checker, emit, units = [{sf,checker}]) {
  const text = sf.text, K = ts.SyntaxKind, slot = "__ZHAN_ROWS__";
  if (!/<textarea\b/.test(text) || text.includes(slot) ||
      units.some(u => u.errors?.length || u.sf.parseDiagnostics.length || u.sf.bindDiagnostics?.length)) return;
  const one = xs => xs?.length === 1 ? xs[0] : undefined;
  const file = new Map(units.map(u => [u.sf,u]));
  const id = n => n && ts.isIdentifier(n) ? n.text : "";
  const named = n => /^[$_a-zA-Z][$\w]*$/.test(id(n)) && n.getText() === id(n);
  const member = n => n && ts.isPropertyAccessExpression(n) && !n.questionDotToken && named(n.name);
  const flags = ts.SymbolFlags.Value | ts.SymbolFlags.Alias;
  function decl(n) {
    if (named(n)) return one(file.get(n.getSourceFile()).checker.resolveName(id(n),n,flags,false)?.declarations);
  }
  function bare(n) {
    while (n && ts.isParenthesizedExpression(n)) n = n.expression;
    return n;
  }
  const literal = n => n && ts.isStringLiteralLike(n) ? n.text : "";
  const jsx = n => ts.isJsxElement(n) || ts.isJsxSelfClosingElement(n);
  const head = n => ts.isJsxElement(n) ? n.openingElement : n;
  const tag = n => id(head(n).tagName);
  const attrs = n => head(n).attributes.properties;
  const attr = (n,key) => attrs(n).find(p => id(p.name) === key);
  function value(n,key) {
    const v = attr(n,key)?.initializer;
    return v && ts.isJsxExpression(v) ? bare(v.expression) : v;
  }
  function result(fn) {
    if (!fn?.body || fn.asteriskToken || fn.modifiers?.some(m => m.kind === K.AsyncKeyword)) return;
    if (!ts.isBlock(fn.body)) return bare(fn.body);
    const last = fn.body.statements.at(-1);
    if (last && ts.isReturnStatement(last)) return bare(last.expression);
  }
  function local(n,fn) {
    const d = decl(n);
    if (d && ts.isVariableDeclaration(d) && d.parent.flags & ts.NodeFlags.Const &&
        d.parent.parent.parent === fn.body) return bare(d.initializer);
  }
  function imported(n) {
    const d = decl(n);
    if (!d || !ts.isImportSpecifier(d) || ts.isTypeOnlyImportDeclaration(d)) return;
    const path = literal(d.parent.parent.parent.moduleSpecifier);
    const links = file.get(n.getSourceFile()).links;
    return {name:id(d.propertyName || d.name),path,unit:links && Object.hasOwn(links,path) && units[links[path]]};
  }
  function stateHook(n) {
    const spec = imported(n);
    if (spec) return spec.path === "react" && spec.name === "useState";
    if (!member(n) || id(n.name) !== "useState") return false;
    const d = decl(n.expression);
    const clause = d && ts.isNamespaceImport(d) ? d.parent : d;
    return clause && ts.isImportClause(clause) && !clause.isTypeOnly && literal(clause.parent.moduleSpecifier) === "react";
  }
  const simple = d => d && ts.isBindingElement(d) && named(d.name) && !d.initializer && !d.propertyName && !d.dotDotDotToken;
  function state(fn,read,write) {
    const key = decl(read), setter = decl(write);
    if (!simple(key) || !simple(setter) || !ts.isArrayBindingPattern(key.parent)) return false;
    const pair = key.parent.elements, d = key.parent.parent, call = bare(d.initializer);
    return pair.length === 2 && pair[0] === key && pair[1] === setter &&
      ts.isVariableDeclaration(d) && d.parent.flags & ts.NodeFlags.Const && d.parent.parent.parent === fn.body &&
      call && ts.isCallExpression(call) && !call.questionDotToken && stateHook(call.expression) &&
      (!call.typeArguments || one(call.typeArguments)?.kind === K.StringKeyword) &&
      call.arguments.length === 1 && ts.isStringLiteralLike(bare(call.arguments[0]));
  }

  // A second read during render requires a stable record. Reject visible
  // reassignment, computed accesses and escapes into unknown functions.
  function stable(owner,ref) {
    const d = decl(ref);
    if (!d) return false;
    function conflict(n) {
      if (id(n) === id(ref) && decl(n) === d) {
        const p = n.parent;
        if (p === d || p.name === n && (ts.isJsxAttribute(p) || ts.isPropertyAccessExpression(p)) ||
            ts.isJsxExpression(p) && ts.isJsxAttribute(p.parent) || ts.isSpreadAssignment(p)) return false;
        if (!member(p) || p.expression !== n) return true;
        const use = p.parent;
        if (ts.isDeleteExpression(use) || ts.isPostfixUnaryExpression(use) || ts.isPrefixUnaryExpression(use) &&
            [K.PlusPlusToken,K.MinusMinusToken].includes(use.operator) || ts.isBinaryExpression(use) &&
            use.left === p && use.operatorToken.kind >= K.FirstAssignment && use.operatorToken.kind <= K.LastAssignment)
          return true;
      }
      return ts.forEachChild(n,conflict);
    }
    return !conflict(owner.body);
  }
  // For a nested object prop, trace the two properties through one named
  // component use to a plain, unoverridden record returned by a sibling hook.
  // This excludes arbitrary object getters, computed properties and proxies.
  const sites = [];
  function model(fn,base,read,write) {
    const site = one(sites.filter(n => {
      const s = imported(head(n).tagName);
      return s?.unit?.sf === sf && s.name === id(fn.name);
    }));
    if (!site || !ts.isJsxSelfClosingElement(site) || attrs(site).length !== 1) return false;
    const owner = ts.findAncestor(site,ts.isFunctionLike);
    const prop = value(site,id(base));
    if (!owner || !result(owner) || !stable(owner,prop)) return false;
    let record = local(prop,owner);
    const plain = p => (ts.isShorthandPropertyAssignment(p) || ts.isPropertyAssignment(p)) && named(p.name);
    if (record && ts.isObjectLiteralExpression(record)) {
      const [spread,...extra] = record.properties;
      if (!spread || !ts.isSpreadAssignment(spread) || !stable(owner,spread.expression) || extra.some(p =>
        !plain(p) || [read,write,"__proto__"].includes(id(p.name)))) return false;
      record = local(spread.expression,owner);
    }
    if (!record || !ts.isCallExpression(record) || record.questionDotToken) return false;
    const s = imported(record.expression);
    if (!s?.unit || !/^use[A-Z]/.test(s.name)) return false;
    const hook = one(s.unit.sf.statements.filter(n => ts.isFunctionDeclaration(n) && id(n.name) === s.name));
    const out = result(hook);
    if (!out || !ts.isObjectLiteralExpression(out) || !out.properties.every(plain) ||
        hook.body.statements.slice(0,-1).some(s => !(ts.isVariableStatement(s) || ts.isExpressionStatement(s) || ts.isFunctionDeclaration(s))) ||
        ![hook,fn].every(f => f.modifiers?.some(m => m.kind === K.ExportKeyword))) return false;
    function field(key) {
      const p = one(out.properties.filter(p => id(p.name) === key));
      if (p) return ts.isShorthandPropertyAssignment(p) ? p.name : bare(p.initializer);
    }
    return state(hook,field(read),field(write));
  }

  // JavaScript props have no annotation. Where a prop type is explicit,
  // require a local, required string field and reject conflicting types.
  function textProp(param,name) {
    let type = param.type;
    if (!type) return true;
    if (ts.isTypeReferenceNode(type) && named(type.typeName)) {
      const d = one(checker.resolveName(id(type.typeName),type,ts.SymbolFlags.Type,false)?.declarations);
      type = d && ts.isTypeAliasDeclaration(d) ? d.type : d;
    }
    if (!type || !(ts.isTypeLiteralNode(type) || ts.isInterfaceDeclaration(type))) return false;
    const prop = one(type.members.filter(m => id(m.name) === name));
    return prop && ts.isPropertySignature(prop) && !prop.questionToken && prop.type?.kind === K.StringKeyword;
  }

  // Require an actual input event to feed the paired setter. Named handlers
  // may be local, but a name that merely sounds like a setter is insufficient.
  function binding(fn,n) {
    const read = value(n,"value");
    let change = value(n,"onChange");
    if (named(change)) change = local(change,fn) || decl(change);
    if (!change || !(ts.isArrowFunction(change) || ts.isFunctionExpression(change) || ts.isFunctionDeclaration(change)) ||
        !change.body || change.asteriskToken || change.modifiers?.length) return;
    const event = one(change.parameters);
    if (!event || !named(event.name) || event.initializer || event.dotDotDotToken) return;
    let call = bare(change.body);
    if (ts.isBlock(call)) {
      const stmt = one(call.statements);
      call = stmt && (ts.isExpressionStatement(stmt) || ts.isReturnStatement(stmt)) && bare(stmt.expression);
    }
    if (!call || !ts.isCallExpression(call) || call.questionDotToken) return;
    const arg = bare(one(call.arguments)), write = call.expression;
    if (!member(arg) || id(arg.name) !== "value" || !member(arg.expression) ||
        !/^(?:target|currentTarget)$/.test(id(arg.expression.name)) || decl(arg.expression.expression) !== event) return;
    if (state(fn,read,write)) return id(read);
    const p = one(fn.parameters);
    if (!p || p.initializer || p.dotDotDotToken) return;
    const prop = d => simple(d) && d.parent === p.name && ts.isObjectBindingPattern(p.name);
    if (prop(decl(read)) && prop(decl(write)) && id(read) !== id(write) && textProp(p,id(read))) return id(read);
    if (!member(read) || !member(write) || id(read.name) === id(write.name)) return;
    const base = decl(read.expression);
    if (!base || base !== decl(write.expression) || !stable(fn,read.expression)) return;
    if (base === p && textProp(p,id(read.name)) || prop(base) && model(fn,read.expression,id(read.name),id(write.name)))
      return id(read.expression)+"."+id(read.name);
  }

  const norm = s => s.normalize("NFKC").toLowerCase().replace(/[\s\p{P}]/gu,"");
  function short(s) {
    s = s.trim().replace(/\s+/gu," ");
    return s.length <= 80 && !/[\p{C}]|&[#\w]+;/u.test(s) ? s : "";
  }
  // Default branch first. Never inspect a condition, interpolation, event
  // body or data value for words a user could recognize on the screen.
  function captions(x,depth=0) {
    x = bare(x);
    if (!x || depth > 4) return [];
    if (ts.isConditionalExpression(x)) return [...captions(x.whenFalse,depth+1),...captions(x.whenTrue,depth+1)];
    const s = ts.isTemplateExpression(x) ? [x.head.text,...x.templateSpans.map(t=>t.literal.text)].join("…") : literal(x);
    return [short(s)].filter(Boolean);
  }
  function title(n) {
    return short(literal(value(n,"aria-label")) || (n.children || []).map(c =>
      ts.isJsxText(c) ? c.text : ts.isJsxExpression(c) ? literal(c.expression) : "").join(" "));
  }
  const names = new Map(), fields = [], ids = new Map(), labels = new Map(), scopes = new Map();
  function record(map,key,n) {
    if (key) map.set(key,map.has(key) ? null : n);
  }
  function inventory(n) {
    if (jsx(n)) {
      const key = tag(n);
      if (/^[A-Z]/.test(key)) sites.push(n);
      record(ids,literal(value(n,"id")),n);
      if (key === "label") record(labels,literal(value(n,"htmlFor")),n);
      if (key === "textarea") fields.push(n);
      if (/^(?:textarea|input|select)$/.test(key))
        for (let p=n.parent; p && !ts.isFunctionLike(p); p=p.parent)
          if (ts.isJsxElement(p)) record(scopes,p,n);
    }
    ts.forEachChild(n,inventory);
  }
  for (const u of units) if (u.sf.fileName.endsWith("x")) inventory(u.sf);
  const captionsByField = new Map();
  for (const n of fields) {
    const key = literal(value(n,"id"));
    const label = key && labels.get(key);
    const owner = ts.findAncestor(n,ts.isFunctionLike);
    const nearby = el => el && owner && ts.findAncestor(el,ts.isFunctionLike) === owner && safe(el);
    const ref = ids.get(literal(value(n,"aria-labelledby")));
    if (attr(n,"aria-labelledby") && !(nearby(ref) && /^(?:h[1-6]|label|span|legend|p)$/.test(tag(ref)) && title(ref))) continue;
    const parent = ts.findAncestor(n,p => ts.isJsxElement(p) && tag(p) === "label");
    const words = [...new Set([ref && title(ref),...captions(value(n,"aria-label")),parent && title(parent),
      nearby(label) && ids.get(key) === n && title(label),...captions(value(n,"placeholder"))].filter(Boolean))];
    // A region may stand in for an absent label only when it names a sole
    // control. Buttons, comment text and unrelated branches cannot name it.
    if (!words.length && !attr(n,"aria-label") && !attr(n,"placeholder")) {
      for (let p=n.parent; p && p !== owner; p=p.parent) {
        if (scopes.get(p) !== n) continue;
        const heading = one(p.children.filter(c => jsx(c) && /^(?:h[1-6]|legend)$/.test(tag(c)) && safe(c)));
        const region = short(literal(value(p,"aria-label"))) || (heading && title(heading));
        if (region) { words.push(region); break; }
      }
    }
    captionsByField.set(n,words);
    for (const word of new Set(words.map(norm))) record(names,word,n);
  }
  function safe(n) {
    const keys = attrs(n).map(a => id(a.name).toLowerCase());
    if (new Set(keys).size !== keys.length || keys.some(k => !k ||
        /^(?:readonly|disabled|inert|hidden|aria-(?:hidden|disabled|readonly)|defaultvalue|children|contenteditable|dangerouslysetinnerhtml)$/.test(k))) return false;
    if (attr(n,"className") && /\b(?:hidden|invisible|sr-only|opacity-0|d-none)\b/.test(literal(value(n,"className")))) return false;
    const style = value(n,"style");
    return !attr(n,"style") || style && ts.isObjectLiteralExpression(style) && style.properties.every(p =>
      ts.isPropertyAssignment(p) && named(p.name) && !/^(?:display|visibility|opacity|height|minHeight|maxHeight|fieldSizing|blockSize)$/.test(id(p.name)));
  }
  function visit(fn,component,n,parents=[]) {
    n = bare(n);
    if (!n) return;
    if (ts.isJsxExpression(n) && !n.dotDotDotToken) return visit(fn,component,n.expression,parents);
    if (ts.isConditionalExpression(n)) {
      visit(fn,component,n.whenTrue,parents);
      return visit(fn,component,n.whenFalse,parents);
    }
    if (ts.isBinaryExpression(n) && n.operatorToken.kind === K.AmpersandAmpersandToken)
      return visit(fn,component,n.right,parents);
    if (ts.isJsxFragment(n)) return n.children.forEach(c => visit(fn,component,c,parents));
    if (!jsx(n) || !safe(n)) return;
    if (/^(div|article|main|aside|section|nav|header|footer|span|form|fieldset|label|p|dialog)$/.test(tag(n)))
      return n.children?.forEach(c => visit(fn,component,c,[...parents,n]));
    if (tag(n) !== "textarea" || n.children?.length || attr(n,"ref") ||
        checker.resolveName("Math",n,flags,false)) return;
    const rows = attr(n,"rows"), raw = rows?.initializer;
    const count = raw && ts.isJsxExpression(raw) ? raw.expression : raw;
    if (!count || !(ts.isNumericLiteral(count) || ts.isStringLiteral(count)) ||
        !/^(?:[1-9]|1[01])$/.test(count.text) || !/^rows\s*=\s*(?:\{\s*\d+\s*\}|["']\d+["'])$/.test(rows.getText(sf))) return;
    const [label,...words] = captionsByField.get(n) || [];
    if (!label || names.get(norm(label)) !== n) return;
    const source = binding(fn,n);
    if (!source) return;
    for (const p of [...parents].reverse()) {
      words.push(short(literal(value(p,"aria-label"))));
      for (const c of p.children) if (jsx(c) && /^(h[1-6]|legend|button)$/.test(tag(c)) && safe(c)) words.push(title(c));
    }
    const context = [...new Set(words.filter(s => s && s !== label))].join(" · ").slice(0,480).replace(/[\uD800-\uDBFF]$/,"");
    const open = head(n), at = open.getStart(sf), old = open.getText(sf);
    const size = 'rows={Math.max('+count.text+', ((text) => typeof text === "string" ? text.split(/\\r\\n?|\\n/, '+slot+').length : 1)('+source+'))}';
    const next = old.slice(0,rows.getStart(sf)-at)+size+old.slice(rows.end-at);
    if (old.length > 4096 || next.length > 4096 || old.includes("__ZHAN_TRIGGER__") ||
        text.indexOf(old) !== at || text.lastIndexOf(old) !== at) return;
    emit({kind:"autoRows",component,first:sf.getLineAndCharacterOfPosition(at).line+1,label,context,edits:[{old,new:next}]});
  }
  function inspect(fn,name) {
    if (/^[A-Z][$\w]{0,127}$/.test(name)) visit(fn,name,result(fn));
  }
  for (const s of sf.statements) {
    if (ts.isFunctionDeclaration(s)) inspect(s,id(s.name));
    if (ts.isVariableStatement(s) && s.declarationList.flags & ts.NodeFlags.Const)
      for (const d of s.declarationList.declarations) {
        const fn = bare(d.initializer);
        if (fn && (ts.isArrowFunction(fn) || ts.isFunctionExpression(fn))) inspect(fn,id(d.name));
      }
  }
};
