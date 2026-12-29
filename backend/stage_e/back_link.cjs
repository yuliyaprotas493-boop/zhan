"use strict";

// Reuse an existing double-click exit in a labelled region. No new navigation,
// data transfer, rendering of the user's text, or evaluation of source files.
module.exports = function backLink(ts, inspect, units) {
  const K = ts.SyntaxKind, result = [];
  const id = n => n && ts.isIdentifier(n) ? n.text : "";
  const tag = el => id(el.openingElement?.tagName ?? el.tagName);
  const ref = n => {
    if (n && ts.isPropertyAccessExpression(n) && !n.questionDotToken) {
      const p = ref(n.expression);
      return p && p + "." + id(n.name);
    }
    return id(n);
  };
  const prop = (el,key) => {
    const attrs = (el.openingElement??el).attributes.properties;
    const row = attrs.find(p => id(p.name) === key);
    return row && (row.initializer && ts.isJsxExpression(row.initializer)
                   ? row.initializer.expression : row.initializer ?? row);
  };
  const visible = el => {
    const a = (el.openingElement??el).attributes.properties;
    const keys = a.map(p => id(p.name));
    return !keys.includes("") && keys.length === new Set(keys).size &&
      !["hidden", "disabled", "inert", "aria-hidden", "dangerouslySetInnerHTML"].some(key=>keys.includes(key))
      && !/\b(hidden|invisible)\b/.test(prop(el,"className")?.text??"");
  };
  const up = (n, match) => {
    for (let p=n.parent; p; p=p.parent) if (match(p)) return p;
  };
  function transition(region) {
    let outer = region;
    while (ts.isParenthesizedExpression(outer.parent)) outer = outer.parent;
    const p = outer.parent;
    const test = (ts.isConditionalExpression(p) && p.whenTrue===outer && p.whenFalse.kind===K.NullKeyword
        ? p.condition : ts.isBinaryExpression(p) && p.operatorToken.kind===K.AmpersandAmpersandToken &&
            p.right===outer ? p.left : null);
    if (!test || !ts.isBinaryExpression(test) || test.operatorToken.kind!==K.EqualsEqualsEqualsToken ||
        !ts.isStringLiteral(test.right) || !ref(test.left)) return;
    return {name:ref(test.left), open:test.right.text};
  }
  function canClose(declaration, state) {
    const fn = declaration?.initializer;
    if (!fn || !ts.isArrowFunction(fn) || !ts.isBlock(fn.body) || fn.modifiers?.length ||
        fn.parameters.length || !ts.isVariableDeclarationList(declaration.parent) ||
        !(declaration.parent.flags & ts.NodeFlags.Const)) return false;
    const steps = fn.body.statements;
    if (steps.length<1 || steps.length>2) return false;
    const keys = state.name.split("."), name=keys.pop();
    const root = keys.length ? keys.join(".")+"." : "";
    const assign = root+"set"+name[0].toUpperCase()+name.slice(1);
    for (let i=0; i<steps.length; ++i) {
      const call = steps[i].expression;
      if (!ts.isExpressionStatement(steps[i]) || !call || !ts.isCallExpression(call) ||
          call.questionDotToken || call.arguments.length !== 1) return false;
      const arg = call.arguments[0], method=ref(call.expression);
      if (!i) {
        if (method!==assign || !ts.isStringLiteral(arg) || arg.text===state.open) return false;
      } else {
        const path = ref(arg);
        if (!path.startsWith(root) || !/^(?:return|previous|origin|back)/i.test(path.slice(root.length))) return false;
        const k = path.split(".").pop();
        if (method !== root+"set"+k[0].toUpperCase()+k.slice(1) || method===assign) return false;
      }
    }
    return true;
  }
  for (const [index, [ext, text]] of units.entries()) {
    const {sf, checker, errors} = inspect(ext,text);
    if (errors.length) return [];
    const line = n => sf.getLineAndCharacterOfPosition(n.getStart(sf)).line + 1;
    function visit(region) {
      if (ts.isJsxElement(region) && ["section","aside","article","div","main"].includes(tag(region))) {
        const title = prop(region, "aria-label"), state = transition(region);
        if (title && ts.isStringLiteral(title) && title.text.trim() && visible(region) && state)
          collect(region,title.text,state);
      }
      ts.forEachChild(region,visit);
    }
    function collect(region, label, state) {
      const owner = up(region, n=>ts.isFunctionLike(n));
      if (!owner || !ts.isFunctionDeclaration(owner) || !id(owner.name)) return;
      const buttons=[], exits=[], slots=[], active=[];
      let uncertain=false;
      function observe(n) {
        if (ts.isJsxElement(n) || ts.isJsxSelfClosingElement(n)) {
          if (!visible(n)) return;
          const click=prop(n,"onClick"), dbl=prop(n,"onDoubleClick");
          if (click) buttons.push(click);
          if (dbl) exits.push(dbl);
          if (tag(n)==="textarea" && ts.isJsxElement(n.parent) && tag(n.parent)==="div" &&
              n.parent.children.some(c=>ts.isJsxElement(c)&&tag(c)==="button")) {
            for (let p=n.parent;p && p!==region;p=p.parent) {
              if (!ts.isJsxElement(p) || !/^[a-z]/.test(tag(p)) || !visible(p) ||
                  prop(p,"onClick") || prop(p,"onDoubleClick")) uncertain=true;
            }
            slots.push(n);
          }
          if (prop(n,"onTouchEnd")) active.push(prop(n,"onTouchEnd"));
        }
        ts.forEachChild(n,observe);
      }
      observe(region);
      if (uncertain || slots.length!==1 || exits.length!==1 || !id(exits[0])) return;
      const target = checker.getSymbolAtLocation(exits[0]);
      const decl = target?.valueDeclaration;
      if (!decl || !ts.isVariableDeclaration(decl) || up(decl,n=>ts.isFunctionLike(n))!==owner ||
          !canClose(decl,state)) return;
      const uses = n => !!n && (id(n)===id(exits[0]) && checker.getSymbolAtLocation(n)===target
                                   || ts.forEachChild(n,uses));
      if (buttons.some(uses) || !active.some(uses)) return;
      // Only insert beside a direct, unconditional control in this same scope.
      const slot = slots[0];
      if (up(slot,n=>ts.isFunctionLike(n))!==owner ||
          checker.resolveName(id(exits[0]),slot,ts.SymbolFlags.Value,false)!==target) return;
      result.push({index, label, component:id(owner.name), handler:id(exits[0]), first:line(region),
                   line:line(slot), declaration:line(decl), trigger:line(exits[0])});
    }
    visit(sf);
    if (result.length>30) return [];
  }
  return result;
};
