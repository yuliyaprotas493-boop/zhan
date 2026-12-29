"use strict";

// Bind a visible heading to one section or one invocation of a local renderer.
// The browser owns open/closed state. Closing leaves the original rows mounted.
module.exports = function disclosure(ts, sf, checker, emit) {
  const text = sf.text, K = ts.SyntaxKind;
  const id = n => n && ts.isIdentifier(n) ? n.text : "";
  const decl = n => checker.getSymbolAtLocation(n)?.valueDeclaration;
  const tag = n => ts.isJsxElement(n) ? id(n.openingElement.tagName) : "";
  const start = n => n.getStart(sf);
  const indent = n => text.slice(text.lastIndexOf("\n", start(n)-1)+1, start(n)).match(/^[ \t]*/)[0];
  const nl = text.includes("\r\n") ? "\r\n" : "\n";
  const constant = d => d && ts.isVariableDeclaration(d) && (d.parent.flags & ts.NodeFlags.Const);
  const norm = s => s.trim().replace(/\s+/gu, " ");
  const meaningful = n => ts.isJsxText(n) ? n.text.trim() : !ts.isJsxExpression(n) || n.expression;
  function bare(n) {
    while (n && ts.isParenthesizedExpression(n)) n = n.expression;
    return n;
  }
  function literal(n) {
    n = bare(n);
    if (id(n)) {
      const d = decl(n);
      n = constant(d) && bare(d.initializer);
    }
    return n && ts.isStringLiteralLike(n) ? norm(n.text) : "";
  }
  function walk(n, visit) {
    if (visit(n) !== false) ts.forEachChild(n, c => walk(c, visit));
  }
  function safe(n, ancestor = false) {
    return n.openingElement.attributes.properties.every(a => {
      if (!ts.isJsxAttribute(a)) return false;
      const key = id(a.name), v = a.initializer?.getText(sf);
      if (/^(hidden|aria-hidden|inert)$/.test(key))
        return v === "{false}" || (ancestor && !!v && /^\{Boolean\([\w$]+\)\}$/.test(v));
      if (key === "className") return !/\b(hidden|invisible|sr-only|d-none|opacity-0)\b/i.test(v);
      if (key === "style") return ancestor && !/visibility|display|opacity|\.\.\./.test(v);
      return !/^(onClick|onKeyDown|tabIndex|dangerouslySetInnerHTML|aria-expanded)$/.test(key);
    });
  }

  // Only follow paths which render children. Event handlers, attributes,
  // discarded expressions and callbacks must not become additional sites.
  function rendered(n, visit) {
    n = bare(n);
    if (!n) return;
    if (ts.isConditionalExpression(n)) {
      rendered(n.whenTrue, visit);
      rendered(n.whenFalse, visit);
    } else if (ts.isBinaryExpression(n) && n.operatorToken.kind === K.AmpersandAmpersandToken) {
      if (bare(n.left).kind !== K.FalseKeyword) rendered(n.right, visit);
    } else if (ts.isJsxExpression(n)) {
      rendered(n.expression, visit);
    } else if (ts.isJsxFragment(n) ||
        (/^(main|section|aside|article|nav|div|li|ul|ol|form|dialog|header|footer)$/.test(tag(n)) && safe(n,true))) {
      if (tag(n) === "section") visit(n);
      for (const child of n.children) rendered(child, visit);
    } else if (ts.isCallExpression(n)) visit(n);
  }

  function group(section, params) {
    if (section.end - start(section) > 3000 || !safe(section)) return;
    const [heading,...rows] = section.children.filter(meaningful);
    if (!heading || !/^h[1-6]$/.test(tag(heading)) || !safe(heading) || !rows.length) return;
    const [title,...suffix] = heading.children.filter(meaningful);
    if (!title) return;
    const value = ts.isJsxExpression(title) && bare(title.expression);
    const index = params ? params.findIndex(p => id(value) && decl(value) === p) : -1;
    if (params && index < 0) return;
    const label = ts.isJsxText(title) ? norm(title.text) : literal(value);
    if (!params && (!label || (ts.isJsxText(title) && /&[#\w]+;/.test(label)))) return;
    let count;
    for (const part of suffix) {
      if (ts.isJsxText(part) && /^[\s·•|()（）:：\-–—]*$/.test(part.text)) continue;
      const x = ts.isJsxExpression(part) && bare(part.expression);
      if (count || !x || !ts.isPropertyAccessExpression(x) || id(x.name) !== "length") return;
      count = x.expression;
    }
    const name = count && !params ? label.replace(/[\s·•|(:：（\-–—]+$/u, "") : label;
    if (!params && !name) return;
    const aria = section.openingElement.attributes.properties.find(a => id(a.name) === "aria-label");
    if (aria) {
      const a = aria.initializer;
      const v = a && ts.isJsxExpression(a) ? bare(a.expression) : a;
      if (params ? !id(v) || decl(v) !== params[index] : literal(v) !== name) return;
    }
    let invalid = false, mapped = false;
    for (const row of rows) walk(row, n => {
      if (/^(h[1-6]|section|details|summary)$/.test(tag(n))) invalid = true;
    });
    for (const row of rows) rendered(row, n => {
      if (!ts.isCallExpression(n) || !ts.isPropertyAccessExpression(n.expression) ||
          id(n.expression.name) !== "map") return;
      const list = bare(n.expression.expression);
      if (mapped || (params && (!id(list) || decl(list) !== params[1-index])) ||
          (count && count.getText(sf) !== list.getText(sf))) invalid = true;
      mapped = true;
    });
    if (invalid || ((params || count) && !mapped)) return;
    return {heading, name, index};
  }

  function propose(component, site, label, edits) {
    if (!label || edits.some(e => e.old.length > 3000 || e.new.length > 3000 ||
        text.indexOf(e.old) !== text.lastIndexOf(e.old))) return;
    emit({kind:"disclosure", label, component,
      first:sf.getLineAndCharacterOfPosition(start(site)).line+1, edits});
  }
  function inline(heading, flag) {
    const end = heading.openingElement.end - 1;
    const display = flag ? flag+' ? { display: "inline" } : undefined' : '{ display: "inline" }';
    return text.slice(start(heading),end) + " style={" + display + "}" + text.slice(end,heading.end);
  }
  const summary = h => '<details open><summary style={{ cursor: "pointer" }}>' + h + "</summary>";
  function direct(component, section) {
    const g = group(section);
    if (!g) return;
    const h = g.heading, close = start(section.closingElement);
    const next = text.slice(start(section),start(h)) + summary(inline(h)) +
      text.slice(h.end,close).trimEnd() + nl + indent(h) + "</details>" +
      nl + indent(section) + section.closingElement.getText(sf);
    propose(component,h,g.name,[{old:section.getText(sf),new:next}]);
  }

  const helpers = new Map();
  function helper(fn, d) {
    if (!constant(d) || !id(d.name) || d.type || d.parent.parent.parent !== fn.body) return;
    const arrow = d.initializer;
    if (!arrow || !ts.isArrowFunction(arrow) || arrow.modifiers || arrow.parameters.length !== 2 ||
        arrow.parameters.some(p => !id(p.name) || p.initializer || p.dotDotDotToken || p.questionToken)) return;
    let body = arrow.body;
    if (ts.isBlock(body)) {
      if (body.statements.length !== 1 || !ts.isReturnStatement(body.statements[0])) return;
      body = body.statements[0].expression;
    }
    const section = bare(body);
    if (!section || tag(section) !== "section") return;
    // Never erase comments or directives outside the moved JSX children.
    if (/\/[*\/]/.test(text.slice(arrow.equalsGreaterThanToken.end,start(section)) +
        text.slice(section.end,arrow.end))) return;
    const g = group(section,arrow.parameters);
    if (!g || text.slice(section.openingElement.end,start(g.heading)).trim()) return;
    // A callback passed to map, for example, might receive a truthy third
    // argument already. Only change the signature of a private two-arg helper.
    let escaped = false;
    walk(fn.body,n => {
      if (id(n) !== id(d.name) || n === d.name) return;
      if (ts.isShorthandPropertyAssignment(n.parent)) { escaped = true; return; }
      if (decl(n) !== d) return;
      const p = n.parent;
      if (!ts.isCallExpression(p) || p.expression !== n || p.arguments.length !== 2 ||
          p.arguments.some(ts.isSpreadElement)) escaped = true;
    });
    if (escaped) return;
    const names = new Set();
    walk(arrow, n => { if (id(n)) names.add(id(n)); });
    const fresh = base => {
      while (names.has(base)) base += "_";
      return base;
    };
    const flag = fresh("collapsible"), title = fresh("groupHeading"), content = fresh("groupContent");
    const h = g.heading, end = start(section.closingElement), pad = indent(d), line = nl + pad + "  ";
    const second = arrow.parameters[1].end;
    const prefix = text.slice(start(arrow),second) + ", " + flag + " = false" +
      text.slice(second,arrow.equalsGreaterThanToken.end);
    // Keep the expression bytes (including any template literal) intact.
    const rows = text.slice(h.end,end).trim();
    const next = prefix + " {" +
      line + "const " + title + " = " + inline(h,flag) + ";" +
      line + "const " + content + " = <>" + line + "  " + rows + line + "</>;" +
      line + "return " + section.openingElement.getText(sf) + line + "  " +
      "{" + flag + " ? " + summary("{"+title+"}") + "{"+content+"}</details>" +
      line + "    : <>{" + title + "}{" + content + "}</>}" +
      nl + pad + "  " + section.closingElement.getText(sf) + ";" + nl + pad + "}";
    return {index:g.index, edit:{old:arrow.getText(sf),new:next}};
  }

  function shared(component, fn, call) {
    if (!id(call.expression) || call.arguments.length !== 2 || call.arguments.some(ts.isSpreadElement)) return;
    const d = decl(call.expression);
    if (!helpers.has(d)) helpers.set(d,helper(fn,d));
    const match = helpers.get(d);
    if (!match) return;
    const label = literal(call.arguments[match.index]);
    const pos = call.arguments[1].end;
    propose(component,call,label,[match.edit,
      {old:call.getText(sf),new:text.slice(start(call),pos)+", true"+text.slice(pos,call.end)}]);
  }

  function owner(name, fn) {
    if (!/^[A-Z]/.test(name) || !fn?.body) return;
    const visit = n => ts.isCallExpression(n) ? shared(name,fn,n) : direct(name,n);
    if (!ts.isBlock(fn.body)) return rendered(fn.body,visit);
    for (const s of fn.body.statements) if (ts.isReturnStatement(s)) rendered(s.expression,visit);
  }
  for (const s of sf.statements) {
    if (ts.isFunctionDeclaration(s)) owner(id(s.name),s);
    if (ts.isVariableStatement(s)) for (const d of s.declarationList.declarations)
      if (constant(d) && d.initializer && ts.isArrowFunction(d.initializer)) owner(id(d.name),d.initializer);
  }
};
