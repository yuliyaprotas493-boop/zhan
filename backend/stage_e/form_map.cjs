"use strict";

// Received from ts_preflight.cjs. No filenames, compiler resolution, or evaluation.
module.exports = function forms(ts, inspect, [caption, units]) {
  const K = ts.SyntaxKind;
  function bare(n) {
    while (n && ts.isParenthesizedExpression(n)) n = n.expression;
    return n;
  }
  const id = n => n && ts.isIdentifier(n) ? n.text : null;
  const literal = n => n && ts.isStringLiteralLike(n) ? n.text : null;
  const not = n => ts.isPrefixUnaryExpression(n) && n.operator === K.ExclamationToken;
  const op = n => ts.isBinaryExpression(n) && n.operatorToken.kind;
  const tag = n => ts.isJsxElement(n) ? n.openingElement : n;
  const attr = (el, name) => {
    const a = tag(el).attributes.properties.find(p => id(p.name) === name);
    if (!a) return null;
    return a.initializer && ts.isJsxExpression(a.initializer) ? bare(a.initializer.expression) : a.initializer || a;
  };
  function visible(el) {
    const names = tag(el).attributes.properties.map(a => id(a.name));
    return !names.includes(null) && new Set(names).size === names.length
      && !names.some(x => ["hidden", "aria-hidden", "form"].includes(x));
  }
  function split(n, kind) {
    n = bare(n);
    return op(n) === kind ? [...split(n.left, kind), ...split(n.right, kind)] : [n];
  }

  // A single lexical scope: component parameters and preceding top-level
  // constants. Never borrow a binding from another component or a callback.
  function component(fn, name, index, sf) {
    const locals = new Set(), constants = new Map(), aliases = new Map();
    function bind(pattern, value) {
      if (id(pattern)) {
        locals.add(pattern.text);
        if (value) constants.set(pattern.text, bare(value));
      } else if (ts.isBindingPattern(pattern)) {
        for (const x of pattern.elements) if (ts.isBindingElement(x) && id(x.name)) {
          locals.add(x.name.text);
          if (ts.isObjectBindingPattern(pattern) && id(value) && !x.initializer && !x.dotDotDotToken)
            aliases.set(x.name.text, value.text + "." + id(x.propertyName || x.name));
        }
      }
    }
    for (const p of fn.parameters) bind(p.name);
    let root = fn.body;
    if (ts.isBlock(root)) {
      for (const s of root.statements) {
        if (ts.isReturnStatement(s)) { root = s.expression; break; }
        if (ts.isVariableStatement(s) && s.declarationList.flags & ts.NodeFlags.Const)
          for (const d of s.declarationList.declarations) bind(d.name, d.initializer);
      }
    }
    root = bare(root);
    if (!root || !(ts.isJsxElement(root) || ts.isJsxFragment(root))) return;
    const local = n => locals.has(id(n)) && /^[A-Za-z_$][\w$]*$/.test(n.text) ? n.text : null;
    const resolve = n => constants.get(id(n)) || n;
    function labelValues(n) {
      n = resolve(n);
      if (literal(n) !== null) return [{ text: n.text }];
      if (!n || !ts.isElementAccessExpression(n) || !local(n.argumentExpression)) return [];
      const object = resolve(bare(n.expression)), values = [], keys = new Set();
      if (!ts.isObjectLiteralExpression(object)) return [];
      for (const p of object.properties) {
        if (!ts.isPropertyAssignment(p)) return [];
        const key = id(p.name) || literal(p.name);
        if (!key || key === "__proto__" || keys.has(key) || literal(p.initializer) === null) return [];
        keys.add(key);
        values.push({ text: p.initializer.text, mode: n.argumentExpression.text, key });
      }
      return values;
    }
    function analyze(button, choice, pending) {
      const {mode, key} = choice;
      const {line, character} = sf.getLineAndCharacterOfPosition(button.getStart(sf));
      const lines = sf.text.split(/\r\n|\r|\n/);
      if (!/^[ \t]*$/.test(lines[line].slice(0, character))
          || lines[line].match(/<button\b/g)?.length !== 1
          || lines.indexOf(lines[line]) !== lines.lastIndexOf(lines[line])
          || !attr(button, "disabled")) return;
      let area = button.parent;
      while (area !== root && !(ts.isJsxElement(area) && id(tag(area).tagName) === "form")) area = area.parent;
      const isMode = n => !!mode && (id(n) === mode || (ts.isPropertyAccessExpression(n)
        && aliases.get(mode) === id(n.expression) + "." + id(n.name)));
      // Three-valued visibility: never assume a conditional input is present.
      function active(n) {
        n = bare(n);
        if (!mode) return null;
        if (not(n)) {
          const x = active(n.operand);
          return x === null ? null : !x;
        }
        if (op(n) === K.AmpersandAmpersandToken || op(n) === K.BarBarToken) {
          const a = active(n.left), b = active(n.right);
          return a === null || b === null ? null : op(n) === K.BarBarToken ? a || b : a && b;
        }
        if ((op(n) === K.EqualsEqualsEqualsToken || op(n) === K.ExclamationEqualsEqualsToken)
            && isMode(n.left) && literal(n.right) !== null)
          return (literal(n.right) === key) === (op(n) === K.EqualsEqualsEqualsToken);
        if (ts.isCallExpression(n) && ts.isPropertyAccessExpression(n.expression)
            && id(n.expression.name) === "includes" && n.arguments.length === 1 && isMode(n.arguments[0])) {
          const receiver = n.expression.expression;
          if (ts.isArrayLiteralExpression(receiver) && receiver.elements.every(x => literal(x) !== null))
            return receiver.elements.some(x => x.text === key);
        }
        return null;
      }
      function hint(n) {
        const values = labelValues(n).filter(v => !v.mode || v.mode === mode && v.key === key);
        return values.length === 1 ? values[0].text : "";
      }
      const fields = new Map();
      function inputs(n, label) {
        if (ts.isJsxExpression(n) && n.expression) {
          const seq = split(n.expression, K.AmpersandAmpersandToken);
          const child = seq.pop();
          if (seq.every(x => active(x) === true)) inputs(child, label);
        } else if (ts.isJsxFragment(n)) {
          for (const c of n.children) inputs(c, label);
        } else if (ts.isJsxElement(n) || ts.isJsxSelfClosingElement(n)) {
          const kind = id(tag(n).tagName);
          if (!kind || !/^[a-z]/.test(kind) || !visible(n) || kind === "form" && n !== area) return;
          if (kind === "input" || kind === "textarea") {
            const type = attr(n, "type"), field = local(attr(n, "value"));
            if (!field || type && !["text", "search", "email", "url", "tel"].includes(literal(type))) return;
            const hints = [hint(attr(n, "placeholder")), hint(attr(n, "aria-label")), label]
              .filter(x => x && x.length <= 120 && !/[\p{Cc}\p{Cf}]/u.test(x));
            fields.set(field, fields.has(field) ? null : [...new Set(hints)]);
          } else if (ts.isJsxElement(n)) {
            if (kind === "label") label = n.children.filter(ts.isJsxText).map(x => x.text.trim()).join(" ").trim();
            for (const c of n.children) inputs(c, label);
          }
        }
      }
      inputs(area, "");

      // Flatten only top-level alternatives. Preserve the local name (if any)
      // whose truth determines the final alternative after earlier ones fail.
      const parts = [];
      function expand(n, alias, depth) {
        if (depth > 6 || parts.length > 24) return false;
        if (op(n) === K.BarBarToken)
          return split(n, K.BarBarToken).every(x => expand(x, alias, depth + 1));
        const init = constants.get(local(n));
        if (init && (op(init) || not(init) || ts.isCallExpression(init)))
          return expand(init, local(n), depth + 1);
        const terms = split(n, K.AmpersandAmpersandToken), atom = terms.pop();
        for (const term of terms) {
          const yes = active(term);
          if (yes === false) return true;
          if (yes === null) return false;
        }
        parts.push({ alias, atom, evidence: n.getText(sf) });
        return true;
      }
      if (!expand(attr(button, "disabled"), null, 0)) return;
      function input(n) {
        if (local(n) && fields.get(n.text)) return { field: n.text, test: n.text };
        if (ts.isCallExpression(n) && ts.isPropertyAccessExpression(n.expression)
            && id(n.expression.name) === "trim" && !n.arguments.length) {
          const field = local(n.expression.expression);
          if (field && fields.get(field)) return { field, test: field + ".trim()" };
        }
      }
      function reference(n) {
        return local(n) || ts.isPropertyAccessExpression(n) && id(n.name) && reference(n.expression);
      }
      function classify(n) {
        let v;
        if (not(n)) {
          const x = bare(n.operand);
          if ((v = input(x))) return { field: v.field, test: "!" + v.test, kind: "empty" };
          if (ts.isPropertyAccessExpression(x) && id(x.name) === "length" && (v = input(x.expression)))
            return { field: v.field, test: "!" + v.test + ".length", kind: "empty" };
        }
        if (ts.isCallExpression(n) && ts.isPropertyAccessExpression(n.expression)
            && id(n.expression.name) === "includes" && reference(n.expression.expression)
            && n.arguments.length === 1 && (v = input(n.arguments[0])))
          return { field: v.field, kind: "duplicate" };
        if (op(n) === K.EqualsEqualsEqualsToken && (v = input(n.left))) {
          if (literal(n.right) === "") return { field: v.field, test: v.test + ' === ""', kind: "empty" };
          if (reference(n.right) && id(n.right) !== v.field) return { field: v.field, kind: "unchanged" };
        }
        if (op(n) && ts.isPropertyAccessExpression(n.left) && id(n.left.name) === "length"
            && ts.isNumericLiteral(n.right) && /^\d{1,7}$/.test(n.right.text)) {
          const sign = ts.tokenToString(op(n));
          if (![">", "<", ">=", "<=", "==="].includes(sign)) return;
          const x = n.left.expression;
          const spread = ts.isArrayLiteralExpression(x) && x.elements.length === 1 && ts.isSpreadElement(x.elements[0]);
          if ((v = input(spread ? x.elements[0].expression : x))) {
            const test = (spread ? "[..." + v.test + "]" : v.test) + ".length " + sign + " " + n.right.text;
            return { field: v.field, test, kind: sign === "===" && n.right.text === "0" ? "empty" : "length" };
          }
        }
      }

      // No source fragments are spliced into tests. Only primitive string
      // checks, static mode keys and reads of already evaluated locals.
      const prefix = mode ? [mode + " === " + JSON.stringify(key)] : [], guards = [];
      let field;
      for (const { atom, alias, evidence } of parts) {
        if (local(atom) && !fields.has(atom.text)) {
          prefix.push("!" + atom.text);
          continue;
        }
        const rule = classify(atom);
        if (!rule || field && field !== rule.field || evidence.length > 240) return;
        if (!field) {
          field = rule.field;
          prefix.push('typeof ' + field + ' === "string"');
        }
        // Do not repeat a property read, getter or opaque method call.
        const test = rule.test || (alias && atom === parts[parts.length - 1].atom && alias);
        if (!test) return;
        const condition = [...prefix, test].join(" && ");
        if (condition.length > 240) return;
        guards.push({ kind: rule.kind, condition, evidence });
        prefix.push(test.startsWith("!") ? "!" + test : "!(" + test + ")");
      }
      if (!guards.length || guards.length > 8 || pending && !prefix.includes("!" + pending)) return;
      return { index, line: line + 1, component: name, fieldHints: fields.get(field), guards };
    }
    function visit(el) {
      if (ts.isJsxFragment(el)) {
        for (const c of el.children) visit(c);
      } else if (ts.isJsxElement(el)) {
        const type = id(tag(el).tagName);
        if (!type || !/^[a-z]/.test(type) || !visible(el)) return;
        if (type !== "button") {
          for (const c of el.children) visit(c);
          return;
        }
        const children = el.children.filter(c => !ts.isJsxText(c) || c.text.trim());
        if (children.length !== 1 || el === root) return;
        const c = children[0];
        let content = ts.isJsxExpression(c) ? bare(c.expression) : c, pending;
        if (!content) return;
        if (ts.isConditionalExpression(content)) {
          pending = local(content.condition);
          if (!pending || literal(content.whenTrue) === null) return;
          content = content.whenFalse;
        }
        const choices = ts.isJsxText(content) ? [{ text: content.text.trim() }] : labelValues(content);
        for (const choice of choices) if (choice.text === caption) {
          recognized.add(el);
          if (++count > 1) return;
          result = analyze(el, choice, pending);
        }
      }
    }
    visit(root);
  }
  // A second literal button can still be ambiguous in a conditional branch
  // or callback which we deliberately do not propose to modify.
  const recognized = new WeakSet();
  function ambiguous(n) {
    if (ts.isJsxElement(n) && id(tag(n).tagName) === "button" && !recognized.has(n)
        && n.children.some(c => ts.isJsxText(c) && c.text.trim() === caption ||
          ts.isJsxExpression(c) && literal(c.expression) === caption)) return true;
    return ts.forEachChild(n, ambiguous);
  }
  let result, count = 0;
  for (const [index, [ext, source]] of units.entries()) {
    const { sf, errors } = inspect(ext, source);
    if (errors.length) return [];
    for (const s of sf.statements) {
      if (ts.isFunctionDeclaration(s) && s.body && id(s.name)) component(s, s.name.text, index, sf);
      if (ts.isVariableStatement(s) && s.declarationList.flags & ts.NodeFlags.Const)
        for (const d of s.declarationList.declarations)
          if (id(d.name) && d.initializer && (ts.isArrowFunction(d.initializer) || ts.isFunctionExpression(d.initializer)))
            component(d.initializer, d.name.text, index, sf);
    }
    if (ambiguous(sf)) return [];
  }
  return count === 1 && result ? [result] : [];
};
