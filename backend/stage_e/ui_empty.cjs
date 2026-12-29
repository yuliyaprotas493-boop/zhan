"use strict";

// Prove a gap between two views of the same list. Operate on the supplied
// trees only. In particular no callbacks, prop expressions or imports run.
module.exports = function empty(ts, units) {
  if (units.some(u=>u.errors.length || u.sf.parseDiagnostics.length || /\r(?!\n)|[\u2028\u2029]/.test(u.sf.text))) return [];
  const files = new Map(units.map(u=>[u.sf,u])), K = ts.SyntaxKind;
  const one = xs => xs?.length===1 ? xs[0] : undefined;
  const id = n => n && ts.isIdentifier(n) && /^[$A-Za-z_][$\w]*$/.test(n.text) && n.getText()===n.text ? n.text : "";
  const str = n => n && ts.isStringLiteral(n) ? n.text : "";
  const member = n => n && ts.isPropertyAccessExpression(n) && !n.questionDotToken && id(n.name);
  const call = n => n && ts.isCallExpression(n) && !n.questionDotToken;
  const bin = (n,op) => n && ts.isBinaryExpression(n) && n.operatorToken.kind===op;
  const eq = n => bin(n,K.EqualsEqualsEqualsToken);
  const nil = n => n?.kind===K.NullKeyword;
  const tag = n => n && ts.isJsxElement(n) && id(n.openingElement.tagName);
  const children = n => n.children.filter(c=>!ts.isJsxText(c) || c.text.trim());
  function bare(n) {
    while (n && ts.isParenthesizedExpression(n)) n = n.expression;
    return n;
  }
  function find(n, check) {
    const rows = [];
    function visit(x) {
      if (check(x)) rows.push(x);
      ts.forEachChild(x,visit);
    }
    if (n) visit(n);
    return rows;
  }
  function attr(n,k) {
    const v = one((n.openingElement || n).attributes.properties.filter(a=>a.name?.getText()===k))?.initializer;
    return v && ts.isJsxExpression(v) ? bare(v.expression) : v;
  }
  function safe(n, keys=[]) {
    const attrs = n.openingElement.attributes.properties;
    const names = attrs.map(a=>a.name?.getText());
    if (names.length!==new Set(names).size || names.some(k=>k!=="className" && !keys.includes(k))) return false;
    if (names.includes("aria-hidden")) {
      const h = attr(n,"aria-hidden");
      if (!bin(h,K.BarBarToken) || !member(h.left) || id(h.right)!=="undefined" || decl(h.right)) return false;
    }
    const cls = str(attr(n,"className"));
    return !names.includes("className") || /^[\w -]{1,100}$/.test(cls) && !/\b(hidden|invisible|sr-only|opacity-0|d-none)\b/i.test(cls);
  }
  function decl(n) {
    if (!id(n)) return;
    const {checker} = files.get(n.getSourceFile());
    return one(checker.resolveName(id(n),n,ts.SymbolFlags.Value | ts.SymbolFlags.Alias,false)?.declarations);
  }
  const local = d => d && ts.isVariableDeclaration(d) && (d.parent.flags & ts.NodeFlags.Const) && d.initializer;
  const spec = d => d && ts.isImportSpecifier(d) && !ts.isTypeOnlyImportDeclaration(d) && str(d.parent.parent.parent.moduleSpecifier);
  function definition(n) {
    const d = decl(n), path = spec(d);
    if (!path) return d;
    const links = files.get(n.getSourceFile()).links;
    const sf = links && Object.hasOwn(links,path) && units[links[path]]?.sf;
    if (!sf) return;
    const name = id(d.propertyName || d.name);
    return one(sf.statements.filter(s=>s.modifiers?.some(m=>m.kind===K.ExportKeyword))
      .flatMap(s=>ts.isVariableStatement(s) ? [...s.declarationList.declarations] : [s]).filter(s=>name && id(s.name)===name));
  }
  function result(fn) {
    const last = fn?.body?.statements?.at(-1);
    if (!last || !ts.isReturnStatement(last) || !ts.isFunctionDeclaration(fn) || fn.asteriskToken ||
        fn.modifiers?.some(m=>m.kind===K.AsyncKeyword)) return;
    if (find(fn.body,n=>ts.isReturnStatement(n) && n!==last && ts.findAncestor(n,ts.isFunctionLike)===fn).length) return;
    return bare(last.expression);
  }
  function parameter(fn,key) {
    const obj = one(fn?.parameters)?.name;
    if (!obj || !ts.isObjectBindingPattern(obj)) return;
    const p = one(obj.elements.filter(e=>id(e.propertyName || e.name)===key));
    if (id(p?.name) && !p.initializer && !p.dotDotDotToken) return p;
  }
  const field = (n,binding) => member(n) && decl(n.expression)===binding && member(n);
  const match = (test,p,k) => eq(test) && field(test.left,p)===k && str(test.right);
  const sites = units.flatMap(u=>find(u.sf,n=>ts.isJsxSelfClosingElement(n) || ts.isJsxOpeningElement(n)));

  // Follow a single JSX producer through an optional plain-object spread.
  // Match state/dispatch by tuple position, never by a setter's spelling.
  function escapes(fn,bindings) {
    return find(fn.body,n=>{
      if (!id(n) || !bindings.some(b=>id(b.name)===id(n) && n!==b.name && decl(n)===b)) return false;
      const ref = n.parent;
      if (ts.isQualifiedName(ref) || ts.isJsxAttribute(ref) || ts.isJsxExpression(ref) && ts.isJsxAttribute(ref.parent) || ts.isSpreadAssignment(ref)) return false;
      if (!member(ref)) return true;
      return ts.isAssignmentExpression(ref.parent) && ref.parent.left===ref || ts.isDeleteExpression(ref.parent);
    }).length;
  }
  function source(fn,p,view,list,missing,target) {
    const site = one(sites.filter(n=>definition(n.tagName)===fn));
    if (!site || site.attributes.properties.some(ts.isJsxSpreadAttribute)) return;
    const arg = decl(attr(site,id(p.propertyName || p.name)));
    const parent = ts.findAncestor(site,ts.isFunctionLike);
    const host = result(parent);
    if (!local(arg) || !host || site.parent!==host || arg.parent.parent.parent!==parent.body) return;
    if (!ts.isJsxFragment(host) && (!["div","section","main"].includes(tag(host)) ||
        !safe(host,host.openingElement.attributes.properties.map(a=>a.name?.getText()).filter(k=>k?.startsWith("data-"))))) return;
    let origin = arg;
    const extra = new Set();
    if (ts.isObjectLiteralExpression(arg.initializer)) {
      const [spread,...rest] = arg.initializer.properties;
      if (!spread || !ts.isSpreadAssignment(spread) || rest.some(r=>!ts.isShorthandPropertyAssignment(r))) return;
      rest.forEach(r=>extra.add(id(r.name)));
      origin = decl(spread.expression);
    }
    const init = local(origin);
    if (!call(init) || origin.parent.parent.parent!==parent.body || escapes(fn,[p]) || escapes(parent,[origin,arg])) return;
    const hook = definition(init.expression), out = result(hook);
    if (!out || !/^use[A-Z]/.test(id(hook.name)) || !ts.isObjectLiteralExpression(out) ||
        out.properties.some(r=>!id(r.name))) return;
    function slot(key) {
      const r = one(out.properties.filter(r=>id(r.name)===key));
      if (r && !extra.has(key) && (ts.isShorthandPropertyAssignment(r) || ts.isPropertyAssignment(r))) return decl(r.initializer || r.name);
    }
    function state(key,setter) {
      const read = slot(key), pair = read?.parent, action = pair?.parent.initializer;
      if (!pair || !ts.isArrayBindingPattern(pair) || pair.elements[0]!==read || !local(pair.parent) ||
          pair.parent.parent.parent.parent!==hook.body || !call(action) || action.arguments.length!==1 ||
          pair.elements.some(e=>!ts.isBindingElement(e) || e.initializer || e.dotDotDotToken) ||
          setter && (!pair.elements[1] || pair.elements[1]!==slot(setter))) return;
      const imp = decl(action.expression);
      if (spec(imp)==="react" && id(imp.propertyName || imp.name)==="useState") return action.arguments[0];
    }
    const data = state(list);
    if (!data || !ts.isArrayLiteralExpression(data) && !member(data)) return;

    // A sibling using the same prop must actually render the titles.
    const titles = [];
    for (const sibling of site.parent.children || []) {
      if (!ts.isJsxSelfClosingElement(sibling) || sibling===site || sibling.attributes.properties.some(ts.isJsxSpreadAttribute)) continue;
      const input = one(sibling.attributes.properties.filter(a=>decl(attr(sibling,id(a.name)))===arg));
      const header = definition(sibling.tagName), b = input && parameter(header,id(input.name));
      if (!b) continue;
      for (const heading of find(result(header),n=>/^h[1-6]$/.test(tag(n)) && safe(n))) {
        const child = one(children(heading));
        let title = child && ts.isJsxExpression(child) && bare(child.expression);
        if (title && ts.isConditionalExpression(title)) {
          let alt = local(decl(title.condition)) || title.condition;
          while (bin(alt,K.AmpersandAmpersandToken)) alt = alt.left;
          const key = match(bare(alt),b,view);
          if (!key || key===missing || key===target) return;
          title = bare(title.whenFalse);
        }
        if (!title || !ts.isElementAccessExpression(title) || field(title.argumentExpression,b)!==view) continue;
        for (let el=heading.parent; el && el!==header; el=el.parent) {
          if (ts.isReturnStatement(el)) break;
          if (!ts.isJsxFragment(el) && !ts.isParenthesizedExpression(el) &&
              (!["header","div","section"].includes(tag(el)) || !safe(el,["aria-hidden"]))) return;
        }
        const table = local(definition(title.expression));
        if (!table || !ts.isObjectLiteralExpression(table)) return;
        const entries = table.properties.map(r=>[id(r.name)||str(r.name),str(r.initializer)]);
        const names = new Map(entries);
        if (entries.some(([k,v])=>!/^[$a-zA-Z_][$\w-]{0,63}$/.test(k) || !/^[\p{L}\p{N} -]{1,32}$/u.test(v)) ||
            names.size!==entries.length || new Set(names.values()).size!==names.size) return;
        titles.push(names);
      }
    }
    const names = one(titles);
    if (names) return {names,state};
  }

  function propose(fn,branches,shared) {
    const [a,b] = [bare(shared.test.left),bare(shared.test.right)];
    if (!eq(a) || !member(a.left)) return;
    const p = decl(a.left.expression), view = member(a.left), panel = shared.body;
    if (!p || !ts.isBindingElement(p) || parameter(fn,id(p.propertyName || p.name))!==p ||
        !["div","section"].includes(tag(panel)) || !safe(panel)) return;
    const keys = [a,b,...branches.filter(row=>row!==shared).map(row=>row.test)].map(e=>match(e,p,view));
    if (keys.some(k=>!k) || new Set(keys).size!==keys.length) return;

    // No other rendering path can contribute a message to this panel.
    const [prior,items,...tail] = children(panel);
    if (!items || tail.length || !ts.isJsxExpression(prior) || !ts.isJsxExpression(items)) return;
    const map = items.expression, guard = bare(prior.expression);
    if (!call(map) || member(map.expression)!=="map" || !bin(guard,K.AmpersandAmpersandToken)) return;
    const list = field(map.expression.expression,p), row = one(map.arguments);
    if (!list || list===view || !row || !ts.isArrowFunction(row) || !id(row.parameters[0]?.name)) return;
    let first = guard.left;
    while (bin(first,K.AmpersandAmpersandToken)) first = first.left;
    const known = match(bare(first),p,view);
    if (!keys.slice(0,2).includes(known)) return;
    const missing = keys[known===keys[0] ? 1 : 0];
    const end = bare(guard.right), conditional = ts.isConditionalExpression(end);
    const test = bare(conditional ? end.condition : guard.left.right);
    const count = test && ts.isPrefixUnaryExpression(test) && test.operator===K.ExclamationToken ? test.operand :
      eq(test) && ts.isNumericLiteral(test.right) && test.right.text==="0" && test.left;
    const card = bare(conditional ? end.whenTrue : end);
    if (member(count)!=="length" || field(count.expression,p)!==list ||
        !["article","div","section"].includes(tag(card)) || !safe(card)) return;
    const button = one(find(card,n=>tag(n)==="button"));
    if (!button || button.parent!==card || !safe(button,["type","onClick"]) || str(attr(button,"type"))!=="button") return;
    const caption = one(children(button)), action = attr(button,"onClick");
    if (!caption || !ts.isJsxText(caption) || !action || !ts.isArrowFunction(action) || action.parameters.length || action.modifiers) return;
    const clicks = ts.isBlock(action.body) ? action.body.statements.map(s=>ts.isExpressionStatement(s) && s.expression) : [action.body];
    if (![1,2].includes(clicks.length) || clicks.some(c=>!call(c) || !field(c.expression,p) || c.arguments.length!==1)) return;
    const [go,reset] = clicks, target = str(go.arguments[0]);
    const destination = branches.find(row=>match(row.test,p,view)===target)?.body;
    if (!target || !destination || (!tag(destination) && !ts.isJsxFragment(destination))) return;
    const model = source(fn,p,view,list,missing,target);
    if (!model || !model.state(view,member(go.expression)) || keys.some(k=>!model.names.has(k))) return;
    const label = model.names.get(missing), context = model.names.get(target), text = caption.text.trim();
    if (!text.endsWith(context) || !/^[\p{L}\p{N} -]{1,48}$/u.test(text)) return;
    // A second call may only clear a local selection compared to this row's
    // own JSX key. No arbitrary setter (including one called with null).
    if (reset) {
      const selected = one(find(row,n=>eq(n) && field(n.left,p) && field(n.right,row.parameters[0]) &&
        nil(model.state(member(n.left),member(reset.expression)))));
      const item = ts.isBlock(row.body) ? row.body.statements.at(-1) : row.body;
      const rendered = item && ts.isReturnStatement(item) ? bare(item.expression) : bare(item);
      if (!nil(reset.arguments[0]) || !selected || !tag(rendered) || [list,view].includes(member(selected.left)) ||
          field(attr(rendered,"key"),row.parameters[0])!==member(selected.right)) return;
    }

    // Keep the map in the same child slot and leave its entire body intact.
    const sf = fn.getSourceFile(), start = items.getStart(), old = sf.text.slice(start,row.body.getStart());
    if (sf.text.indexOf(old)!==start || sf.text.lastIndexOf(old)!==start || old.length>512) return;
    const line = sf.getLineAndCharacterOfPosition(start).line, indent = sf.text.slice(sf.getLineStarts()[line],start).match(/^[ \t]*/)[0];
    const cls = el => attr(el,"className") ? ' className="'+str(attr(el,"className"))+'"' : "";
    const name = id(p.name), dispatch = clicks.map(c=>name+"."+member(c.expression)+"("+JSON.stringify(str(c.arguments[0])||null)+");").join(" ");
    const next = [
      '{'+name+'.'+view+' === '+JSON.stringify(missing)+' && '+name+'.'+list+'.length === 0 ? (',
      '  <div style={{ display: "grid", placeItems: "center", minHeight: "56dvh", textAlign: "center" }}>',
      '    <'+tag(card)+cls(card)+'>',
      '      <strong>这里暂时没有内容</strong>',
      '      <button type="button"'+cls(button)+' onClick={() => { '+dispatch+' }}>'+text+'</button>',
      '    </'+tag(card)+'>',
      '  </div>',
      ') : '+old.slice(1),
    ].join((sf.text.includes("\r\n") ? "\r\n" : "\n")+indent);
    if (next.length>3000) return;
    return {index:units.indexOf(files.get(sf)),kind:"emptyNav",component:id(fn.name),first:line+1,label,context,edits:[{old,new:next}]};
  }

  const proposals = [];
  for (const {sf} of units) for (const fn of sf.statements) {
    if (!ts.isFunctionDeclaration(fn) || !/^[A-Z]/.test(id(fn.name))) continue;
    const root = result(fn);
    if (!["main","div","section"].includes(tag(root)) || !safe(root,["ref","aria-hidden"])) continue;
    const branches = children(root).map(c=>{
      const e = ts.isJsxExpression(c) && bare(c.expression);
      if (e && ts.isConditionalExpression(e) && nil(e.whenFalse)) return {test:bare(e.condition),body:bare(e.whenTrue)};
      if (bin(e,K.AmpersandAmpersandToken)) return {test:bare(e.left),body:bare(e.right)};
    });
    if (branches.some(b=>!b)) continue;
    const shared = one(branches.filter(b=>bin(b.test,K.BarBarToken)));
    const row = shared && propose(fn,branches,shared);
    if (row) proposals.push(row);
  }
  return proposals.length===1 ? proposals : [];
};
