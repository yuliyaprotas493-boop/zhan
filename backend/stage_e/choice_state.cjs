"use strict";

// Inspect the very same syntax trees as the action graph. Never execute JSX.
module.exports = function choices(ts, inspect, input) {
  const K = ts.SyntaxKind;
  const id = n => n && ts.isIdentifier(n) ? n.text : "";
  const str = n => n && ts.isStringLiteralLike(n) ? n.text : null;
  const bare = n => n && ts.isParenthesizedExpression(n) ? bare(n.expression) : n;
  const tag = n => n && ts.isJsxElement(n) && id(n.openingElement.tagName);
  const attrs = n => n.openingElement.attributes.properties;
  const children = n => n.children.filter(c => !ts.isJsxText(c) || c.text.trim());
  const one = xs => xs.length === 1 ? xs[0] : undefined;
  const unique = xs => new Set(xs).size === xs.length;
  const attr = (el,name) => {
    const x = attrs(el).find(a => id(a.name) === name)?.initializer;
    return x && ts.isJsxExpression(x) ? bare(x.expression) : x;
  };
  const hidden = s => /\b(hidden|invisible|sr-only)\b/.test(s);
  function visible(el) {
    const names = attrs(el).map(a => id(a.name));
    if (!unique(names) || names.some(n => !n ||
        /^(hidden|inert|role|disabled|aria-(?!label$)|onClickCapture|dangerouslySetInnerHTML)/.test(n))) return false;
    const style = attr(el,"style");
    if (style && (!ts.isObjectLiteralExpression(style) || style.properties.some(p =>
      !ts.isPropertyAssignment(p) || !/^(margin|padding)/.test(id(p.name))))) return false;
    const css = attr(el,"className");
    return (!css || tag(el) === "button" || str(css) !== null) && !hidden(str(css) || "");
  }
  function ref(n) {
    if (id(n)) return id(n);
    if (!n || !ts.isPropertyAccessExpression(n) || n.questionDotToken || !id(n.name)) return "";
    const root = ref(n.expression);
    return root && root + "." + id(n.name);
  }
  function owner(fn) {
    if (ts.isFunctionDeclaration(fn) && ts.isSourceFile(fn.parent)) return id(fn.name);
    if (ts.isArrowFunction(fn) && ts.isVariableDeclaration(fn.parent) && fn.parent.parent.flags & ts.NodeFlags.Const
        && ts.isSourceFile(fn.parent.parent.parent.parent)) return id(fn.parent.name);
  }
  function title(site) {
    let node = site;
    for (let depth = 0; depth < 3; depth++) {
      const group = node.parent;
      if (!tag(group) || !visible(group)) return;
      const items = children(group);
      if (one(items) === node) {
        const label = str(attr(group,"aria-label"));
        if (label) return label;
        node = group;
        continue;
      }
      const heading = items[0];
      if (items.length !== 2 || items[1] !== node || !/^(h[1-6]|span|p|legend|strong)$/.test(tag(heading))
          || !visible(heading) || attrs(heading).some(a => !["id","className"].includes(id(a.name)))) return;
      const text = one(children(heading));
      if (text && ts.isJsxText(text)) return text.text.trim();
      return;
    }
  }
  function gate(n) {
    n = bare(n);
    if (ref(n)) return true;
    if (!ts.isBinaryExpression(n)) return false;
    if (n.operatorToken.kind === K.AmpersandAmpersandToken) return gate(n.left) && gate(n.right);
    return [K.EqualsEqualsEqualsToken,K.ExclamationEqualsEqualsToken].includes(n.operatorToken.kind) &&
      ref(n.left) && (str(n.right) !== null || n.right.kind === K.NullKeyword);
  }
  function rendered(site,fn) {
    for (let n = site; n && n !== fn; n = n.parent) {
      const p = n.parent;
      if (ts.isReturnStatement(p)) return p.parent === fn.body && fn.body.statements[fn.body.statements.length-1] === p
        && !fn.body.statements.slice(0,-1).some(s => ts.isReturnStatement(s) || ts.isThrowStatement(s) || ts.isIfStatement(s));
      if (p === fn) return n === fn.body;
      if (ts.isJsxElement(p)) {
        if (!/^[a-z]/.test(tag(p)) || !visible(p)) return false;
      } else if (ts.isConditionalExpression(p) && p.condition !== n ||
                 ts.isBinaryExpression(p) && p.right === n && p.operatorToken.kind === K.AmpersandAmpersandToken) {
        const test = bare(ts.isBinaryExpression(p) ? p.left : p.condition);
        if (!gate(test)) return false;
      } else if (!ts.isJsxFragment(p) && !ts.isParenthesizedExpression(p) && !ts.isJsxExpression(p)) return false;
    }
    return false;
  }
  function comparison(css) {
    if (!css) return;
    if (ts.isTemplateExpression(css) && css.templateSpans.length === 1 && !hidden(css.head.text + css.templateSpans[0].literal.text))
      css = bare(css.templateSpans[0].expression);
    if (ts.isBinaryExpression(css) && css.operatorToken.kind === K.PlusToken && str(css.left) && !hidden(str(css.left)))
      css = bare(css.right);
    if (!ts.isConditionalExpression(css)) return;
    const on = str(css.whenTrue), off = str(css.whenFalse), test = bare(css.condition);
    if (!on || off === null || on.trim() === off.trim() || hidden(on+ " "+off) || !on.trim()
        || !ts.isBinaryExpression(test) || test.operatorToken.kind !== K.EqualsEqualsEqualsToken) return;
    // Require a nonempty class token added only in the true branch.
    const tokens = s => s.trim().split(/\s+/).filter(Boolean);
    const active = new Set(tokens(on)), base = new Set(tokens(off));
    if (active.size <= base.size || [...base].some(k => !active.has(k))) return;
    return test;
  }

  function analyze({sf, checker, errors}) {
    if (errors.length) throw Error("invalid input");
    const groups = [], hooks = [], titles = [];
    const decl = n => one(checker.getSymbolAtLocation(n)?.declarations || []);
    function hook(n) {
      if (!ts.isArrayBindingPattern(n.name) || n.name.elements.length !== 2 || !n.initializer ||
          !ts.isCallExpression(n.initializer) || !(n.parent.flags & ts.NodeFlags.Const)) return;
      const callee = n.initializer.expression;
      const member = ts.isPropertyAccessExpression(callee);
      const imp = decl(member ? callee.expression : callee);
      if (!imp || ts.isTypeOnlyImportDeclaration(imp) || (member ? id(callee.name) !== "useState" ||
          !ts.isNamespaceImport(imp) && !ts.isImportClause(imp)
        : !ts.isImportSpecifier(imp) || id(imp.propertyName || imp.name) !== "useState")) return;
      const from = ts.findAncestor(imp,ts.isImportDeclaration);
      const fn = ts.findAncestor(n,ts.isFunctionLike);
      if (!from || str(from.moduleSpecifier) !== "react" || !fn || n.parent.parent.parent !== fn.body ||
          n.name.elements.some(e => !id(e.name) || e.initializer || e.dotDotDotToken)) return;
      hooks.push([owner(fn),...n.name.elements.map(e => id(e.name))]);
    }

    function choice(call) {
      if (!ts.isPropertyAccessExpression(call.expression) || id(call.expression.name) !== "map" ||
          !ts.isJsxExpression(call.parent) || call.questionDotToken || call.expression.questionDotToken) return;
      const fn = ts.findAncestor(call,ts.isFunctionLike), cb = one(call.arguments);
      if (!fn || !owner(fn) || !cb || !ts.isArrowFunction(cb) || cb.modifiers?.length || cb.parameters.length !== 1) return;
      const btn = bare(cb.body), param = cb.parameters[0];
      if (tag(btn) !== "button") return;
      const label = title(call.parent);
      if (!label || !rendered(call.parent,fn)) return;
      titles.push(label);
      if (!visible(btn) || param.initializer || param.dotDotDotToken ||
          attrs(btn).some(a => !["key","type","onClick","className"].includes(id(a.name)) || !a.initializer)
          || str(attr(btn,"type")) !== "button") return;
      const pair = ts.isArrayBindingPattern(param.name);
      if (pair && (param.name.elements.length !== 2 || param.name.elements.some(e => !id(e.name) || e.initializer || e.dotDotDotToken))) return;
      const value = pair ? id(param.name.elements[0].name) : id(param.name);
      const caption = pair ? id(param.name.elements[1].name) : value;
      const child = one(children(btn));
      if (!value || !child || !ts.isJsxExpression(child) || id(child.expression) !== caption || id(attr(btn,"key")) !== value) return;
      let array = bare(call.expression.expression);
      if (id(array)) {
        const d = decl(array);
        if (!d || !ts.isVariableDeclaration(d) || !(d.parent.flags & ts.NodeFlags.Const) || !d.initializer) return;
        // A mutable array used elsewhere could be emptied or reordered.
        let references = 0;
        function count(n) {
          if (id(n) === id(array) && decl(n) === d) references++;
          ts.forEachChild(n,count);
        }
        count(sf);
        if (references !== 2) return;
        array = bare(d.initializer);
      }
      if (ts.isAsExpression(array)) array = bare(array.expression);
      if (!ts.isArrayLiteralExpression(array) || array.elements.length < 2 || array.elements.length > 24) return;
      const values = [], options = [];
      for (const e of array.elements) {
        if (pair && (!ts.isArrayLiteralExpression(e) || e.elements.length !== 2)) return;
        values.push(str(pair ? e.elements[0] : e));
        options.push(str(pair ? e.elements[1] : e));
      }
      if (values.some(x => !x) || options.some(x => !x?.trim()) || !unique(values) || !unique(options)) return;

      const eq = comparison(attr(btn,"className")), click = attr(btn,"onClick");
      if (!eq || !click || !ts.isArrowFunction(click) || click.parameters.length || click.modifiers?.length) return;
      const left = ref(eq.left), right = ref(eq.right), selected = left === value ? right : right === value ? left : "";
      const activation = bare(click.body);
      if (!selected || selected === value || !ts.isCallExpression(activation) || activation.questionDotToken) return;
      const setter = ref(activation.expression), arg = one(activation.arguments);
      if (!setter || !arg) return;
      let state = selected;
      if (ts.isArrowFunction(arg)) {
        const previous = one(arg.parameters), next = bare(arg.body);
        if (!previous || !id(previous.name) || previous.initializer || previous.dotDotDotToken || arg.modifiers?.length ||
            !ts.isObjectLiteralExpression(next) || next.properties.length !== 2) return;
        const [spread, prop] = next.properties;
        if (!ts.isSpreadAssignment(spread) || id(spread.expression) !== id(previous.name)
            || !ts.isPropertyAssignment(prop) || !id(prop.name) || id(prop.name) === "__proto__"
            || !selected.endsWith("."+id(prop.name)) || id(prop.initializer) !== value
            || id(previous.name) === value) return;
        state = selected.slice(0,-1-id(prop.name).length);
      } else if (id(arg) !== value) return;
      if (!state || [value,caption].includes(state.split(".")[0]) || [value,caption].includes(setter.split(".")[0])) return;
      const start = btn.getStart(sf), pos = sf.getLineAndCharacterOfPosition(start);
      groups.push({component:owner(fn),label,options,state,setter,expression:left+" === "+right,
        first:pos.line+1,last:sf.getLineAndCharacterOfPosition(btn.end).line+1,
        column:1+[...sf.text.slice(start-pos.character,start)].length});
    }
    function visit(n) {
      if (ts.isVariableDeclaration(n)) hook(n);
      if (ts.isCallExpression(n)) choice(n);
      ts.forEachChild(n,visit);
    }
    visit(sf);
    return {groups,hooks,titles};
  }
  return input.map(unit => {
    let facts;
    const [graph] = require("./action_map.cjs")(ts,(ext,text) => {
      const parsed = inspect(ext,text);
      facts = analyze(parsed);
      return parsed;
    },[unit]);
    return {...graph,...facts};
  });
};
