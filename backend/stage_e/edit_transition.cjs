"use strict";

// Only lexical declarations from the in-memory TSX unit. No imports resolved.
module.exports = function targets(ts, inspect, [caption, units]) {
  const K = ts.SyntaxKind;
  const id = n => n && ts.isIdentifier(n) ? n.text : null;
  const str = n => n && ts.isStringLiteralLike(n) ? n.text : null;
  const bare = n => n && ts.isParenthesizedExpression(n) ? bare(n.expression) : n;
  const op = n => ts.isBinaryExpression(n) && n.operatorToken.kind;
  const jsx = n => ts.isJsxElement(n) || ts.isJsxSelfClosingElement(n);
  const opening = n => ts.isJsxElement(n) ? n.openingElement : n;
  const tag = n => n && jsx(n) && id(opening(n).tagName);
  const attrs = n => opening(n).attributes.properties;
  const attr = (n, name) => {
    const a = attrs(n).find(p => id(p.name) === name);
    if (!a) return null;
    const v = a.initializer;
    return v && ts.isJsxExpression(v) ? bare(v.expression) || a : v || a;
  };
  // Only read-only scalar expressions along the matched route. In particular,
  // do not treat a call, assignment or update as a visibility condition.
  function simple(n) {
    n = bare(n);
    if (id(n) || str(n) !== null || ts.isNumericLiteral(n)
        || n.kind === K.TrueKeyword || n.kind === K.FalseKeyword) return true;
    if (ts.isPropertyAccessExpression(n)) return simple(n.expression);
    if (ts.isPrefixUnaryExpression(n) && n.operator === K.ExclamationToken) return simple(n.operand);
    if (ts.isConditionalExpression(n)) return simple(n.condition) && simple(n.whenTrue) && simple(n.whenFalse);
    return [K.EqualsEqualsEqualsToken,K.ExclamationEqualsEqualsToken,K.AmpersandAmpersandToken,
      K.BarBarToken,K.LessThanToken,K.GreaterThanToken].includes(op(n)) && simple(n.left) && simple(n.right);
  }
  function visible(n) {
    const names = attrs(n).map(a => id(a.name));
    const css = attr(n,"className");
    return (!css || simple(css) && !collect(css,x => /(?:^|[ -])(hidden|invisible)(?:$| )/.test(str(x) || "")).length)
      && !names.includes(null) && new Set(names).size === names.length
      && !names.some(x => ["hidden","aria-hidden","inert","style","dangerouslySetInnerHTML"].includes(x));
  }
  function collect(root, test) {
    const hits = [];
    function walk(n) {
      if (test(n)) hits.push(n);
      ts.forEachChild(n, walk);
    }
    walk(root);
    return hits;
  }
  function consts(block) {
    return block.statements.filter(s => ts.isVariableStatement(s) && s.declarationList.flags & ts.NodeFlags.Const)
      .flatMap(s => [...s.declarationList.declarations]);
  }
  const root = fn => bare(fn.body.statements.find(ts.isReturnStatement)?.expression);
  const childText = n => n.children.filter(c => !ts.isJsxText(c) || c.text.trim());
  const props = obj => obj.properties.every(p => ts.isPropertyAssignment(p) && id(p.name)
    && id(p.name) !== "__proto__") && new Set(obj.properties.map(p => id(p.name))).size === obj.properties.length;

  // Walk from rendered item to return expression. Unknown guards must not
  // silently remove a possible second input. Never cross callbacks or loops.
  function path(n, end, test) {
    let uncertain = false;
    while (n && n !== end) {
      const p = n.parent;
      if (!p) return null;
      if (op(p) === K.AmpersandAmpersandToken && p.right === n || ts.isConditionalExpression(p) && p.condition !== n) {
        const yes = test(ts.isBinaryExpression(p) ? p.left : p.condition);
        if (yes === null) uncertain = true;
        else if (yes === (ts.isConditionalExpression(p) && p.whenFalse === n)) return false;
      } else if (jsx(p)) {
        if (!/^[a-z]/.test(tag(p) || "") || !visible(p) || attr(p, "disabled")) uncertain = true;
      } else if (!ts.isJsxExpression(p) && !ts.isJsxFragment(p) && !ts.isParenthesizedExpression(p)) uncertain = true;
      n = p;
    }
    return n && !uncertain ? true : null;
  }

  function trace({sf, checker, index, hit}) {
    // The opener can be a literal button or a local factory forwarding both
    // its label and its callback directly to a button.
    let action = hit.parent, button, callback;
    if (ts.isJsxExpression(action)) action = action.parent;
    const factory = ts.isCallExpression(action);
    const parent = ts.findAncestor(action, ts.isFunctionLike);
    if (!parent?.body || !ts.isBlock(parent.body) || !root(parent)) return;
    const locals = consts(parent.body), view = root(parent);
    if (factory) {
      const fn = locals.find(d => id(d.name) && id(d.name) === id(action.expression))?.initializer;
      if (!fn || !ts.isArrowFunction(fn) || !id(action.expression)
          || action.arguments.some(a => !ts.isArrowFunction(a) && !simple(a))) return;
      button = bare(fn.body);
      if (tag(button) !== "button" || !ts.isJsxElement(button)) return;
      const nodes = childText(button);
      const argument = n => action.arguments[fn.parameters.findIndex(p => id(n) && id(p.name) === id(n))];
      if (nodes.length !== 1 || !ts.isJsxExpression(nodes[0]) || argument(nodes[0].expression) !== hit) return;
      callback = argument(attr(button,"onClick"));
    } else {
      if (tag(action) !== "button" || !ts.isJsxElement(action) || childText(action).length !== 1) return;
      button = action;
      callback = attr(button,"onClick");
    }
    const disabled = attr(button,"disabled");
    if (!visible(button) || disabled && (!simple(disabled) || !id(disabled) && !op(disabled)) || attr(button,"aria-disabled") || attr(button,"form")
        || attr(button,"type") && str(attr(button,"type")) !== "button"
        || !callback || !ts.isArrowFunction(callback) || callback.parameters.length
        || path(action,view,n => {
          const local = id(n) && locals.find(d => id(d.name) === id(n));
          return simple(local?.initializer || n) ? true : null;
        }) !== true) return;
    const call = bare(callback.body);
    if (!ts.isCallExpression(call) || !id(call.expression) || call.arguments.length !== 1) return;
    function state(decls, name, bySetter) {
      const decl = decls.find(d => ts.isArrayBindingPattern(d.name) && d.name.elements.length === 2
        && d.name.elements.every(e => ts.isBindingElement(e) && !e.initializer && !e.dotDotDotToken && id(e.name))
        && id(d.name.elements[bySetter ? 1 : 0].name) === name);
      const init = decl?.initializer;
      if (!init || !ts.isCallExpression(init) || init.arguments.length !== 1) return;
      const callee = init.expression, member = ts.isPropertyAccessExpression(callee);
      const ref = member ? callee.expression : callee;
      if (!id(ref)) return;
      const imp = checker.getSymbolAtLocation(ref)?.declarations?.[0];
      if (!imp || imp.isTypeOnly) return;
      if (member ? id(callee.name) !== "useState" || !ts.isNamespaceImport(imp) && !ts.isImportClause(imp)
        : !ts.isImportSpecifier(imp) || id(imp.propertyName || imp.name) !== "useState") return;
      const from = ts.findAncestor(imp,ts.isImportDeclaration);
      if (!from || from.importClause.isTypeOnly || str(from.moduleSpecifier) !== "react") return;
      const [value,setter] = decl.name.elements.map(e => e.name.text);
      return {value,setter,seed:bare(init.arguments[0])};
    }
    const control = state(locals,id(call.expression),true);
    if (!control || control.seed.kind !== K.NullKeyword && str(control.seed) !== "") return;
    const arg = bare(call.arguments[0]);
    let key = str(arg), property;
    if (ts.isObjectLiteralExpression(arg) && props(arg) && arg.properties.length === 1) {
      property = id(arg.properties[0].name);
      key = str(arg.properties[0].initializer);
    }
    if (!key || !/^[\p{L}\p{N}_-]{1,64}$/u.test(key)) return;
    const mounts = collect(view,n => /^[A-Z]/.test(tag(n) || "") && attrs(n).some(a =>
      id(a.name) && id(attr(n,id(a.name))) === control.value));
    if (mounts.length !== 1) return;
    const mount = mounts[0], component = tag(mount);
    let guarded = false;
    if (!visible(mount) || path(mount,view,n => id(bare(n)) === control.value ? (guarded=true) : null) !== true
        || !guarded || collect(sf,n => tag(n) === component).length !== 1) return;
    const decl = checker.getSymbolAtLocation(opening(mount).tagName)?.declarations?.[0];
    const child = decl && ts.isVariableDeclaration(decl) ? decl.initializer : decl;
    if (!child?.body || !ts.isFunctionLike(child) || !ts.isBlock(child.body) || child.parameters.length !== 1
        || !ts.isObjectBindingPattern(child.parameters[0].name) || !root(child)) return;
    const render = root(child), bindings = consts(child.body);
    const sources = new Map();
    for (const p of child.parameters[0].name.elements) {
      if (p.initializer || p.dotDotDotToken || !id(p.name)) return;
      sources.set(id(p.name),id(attr(mount,id(p.propertyName || p.name))));
    }
    const incoming = [...sources.keys()].filter(k => sources.get(k) === control.value);
    if (incoming.length !== 1) return;
    const direct = n => n && ts.isPropertyAccessExpression(n) && id(n.expression) === incoming[0] && id(n.name) === property;
    const aliases = [];
    for (const d of bindings) {
      if (direct(d.initializer) && id(d.name)) aliases.push(id(d.name));
      if (ts.isObjectBindingPattern(d.name) && id(d.initializer) === incoming[0])
        for (const e of d.name.elements) if (!e.initializer && !e.dotDotDotToken && id(e.propertyName || e.name) === property)
          aliases.push(id(e.name));
    }
    const mode = property ? aliases.length === 1 && aliases[0] : incoming[0];
    if (!mode) return;
    const isMode = n => id(n) === mode || direct(n);
    function active(n) {
      n = bare(n);
      if (op(n) === K.AmpersandAmpersandToken || op(n) === K.BarBarToken) {
        const a = active(n.left), b = active(n.right);
        return a === null || b === null ? null : op(n) === K.AmpersandAmpersandToken ? a && b : a || b;
      }
      if ((op(n) === K.EqualsEqualsEqualsToken || op(n) === K.ExclamationEqualsEqualsToken)
          && isMode(n.left) && str(n.right) !== null)
        return (str(n.right) === key) === (op(n) === K.EqualsEqualsEqualsToken);
      return null;
    }
    function choose(n) {
      n = bare(n);
      if (!n || !ts.isConditionalExpression(n)) return n;
      const yes = active(n.condition);
      return yes === null ? null : choose(yes ? n.whenTrue : n.whenFalse);
    }
    if (child.body.statements.some(s => ts.isIfStatement(s))) return;
    const fields = [];
    for (const el of collect(render,jsx)) {
      const type = tag(el);
      if (type && /^[a-z]/.test(type) && !["input","textarea","select"].includes(type)
          && !attr(el,"contentEditable")) continue;
      const shown = path(el,render,active);
      if (shown === false) continue;
      if (!shown || !["input","textarea"].includes(type) || !visible(el)
          || attrs(el).some(a => !["type","value","onChange","rows","cols","className","placeholder",
            "aria-label","aria-describedby","aria-invalid","autoComplete","name","id","maxLength","minLength","required","spellCheck"].includes(id(a.name)))
          || attrs(el).some(a => id(a.name) !== "onChange" && a.initializer && !simple(attr(el,id(a.name))))
          || attr(el,"type") && str(attr(el,"type")) !== "text") return;
      fields.push(el);
    }
    if (fields.length !== 1) return;
    const field = fields[0], binding = id(attr(field,"value"));
    const text = state(bindings,binding,false), change = attr(field,"onChange");
    if (!text || !change || !ts.isArrowFunction(change) || change.parameters.length !== 1) return;
    const write = bare(change.body), event = id(change.parameters[0].name);
    if (!event || change.parameters[0].initializer || !ts.isCallExpression(write)
        || id(write.expression) !== text.setter || event === text.setter || write.arguments.length !== 1) return;
    const read = choose(write.arguments[0]);
    if (!read || !ts.isPropertyAccessExpression(read) || id(read.name) !== "value"
        || !ts.isPropertyAccessExpression(read.expression) || id(read.expression.expression) !== event
        || !["target","currentTarget"].includes(id(read.expression.name))) return;

    // Claim original text only for a direct prop read also rendered in the caller.
    let seed = "unknown";
    const initial = choose(text.seed);
    if (!initial) return;
    if (str(initial) === null) {
      const member = ts.isPropertyAccessExpression(initial);
      const source = sources.get(id(member ? initial.expression : initial));
      if (!source || source === control.value) return;
      if (collect(view,n => {
        if (!ts.isJsxExpression(n) || !ts.isJsxElement(n.parent) || !n.expression) return false;
        const x = n.expression;
        return (member ? ts.isPropertyAccessExpression(x) && id(x.expression) === source && id(x.name) === id(initial.name)
          : id(x) === source) && path(n,view,() => null) === true;
      }).length) seed = "original";
    }
    const resolve = n => id(n) ? bindings.find(d => id(d.name) === id(n))?.initializer : n;
    function hint(n) {
      const value = resolve(n);
      if (str(value)) return str(value);
      if (!value || !ts.isElementAccessExpression(value) || !isMode(value.argumentExpression)) return;
      const obj = resolve(value.expression);
      if (obj && ts.isObjectLiteralExpression(obj) && props(obj))
        return str(obj.properties.find(p => id(p.name) === key)?.initializer);
    }
    const hints = [hint(attr(field,"placeholder")),hint(attr(field,"aria-label"))];
    const label = ts.findAncestor(field,n => tag(n) === "label");
    if (label) hints.push(label.children.filter(ts.isJsxText).map(n => n.text.trim()).join(" ").trim());
    const start = field.getStart(sf);
    const {line,character} = sf.getLineAndCharacterOfPosition(start);
    return { index, line:line+1, column:1+[...sf.text.slice(start-character,start)].length,
      tag:tag(field), component, mode:mode + " === " + JSON.stringify(key), binding, seed,
      fieldHints:[...new Set(hints.filter(Boolean))] };
  }

  const matches = [];
  for (const [index,[ext,source]] of units.entries()) {
    const {sf, errors, checker} = inspect(ext, source);
    if (errors.length) return [];
    for (const hit of collect(sf,n => str(n) === caption || ts.isJsxText(n) && n.text.trim() === caption))
      matches.push({sf,checker,index,hit});
  }
  const target = matches.length === 1 && trace(matches[0]);
  return target ? [target] : [];
};
