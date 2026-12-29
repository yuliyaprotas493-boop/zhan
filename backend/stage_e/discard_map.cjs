"use strict";

// Follow a single local React state transition in each direction. No JSX,
// imports, callbacks or project-supplied expressions are evaluated.
module.exports = function discard(ts, inspect, [wish, units]) {
  const K = ts.SyntaxKind;
  const id = n => n && ts.isIdentifier(n) ? n.text : null;
  const str = n => n && ts.isStringLiteralLike(n) ? n.text : null;
  const bare = n => n && ts.isParenthesizedExpression(n) ? bare(n.expression) : n;
  const op = n => ts.isBinaryExpression(n) && n.operatorToken.kind;
  const jsx = n => ts.isJsxElement(n) || ts.isJsxSelfClosingElement(n);
  const opening = n => ts.isJsxElement(n) ? n.openingElement : n;
  const tag = n => jsx(n) && id(opening(n).tagName);
  const attrs = n => opening(n).attributes.properties;
  const attr = (el, key) => {
    const a = attrs(el).find(p => id(p.name) === key);
    const v = a?.initializer;
    return v && ts.isJsxExpression(v) ? bare(v.expression) || a : v || a;
  };
  function visible(el) {
    const names = attrs(el).map(a => id(a.name));
    return new Set(names).size === names.length && !names.some(name => !name ||
      ["hidden","aria-hidden","inert","style","dangerouslySetInnerHTML","onClickCapture"].includes(name))
      && !/\b(hidden|invisible)\b/.test(str(attr(el,"className")) || "");
  }
  function collect(root, test) {
    const out = [];
    function visit(n) {
      if (test(n)) out.push(n);
      ts.forEachChild(n, visit);
    }
    visit(root);
    return out;
  }
  function one(items) { return items.length === 1 ? items[0] : undefined; }
  function label(el) {
    if (!ts.isJsxElement(el)) return;
    const c = one(el.children.filter(n => !ts.isJsxText(n) || n.text.trim()));
    if (c) return ts.isJsxText(c) ? c.text.trim() : ts.isJsxExpression(c) ? c.expression : undefined;
  }
  const caption = n => typeof n === "string" ? n : str(n);
  function member(n, depth = 0) {
    if (id(n)) return id(n);
    if (!n || n.questionDotToken || depth >= 6 ||
        !ts.isPropertyAccessExpression(n) && !ts.isElementAccessExpression(n)) return;
    const base = member(n.expression, depth + 1);
    if (!base) return;
    if (id(n.name)) return base + "." + id(n.name);
    if (n.argumentExpression && ts.isNumericLiteral(n.argumentExpression))
      return base + "[" + n.argumentExpression.text + "]";
  }
  function unaryCall(fn) {
    if (!fn || !ts.isArrowFunction(fn) || fn.parameters.length || fn.modifiers?.length) return;
    const c = bare(fn.body);
    return ts.isCallExpression(c) && id(c.expression) && !c.questionDotToken && c.arguments.length === 1 ? c : null;
  }
  // Only map callbacks may intervene between an opener and the parent return.
  function rendered(n, end, test, allowMap = false) {
    let known = true;
    while (n && n !== end) {
      const p = n.parent;
      if (!p) return null;
      if (op(p) === K.AmpersandAmpersandToken && p.right === n || ts.isConditionalExpression(p) && p.condition !== n) {
        const yes = test(ts.isBinaryExpression(p) ? p.left : p.condition);
        if (yes == null) known = false;
        else if (yes === (ts.isConditionalExpression(p) && p.whenFalse === n)) return false;
      } else if (jsx(p)) {
        if (!/^[a-z]/.test(tag(p) || "") || !visible(p) || attr(p,"disabled")) known = false;
      } else if (allowMap && ts.isArrowFunction(p) && ts.isCallExpression(p.parent)
          && ts.isPropertyAccessExpression(p.parent.expression) && id(p.parent.expression.name) === "map"
          && one(p.parent.arguments) === p) {
        n = p.parent;
        continue;
      } else if (!ts.isJsxExpression(p) && !ts.isJsxFragment(p) && !ts.isParenthesizedExpression(p)) known = false;
      n = p;
    }
    return n && known ? true : null;
  }

  const counts = new Map();
  function inspectUnit({sf, checker}, index) {
    const decl = n => n && one(checker.getSymbolAtLocation(n)?.declarations || []);
    function state(ref, slot, component) {
      const binding = decl(ref);
      if (!binding || !ts.isBindingElement(binding) || !ts.isArrayBindingPattern(binding.parent)) return;
      const pair = binding.parent.elements, d = binding.parent.parent, init = d.initializer;
      if (pair.length !== 2 || pair[slot] !== binding || pair.some(b => !id(b.name) || b.initializer || b.dotDotDotToken)
          || d.parent.parent.parent !== component.body || !(d.parent.flags & ts.NodeFlags.Const)
          || !init || !ts.isCallExpression(init) || init.arguments.length !== 1) return;
      const fn = init.expression, namespace = ts.isPropertyAccessExpression(fn);
      const imp = decl(namespace ? fn.expression : fn);
      if (!imp || imp.isTypeOnly || (namespace ? id(fn.name) !== "useState" ||
          !ts.isNamespaceImport(imp) && !ts.isImportClause(imp)
        : !ts.isImportSpecifier(imp) || id(imp.propertyName || imp.name) !== "useState")) return;
      const from = ts.findAncestor(imp, ts.isImportDeclaration);
      if (!from || from.importClause.isTypeOnly || str(from.moduleSpecifier) !== "react") return;
      return {value:pair[0], setter:pair[1], seed:bare(init.arguments[0])};
    }

    function trace(call, opener, site) {
      const parent = ts.findAncestor(site, n => ts.isFunctionLike(n) && n.body && ts.isBlock(n.body));
      if (!parent) return;
      const view = bare(one(parent.body.statements.filter(ts.isReturnStatement))?.expression);
      const control = state(call.expression,1,parent);
      if (!view || !control || control.seed.kind !== K.NullKeyword
          || !rendered(site,view,n => n.kind === K.FalseKeyword ? false : true,true)) return;
      const mount = one(collect(view,n => /^[A-Z]/.test(tag(n) || "") && attrs(n).some(a =>
        id(a.name) && decl(attr(n,id(a.name))) === control.value)));
      let gated = false;
      if (!mount || !visible(mount) || !rendered(mount,view,n =>
          decl(bare(n)) === control.value ? (gated = true) : null) || !gated) return;
      const component = tag(mount), def = decl(opening(mount).tagName);
      if (!def || collect(sf,n => tag(n) === component).length !== 1) return;
      const child = ts.isVariableDeclaration(def) ? def.initializer : def;
      if (!child?.body || !ts.isBlock(child.body) || !ts.isFunctionLike(child)
          || child.parameters.length !== 1 || !ts.isObjectBindingPattern(child.parameters[0].name)) return;
      const render = bare(one(child.body.statements.filter(ts.isReturnStatement))?.expression);
      if (!render || child.body.statements.some(ts.isIfStatement)) return;
      const props = new Map();
      for (const b of child.parameters[0].name.elements) {
        if (!id(b.name) || b.initializer || b.dotDotDotToken) return;
        props.set(b,attr(mount,id(b.propertyName || b.name)));
      }
      const incoming = one([...props.keys()].filter(b => decl(props.get(b)) === control.value));
      if (!incoming) return;
      // The same setter must both mount and dismiss this instance. Reject
      // wrappers, existing confirmations, side effects and non-null redirects.
      const button = one(collect(render,n => tag(n) === "button" && caption(label(n))
        && wish.includes(caption(label(n)))));
      if (!button || !visible(button) || str(attr(button,"type")) !== "button" || attr(button,"form")
          || attr(button,"aria-disabled") || attr(button,"disabled") && !props.has(decl(attr(button,"disabled")))) return;
      const form = ts.findAncestor(button,n => tag(n) === "form");
      const cb = attr(button,"onClick"), callback = id(cb);
      if (!form || !callback || !props.has(decl(cb)) || cb.parent.parent.getText(sf) !== "onClick={" + callback + "}"
          || checker.resolveName("window",cb,ts.SymbolFlags.Value,false)) return;
      const reset = unaryCall(props.get(decl(cb)));
      if (!reset || decl(reset.expression) !== control.setter || reset.arguments[0].kind !== K.NullKeyword) return;
      const line = sf.getLineAndCharacterOfPosition(cb.getStart(sf)).line + 1;
      const action = caption(label(button));
      const modes = [];
      function keys(n, path) {
        if (str(n) && /^[\w-]{1,64}$/.test(str(n))) modes.push({key:str(n),path});
        if (ts.isObjectLiteralExpression(n)) {
          const names = n.properties.map(p => id(p.name));
          if (new Set(names).size !== names.length || names.some(x => !x || x === "__proto__")
              || n.properties.some(p => !ts.isPropertyAssignment(p) && !ts.isShorthandPropertyAssignment(p))) return;
          for (const p of n.properties) if (ts.isPropertyAssignment(p)) keys(p.initializer,[...path,id(p.name)]);
        }
      }
      keys(bare(call.arguments[0]),[]);
      if (modes.length !== 1) return;
      const {key,path} = modes[0];
      // Another route using the same discriminator would silently widen
      // the edit to an opener the user did not mention.
      for (const c of collect(parent.body,n => ts.isCallExpression(n) && n !== call
          && id(n.expression) && decl(n.expression) === control.setter)) {
        let value = bare(one(c.arguments));
        if (value?.kind === K.NullKeyword) continue;
        for (const field of path) {
          if (!value || !ts.isObjectLiteralExpression(value) || value.properties.some(ts.isSpreadAssignment)) return;
          value = one(value.properties.filter(p => id(p.name) === field))?.initializer;
        }
        if (!str(value) || str(value) === key) return;
      }
      const direct = [id(incoming.name),...path].join(".");
      const roots = new Set([...props.keys()].filter(b => id(props.get(b))).map(b => id(b.name)));
      const aliases = [];
      for (const s of child.body.statements) {
        if (!ts.isVariableStatement(s) || !(s.declarationList.flags & ts.NodeFlags.Const)) continue;
        for (const d of s.declarationList.declarations) {
          if (id(d.name) && member(d.initializer) === direct) aliases.push(id(d.name));
          if (ts.isObjectBindingPattern(d.name)) for (const b of d.name.elements)
            if (!b.initializer && !b.dotDotDotToken && id(b.name)
                && member(d.initializer) + "." + id(b.propertyName || b.name) === direct) aliases.push(id(b.name));
        }
      }
      const mode = one(aliases) || direct;
      function active(n) {
        n = bare(n);
        if (op(n) === K.AmpersandAmpersandToken || op(n) === K.BarBarToken) {
          const a = active(n.left), b = active(n.right);
          if (a == null || b == null) return null;
          return op(n) === K.AmpersandAmpersandToken ? a && b : a || b;
        }
        if ([K.EqualsEqualsEqualsToken,K.ExclamationEqualsEqualsToken].includes(op(n))
            && [mode,direct].includes(member(n.left)) && str(n.right) !== null)
          return (str(n.right) === key) === (op(n) === K.EqualsEqualsEqualsToken);
        return null;
      }
      function choose(n) {
        n = bare(n);
        if (!n || !ts.isConditionalExpression(n)) return n;
        const yes = active(n.condition);
        return yes == null ? null : choose(yes ? n.whenTrue : n.whenFalse);
      }
      // Reconstruct only scalar literals, incoming prop paths and nullish
      // fallbacks. Never insert getText() output or re-run a project call.
      function seed(n) {
        n = choose(n);
        if (!n) return;
        if (str(n) !== null && /^[\w -]{0,64}$/.test(str(n))) return JSON.stringify(str(n));
        if (n.kind === K.TrueKeyword || n.kind === K.FalseKeyword) return n.kind === K.TrueKeyword ? "true" : "false";
        if (op(n) === K.QuestionQuestionToken) {
          const a = seed(n.left), b = seed(n.right);
          if (a && b) return a + " ?? " + b;
        }
        const path = member(n);
        if (path && roots.has(path.split(/[.\[]/)[0])) return path;
      }
      if (!rendered(button,render,active) ||
          collect(form,n => jsx(n) && n !== button && attr(n,"onClick") && id(attr(n,"onClick")) === callback).length) return;
      const terms = new Map();
      for (const field of collect(render,jsx)) {
        const t = tag(field);
        if (/^[a-z]/.test(t || "") && !["input","textarea","select"].includes(t) && !attr(field,"contentEditable")) continue;
        const shown = rendered(field,render,active);
        if (shown === false) continue;
        if (!shown || !visible(field) || !["input","textarea","select"].includes(t)
            || ts.findAncestor(field,n => tag(n) === "form") !== form
            || attr(field,"disabled") || attr(field,"readOnly") || attr(field,"multiple")) return;
        const type = str(attr(field,"type"));
        if (attr(field,"type") && !["text","checkbox","email","url","search","tel"].includes(type)) return;
        const prop = type === "checkbox" ? "checked" : "value";
        const value = attr(field,prop), change = attr(field,"onChange");
        if (!id(value) || !change || !ts.isArrowFunction(change) || !id(one(change.parameters)?.name)) return;
        const st = state(value,0,child), set = bare(change.body);
        if (!st || !ts.isCallExpression(set) || decl(set.expression) !== st.setter || set.arguments.length !== 1) return;
        let val = choose(set.arguments[0]);
        if (val && ts.isAsExpression(val)) val = val.expression;
        const event = id(change.parameters[0].name);
        if (![event+".target."+prop,event+".currentTarget."+prop].includes(member(val))) return;
        const initial = seed(st.seed);
        if (!initial) return;
        terms.set(id(value),id(value) + " !== " + (initial.includes(" ?? ") ? "(" + initial + ")" : initial));
      }
      if (terms.size && terms.size <= 12) return {index,component,opener,action,line,callback,
        guard:mode + " === " + JSON.stringify(key),dirty:[...terms.values()].join(" || ")};
    }

    const rows = [];
    for (const site of collect(sf,n => tag(n) === "button" || ts.isCallExpression(n)
        && n.arguments.some(a => str(a) && wish.includes(str(a))))) {
      let button = site, text, handler;
      if (ts.isCallExpression(site)) {
        const d = decl(site.expression);
        const fn = d && ts.isVariableDeclaration(d) ? d.initializer : d;
        if (!fn || !ts.isFunctionLike(fn) || !fn.body || fn.parameters.some(p => !id(p.name) || p.dotDotDotToken)
            || ts.isBlock(fn.body) && fn.body.statements.length !== 1) continue;
        button = bare(ts.isBlock(fn.body) ? one(fn.body.statements.filter(ts.isReturnStatement))?.expression : fn.body);
        if (!button || tag(button) !== "button") continue;
        const arg = n => typeof n !== "string" && id(n) && site.arguments[fn.parameters.indexOf(decl(n))];
        text = str(arg(label(button)));
        handler = arg(attr(button,"onClick"));
      } else {
        text = caption(label(button));
        handler = attr(button,"onClick");
      }
      if (!text || !wish.includes(text)) continue;
      counts.set(text, (counts.get(text) || 0) + 1);
      if (!visible(button)
          || attr(button,"type") && str(attr(button,"type")) !== "button"
          || [K.JsxAttribute,K.TrueKeyword].includes(attr(button,"disabled")?.kind)
          || attr(button,"aria-disabled")) continue;
      const call = unaryCall(handler);
      const row = call && trace(call,text,site);
      if (row) rows.push(row);
    }
    return rows;
  }

  const matches = [];
  for (const [index,[ext,source]] of units.entries()) {
    const unit = inspect(ext,source);
    if (unit.errors.length) return [];
    matches.push(...inspectUnit(unit,index));
  }
  return matches.length === 1 && counts.get(matches[0].opener) === 1 ? matches : [];
};
