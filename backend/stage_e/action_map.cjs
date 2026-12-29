"use strict";

// Extract only syntax and declaration facts. No file system or module loader.
module.exports = function actions(ts, inspect, units) {
  const K = ts.SyntaxKind;
  const id = n => n && ts.isIdentifier(n) ? n.text : "";
  const bare = n => n && ts.isParenthesizedExpression(n) ? bare(n.expression) : n;
  function ref(n) {
    if (n && ts.isPropertyAccessExpression(n)) {
      const root = ref(n.expression);
      return root && root + "." + id(n.name);
    }
    return id(n);
  }
  const str = n => n && ts.isStringLiteralLike(n) ? n.text : "";
  const value = n => n?.kind === K.TrueKeyword ? true : n?.kind === K.FalseKeyword ? false : str(n) || null;
  const attrVal = a => a && ts.isJsxExpression(a.initializer || a) ? bare(a.initializer.expression) : a?.initializer;
  const jsx = n => ts.isJsxElement(n) || ts.isJsxSelfClosingElement(n) || ts.isJsxFragment(n);
  const head = n => ts.isJsxElement(n) ? n.openingElement : n;
  const attr = (n, name) => head(n).attributes.properties.find(a => id(a.name) === name);
  const hidden = n => {
    const a = attr(n, "hidden"), b = attr(n, "aria-hidden");
    return a && value(attrVal(a)) !== false || b && [true,"true"].includes(value(attrVal(b)));
  };
  const method = n => ts.isCallExpression(n) && ref(n.expression).split(".").pop();
  const func = n => n && (ts.isFunctionDeclaration(n) || ts.isArrowFunction(n) || ts.isFunctionExpression(n));
  const callback = n => n && method(n) === "useCallback" ? n.arguments[0] : n;
  function walk(n, visit) {
    if (visit(n) !== false) ts.forEachChild(n, child => walk(child, visit));
  }

  function collect([ext, text]) {
    const {sf, checker, errors} = inspect(ext, text);
    const imports = [], owners = [];
    if (errors.length) return { imports, owners, invalid:true };
    const line = pos => sf.getLineAndCharacterOfPosition(pos).line + 1;
    const start = n => line(n.getStart(sf)), end = n => line(n.end);
    const span = (n, cap=24) => ({ first:start(n), last:Math.min(start(n)+cap-1,end(n)) });
    function definition(n) {
      const d = checker.getSymbolAtLocation(n)?.valueDeclaration;
      if (d && ts.isFunctionDeclaration(d)) return d;
      if (d && ts.isVariableDeclaration(d) && d.parent.flags & ts.NodeFlags.Const)
        return callback(d.initializer);
    }
    function caption(n) {
      if (ts.isJsxText(n)) return n.text;
      if (ts.isJsxExpression(n)) return n.expression ? caption(n.expression) : "";
      if (ts.isJsxElement(n) && !hidden(n)) return n.children.map(caption).join("");
      return str(n) || (id(n) && str(definition(n)));
    }
    function calls(n) {
      if (!n) return [];
      if (ref(n)) return [[ref(n),null]];
      const result = [];
      walk(n, x => {
        if (x !== n && func(x)) return false;
        if (ts.isCallExpression(x) && ref(x.expression) && result.length < 12)
          result.push([ref(x.expression),value(x.arguments[0])]);
      });
      return result;
    }
    function owner(name, fn, statement) {
      if (!name || !func(fn) || !fn.body) return;
      const has = k => statement.modifiers?.some(m => m.kind === k);
      const c = { name, exported:!!has(K.ExportKeyword), default:!!has(K.DefaultKeyword),
        props:[], returns:[], actions:[], bindings:[], keys:[], regions:[], states:[], links:[], handlers:[] };
      owners.push(c);
      const p = fn.parameters[0]?.name;
      if (p && ts.isObjectBindingPattern(p)) {
        for (const x of p.elements) if (!x.dotDotDotToken)
          c.props.push([id(x.propertyName || x.name),id(x.name)]);
      } else if (id(p)) c.props.push(["",id(p)]);
      function outputs(x) {
        x = bare(x);
        if (x && ts.isObjectLiteralExpression(x)) for (const prop of x.properties) {
          const from = ref(prop.initializer || prop.name);
          if (from && id(prop.name)) c.returns.push([id(prop.name),from]);
        }
      }
      function declare(d) {
        const x = bare(d.initializer), local = id(d.name);
        if (!x) return;
        const handler = callback(x);
        if (local && func(handler))
          c.handlers.push({...span(d),local,calls:calls(handler)});
        if (method(x) === "useState" && ts.isArrayBindingPattern(d.name)) {
          const [v,set] = d.name.elements;
          if (id(v?.name) && id(set?.name)) c.states.push({...span(d),state:id(v.name),setter:id(set.name)});
        } else if (method(x) && id(x.expression)) {
          if (local) c.links.push({...span(d),local,hook:id(x.expression)});
          if (ts.isObjectBindingPattern(d.name)) for (const b of d.name.elements)
            c.links.push({...span(d),local:id(b.name),hook:id(x.expression),slot:id(b.propertyName || b.name)});
        } else if (local && ts.isObjectLiteralExpression(x)) {
          const spreads = x.properties.filter(ts.isSpreadAssignment);
          if (spreads.length === 1 && ref(spreads[0].expression))
            c.links.push({...span(d),local,target:ref(spreads[0].expression)});
          // Explicit properties shadow a spread even for unresolved values.
          for (const b of x.properties) if (id(b.name))
            c.links.push({...span(d),local:local+"."+id(b.name),target:ref(b.initializer || b.name)});
        } else if (local && ref(x)) c.links.push({...span(d),local,target:ref(x)});
        else if (ts.isObjectBindingPattern(d.name) && ref(x)) {
          for (const b of d.name.elements) if (!b.dotDotDotToken && id(b.name))
            c.links.push({...span(d),local:id(b.name),target:ref(x)+"."+id(b.propertyName || b.name)});
        }
      }
      if (ts.isBlock(fn.body)) {
        for (const s of fn.body.statements) {
          if (ts.isReturnStatement(s)) outputs(s.expression);
          if (ts.isFunctionDeclaration(s) && id(s.name))
            c.handlers.push({...span(s),local:id(s.name),calls:calls(s)});
          if (ts.isVariableStatement(s) && s.declarationList.flags & ts.NodeFlags.Const)
            for (const d of s.declarationList.declarations) declare(d);
        }
      } else outputs(fn.body);

      function keyboard(event, arg, registration) {
        if (!arg) return;
        const handler = id(arg) ? definition(arg) : arg;
        const found = new Set();
        if (func(handler)) walk(handler, n => {
          if (ts.isBinaryExpression(n) && [K.EqualsEqualsEqualsToken, K.ExclamationEqualsEqualsToken,
              K.EqualsEqualsToken, K.ExclamationEqualsToken].includes(n.operatorToken.kind)
              && /\.(key|code)$/.test(ref(n.left)) && str(n.right))
            found.add(str(n.right));
          if (ts.isSwitchStatement(n) && /\.(key|code)$/.test(ref(n.expression)))
            for (const branch of n.caseBlock.clauses) if (str(branch.expression)) found.add(str(branch.expression));
        });
        let range = func(handler) ? handler : registration;
        for (let n = registration; n && n !== fn; n = n.parent) {
          if (method(n) === "useEffect" && start(n) <= start(range) && end(n) >= end(range)
              && end(n)-start(n) < 30) range = n;
        }
        c.keys.push({...span(range,30),event,keys:[...found].slice(0,6),calls:calls(handler || arg)});
      }
      function region(condition, body) {
        condition = bare(condition);
        if (!jsx(bare(body))) return;
        if (ts.isBinaryExpression(condition) && condition.operatorToken.kind === K.AmpersandAmpersandToken) {
          region(condition.left,body);
          region(condition.right,body);
          return;
        }
        let state = ref(condition), when = true;
        if (ts.isPrefixUnaryExpression(condition) && condition.operator === K.ExclamationToken) {
          state = ref(condition.operand); when = false;
        } else if (ts.isBinaryExpression(condition) && condition.operatorToken.kind === K.EqualsEqualsEqualsToken) {
          state = ref(condition.left); when = value(condition.right);
        }
        if (state && when !== null)
          c.regions.push({first:start(condition),last:Math.min(end(body),start(condition)+3),state,when});
      }
      walk(fn.body, n => {
        if (method(n) === "addEventListener" && /^key(down|up|press)$/i.test(str(n.arguments[0])))
          keyboard(str(n.arguments[0]),n.arguments[1],n);
        if (ts.isConditionalExpression(n)) region(n.condition,n.whenTrue);
        if (ts.isBinaryExpression(n) && n.operatorToken.kind === K.AmpersandAmpersandToken) region(n.left,n.right);
        if (!(ts.isJsxElement(n) || ts.isJsxSelfClosingElement(n))) return;
        if (hidden(n)) return false;
        const tag = id(head(n).tagName), attrs = head(n).attributes.properties;
        const get = k => attrVal(attr(n,k));
        const events = [];
        for (const a of attrs) {
          const event = id(a.name), x = attrVal(a);
          if (!event || !x) continue;
          if (/^onKey(Down|Up|Press)$/.test(event)) keyboard(event,x,a);
          if (/^on[A-Z]/.test(event)) events.push([event,calls(x)]);
          if (/^[A-Z]/.test(tag) && (ref(x) || func(x)))
            c.bindings.push({...span(a,6),child:tag,prop:event,target:ref(x),calls:func(x)?calls(x):[]});
        }
        if (!(["button","a"].includes(tag) || ["link","button"].includes(str(get("role")))
              || tag === "input" && ["submit","button"].includes(str(get("type"))))) return;
        const labels = [get("aria-label"),tag==="input"?get("value"):n]
          .filter(Boolean).map(x => caption(x).replace(/\s+/g," ").trim()).filter(x => x && x.length <= 120);
        if (labels.length) c.actions.push({...span(n,14),tag,labels:[...new Set(labels)],events});
      });
    }
    for (const s of sf.statements) {
      if (ts.isImportDeclaration(s) && s.importClause && !s.importClause.isTypeOnly) {
        const spec = str(s.moduleSpecifier), {name,namedBindings:b} = s.importClause;
        if (id(name)) imports.push([name.text,spec,"default"]);
        if (b && ts.isNamedImports(b)) for (const x of b.elements) if (!x.isTypeOnly)
          imports.push([id(x.name),spec,id(x.propertyName || x.name)]);
      }
      if (ts.isFunctionDeclaration(s)) owner(id(s.name),s,s);
      if (ts.isVariableStatement(s)) for (const d of s.declarationList.declarations)
        owner(id(d.name),d.initializer,s);
    }
    return {imports,owners};
  }
  return units.map(collect);
};
