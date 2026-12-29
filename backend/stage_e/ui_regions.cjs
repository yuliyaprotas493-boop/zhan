"use strict";

// Operate on a returned JSX subtree only. No project modules, user requests or
// handler bodies are executed. All new actions are local to a native element.
module.exports = function regions(ts, sf, checker, emit) {
  if (sf.parseDiagnostics.length || sf.bindDiagnostics?.length) return;
  const text = sf.text, K = ts.SyntaxKind, nl = text.includes("\r\n") ? "\r\n" : "\n";
  const id = n => n && ts.isIdentifier(n) ? n.text : "";
  const head = n => ts.isJsxElement(n) ? n.openingElement : n;
  const tag = n => id(head(n).tagName);
  const attrs = n => head(n).attributes.properties;
  const attr = (n,k) => attrs(n).find(a => id(a.name) === k);
  const start = n => n.getStart(sf);
  const symbol = n => id(n) && checker.getSymbolAtLocation(n);
  const global = (name,n) => !checker.resolveName(name,n,ts.SymbolFlags.Value | ts.SymbolFlags.Alias,false);
  function bare(x) {
    while (x && ts.isParenthesizedExpression(x)) x = x.expression;
    return x;
  }
  function value(n,k) {
    const x = attr(n,k)?.initializer;
    return x && ts.isJsxExpression(x) ? bare(x.expression) : x;
  }
  const literal = x => x && ts.isStringLiteralLike(x) ? x.text : "";
  const str = (n,k) => literal(value(n,k));
  function short(s) {
    s = s.replace(/\s+/gu," ").trim();
    return s.length <= 80 && !/[\p{C}\p{Zl}\p{Zp}]/u.test(s) ? s : "";
  }
  const context = labels => [...new Set(labels.filter(Boolean))].join(" · ").slice(0,160).replace(/[\uD800-\uDBFF]$/,"");
  function visible(n,allowHidden=false) {
    if (attr(n,"hidden")) {
      const hidden = value(n,"hidden");
      if (!allowHidden || !hidden || !(path(hidden) ||
          ts.isPrefixUnaryExpression(hidden) && hidden.operator===K.ExclamationToken && path(hidden.operand) ||
          ts.isCallExpression(hidden) && id(hidden.expression)==="Boolean" &&
            global("Boolean",hidden) && hidden.arguments.length===1 && path(hidden.arguments[0]))) return false;
    }
    if (attr(n,"className") && (!str(n,"className") || /\b(hidden|invisible|sr-only|opacity-0|d-none)\b/i.test(str(n,"className")))) return false;
    const style = value(n,"style");
    return !attr(n,"style") || style && ts.isObjectLiteralExpression(style) &&
      style.properties.every(p => ts.isPropertyAssignment(p) && id(p.name) && !/^(display|visibility|opacity|contentVisibility|pointerEvents)$/.test(id(p.name)));
  }
  function safe(n,allowHidden=false) {
    const keys = attrs(n).map(a => id(a.name));
    if (new Set(keys).size !== keys.length || keys.some(k => !k ||
      /^(?:on(?:Click|DoubleClick|Pointer|Mouse|Touch|Key|Focus|Blur|Select).*|contentEditable|inert|dangerouslySetInnerHTML|aria-hidden|aria-disabled|form|popover)$/i.test(k))) return false;
    return visible(n,allowHidden) && (!attr(n,"role") ||
      /^(region|group|article|main|navigation|search|form|dialog|complementary|status)$/.test(str(n,"role")));
  }
  function caption(x) {
    if (ts.isJsxText(x)) return x.text;
    if (ts.isJsxExpression(x)) return x.expression ? caption(x.expression) : "";
    if (ts.isTemplateExpression(x)) return [x.head.text,...x.templateSpans.map(s=>s.literal.text)].join(" ");
    return literal(x);
  }
  function title(n) {
    const parts = (n.children || []).map(caption);
    return short(str(n,"aria-label") || (parts.every(Boolean) ? parts.join("") : ""));
  }
  function constant(n) {
    for (let i=0; i<6 && id(n); i++) {
      const d = symbol(n)?.valueDeclaration;
      if (!d || !ts.isVariableDeclaration(d) || !(d.parent.flags & ts.NodeFlags.Const) || !d.initializer) break;
      n = bare(d.initializer);
    }
    return n;
  }
  const number = x => x && ts.isNumericLiteral(x) ? Number(x.text) : NaN;
  const path = x => !!symbol(x) || x && ts.isPropertyAccessExpression(x) && !x.questionDotToken && id(x.name) && path(x.expression);
  function same(a,b) {
    if (id(a)) return symbol(a) && symbol(a) === symbol(b);
    return ts.isPropertyAccessExpression(a) && ts.isPropertyAccessExpression(b) &&
      id(a.name) === id(b.name) && !a.questionDotToken && !b.questionDotToken && same(a.expression,b.expression);
  }
  function count(x,field) {
    x = constant(x);
    if (!ts.isPropertyAccessExpression(x) || id(x.name)!=="length" || x.questionDotToken) return false;
    const a = bare(x.expression);
    if (ts.isArrayLiteralExpression(a) && a.elements.length===1 && ts.isSpreadElement(a.elements[0]))
      return same(bare(a.elements[0].expression),field);
    return ts.isCallExpression(a) && a.arguments.length===1 && ts.isPropertyAccessExpression(a.expression) &&
      id(a.expression.expression)==="Array" && global("Array",a) && id(a.expression.name)==="from" &&
      same(bare(a.arguments[0]),field);
  }
  // Normalize a strict code-point overflow or its exact complement. Never
  // infer the limit from wording, UTF-16 .length or a different value.
  function overflow(x,field) {
    const c = constant(bare(x.condition));
    if (!ts.isBinaryExpression(c)) return;
    const op = c.operatorToken.kind;
    if (![K.GreaterThanToken,K.LessThanToken,K.GreaterThanEqualsToken,K.LessThanEqualsToken].includes(op)) return;
    let left = constant(bare(c.left)), right = constant(bare(c.right));
    if (op===K.LessThanToken || op===K.LessThanEqualsToken) [left,right] = [right,left];
    const strict = op===K.GreaterThanToken || op===K.LessThanToken;
    let [amount,limit] = strict ? [left,right] : [right,left];
    const minus = n => ts.isBinaryExpression(n) && n.operatorToken.kind===K.MinusToken;
    if (number(amount)===0 && minus(limit)) [amount,limit] = [bare(limit.right),bare(limit.left)];
    else if (minus(amount) && number(limit)===0) [amount,limit] = [bare(amount.left),bare(amount.right)];
    const max = number(constant(limit));
    if (Number.isSafeInteger(max) && max>=0 && count(amount,field))
      return {max,branch:strict ? x.whenTrue : x.whenFalse};
  }
  function offer(kind,component,n,label,labels,replacement) {
    const old = n.getText(sf);
    if (!label || !old || old.length>4096 || replacement.length>4096 ||
        text.indexOf(old)!==start(n) || text.lastIndexOf(old)!==start(n)) return;
    emit({kind,component,label,context:context(labels),first:sf.getLineAndCharacterOfPosition(start(n)).line+1,
      edits:[{old,new:replacement}]});
  }
  const indent = n => text.slice(text.lastIndexOf("\n",start(n)-1)+1,start(n)).match(/^[ \t]*/)[0];
  function prompt(component,out,control,labels) {
    const n = out.n, field = control.n, name = str(field,"id");
    const v = value(field,"value"), ctor = tag(field)==="input" ? "HTMLInputElement" : "HTMLTextAreaElement";
    const change = value(field,"onChange");
    if (!path(v) || !change || !(path(change) || ts.isArrowFunction(change) || ts.isFunctionExpression(change)) ||
        attr(field,"readOnly") || attr(field,"defaultValue") || attr(field,"onScroll") ||
        attr(field,"type") && !/^(text|search|tel|url)$/.test(str(field,"type")) ||
        !global(ctor,n) || attr(n,"role") || attr(n,"tabIndex") || attr(n,"aria-label")) return;
    let disabled = "";
    const busy = value(field,"disabled");
    if (attr(field,"disabled") && busy?.kind!==K.FalseKeyword) {
      const negated = busy && ts.isPrefixUnaryExpression(busy) && busy.operator===K.ExclamationToken;
      const flag = negated ? busy.operand : busy;
      if (!symbol(flag) || !/^[$A-Z_a-z][$\w]*$/.test(id(flag)) || flag.getText(sf)!==id(flag)) return;
      disabled = ' disabled={'+(negated ? "!" : "")+id(flag)+'}';
    }
    const parts = n.children.filter(c=>!ts.isJsxText(c) || c.text.trim());
    if (parts.length!==1) return;
    const x = ts.isJsxExpression(parts[0]) ? bare(parts[0].expression) : parts[0];
    if (!x) return;
    const conditional = ts.isConditionalExpression(x);
    const captions = (conditional ? [x.whenTrue,x.whenFalse] : [x]).map(t=>short(caption(bare(t))));
    if (captions.some(c=>!c)) return;
    const common = out.parents.findLast(p=>control.parents.includes(p));
    if (!common) return;
    const levels = out.parents.length - out.parents.indexOf(common) + 1;
    const parent = "event.currentTarget" + "?.parentElement".repeat(levels);
    const code = conditional && overflow(x,v);
    const line = nl + indent(n) + "  ";
    function wrap(kind,part,action) {
      const handler = [
        '  const matches = '+parent+'?.querySelectorAll(\'[id="'+name+'"]\');',
        '  if (matches?.length !== 1) return;',
        '  const field = matches[0];',
        '  if (!(field instanceof '+ctor+') || field.matches(":disabled") ||',
        '      field.closest(\'[hidden],[inert],[aria-hidden="true"],[aria-disabled="true"]\') ||',
        '      field.checkVisibility?.({checkOpacity:true, checkVisibilityCSS:true}) === false) return;',
        ...action,
      ].join(line);
      const body = part ? "{"+part.getText(sf)+"}" : text.slice(n.openingElement.end,n.closingElement.getStart(sf));
      const button = '<button type="button" aria-controls="'+name+'"'+disabled+
        ' style={{color:"inherit", font:"inherit", textDecoration:"underline", minHeight:32}} onClick={event => {'+
        line+handler+line+'}}>'+body+'</button>';
      const old = n.getText(sf), from = (part ? start(part) : n.openingElement.end) - start(n);
      const to = (part ? part.end : start(n.closingElement)) - start(n);
      const label = part ? short(caption(bare(part))) : short(captions.join(" / "));
      offer(kind,component,n,label,labels,old.slice(0,from)+button+old.slice(to));
    }
    wrap("focus",null,["  field.focus();"]);
    wrap("selectAll",null,["  field.focus();","  field.select();"]);
    if (code) wrap("selectExcess",code.branch,[
      '  const points = [...field.value];',
      '  if (points.length <= '+code.max+') return;',
      '  const offset = points.slice(0, '+code.max+').join("").length;',
      '  field.focus();',
      '  field.setSelectionRange(offset, field.value.length);',
      '  field.scrollTop = field.scrollHeight;',
    ]);
  }

  function walk(n,visit) {
    if (visit(n)!==false) ts.forEachChild(n,c=>walk(c,visit));
  }
  // Track scroll operations on the exact JSX ref, including existing actions
  // outside the region. A nested jump is evidence of scrolling, not an alias
  // for scrolling the enclosing region to either endpoint.
  function scroll(component,n,owner) {
    const label = short(str(n,"aria-label"));
    if (!label || !ts.isJsxElement(n) || attr(n,"data-scroll-edge")) return;
    const style = value(n,"style");
    const overflow = style?.properties?.find(p=>id(p.name)==="overflowY") ||
      style?.properties?.find(p=>id(p.name)==="overflow");
    let evidence = /^(auto|scroll)$/.test(literal(overflow?.initializer));
    if (overflow && !evidence) return;
    const ref = symbol(value(n,"ref"));
    const handler = value(n,"onScroll");
    const event = handler && ts.isArrowFunction(handler) && symbol(handler.parameters[0]?.name);
    if (!evidence && !ref && !event) return;
    const found = new Set(), labels = [];
    function bound(x) {
      return ref && ts.isPropertyAccessExpression(x) && id(x.name)==="current" && symbol(x.expression)===ref;
    }
    function edge(x) {
      if (number(x)===0) found.add("start");
      else if (x && ts.isPropertyAccessExpression(x) && id(x.name)==="scrollHeight") found.add("end");
      else { found.add("start"); found.add("end"); }
    }
    walk(owner.body,x=>{
      if (!ts.isPropertyAccessExpression(x)) return;
      const base = x.expression, method = id(x.name);
      if (method==="scrollTop" && (bound(base) || event && ts.isPropertyAccessExpression(base) &&
          id(base.name)==="currentTarget" && symbol(base.expression)===event)) {
        evidence = true;
        if (ts.isBinaryExpression(x.parent) && x.parent.operatorToken.kind===K.EqualsToken && x.parent.left===x)
          edge(x.parent.right);
      }
      if (!ts.isCallExpression(x.parent) || x.parent.expression!==x) return;
      if (method==="scrollIntoView" && ts.isCallExpression(base) && ts.isPropertyAccessExpression(base.expression) &&
          id(base.expression.name)==="querySelector" && bound(base.expression.expression) &&
          x.pos>=n.pos && x.end<=n.end) evidence = true;
      if ((method==="scrollTo" || method==="scroll") && bound(base)) {
        evidence = true;
        const [a,b] = x.parent.arguments;
        edge(a && ts.isObjectLiteralExpression(a) ? a.properties.find(p=>id(p.name)==="top")?.initializer : b);
      }
    });
    if (!evidence) return;
    // Only static captions from rendered children. Props and callback bodies
    // may hold unrelated content, even when they contain JSX.
    walk(n,x=>{
      if (ts.isJsxAttributes(x) || ts.isFunctionLike(x) || ts.isCallExpression(x)) return false;
      if (x===n || !ts.isJsxElement(x)) return;
      if (attr(x,"data-scroll-edge")) found.add(str(x,"data-scroll-edge"));
      if (!visible(x) || attr(x,"aria-hidden") || attr(x,"inert") || !/^[a-z]/.test(tag(x))) return false;
      if (/^(button|h[1-6]|section|summary)$/.test(tag(x))) labels.push(title(x));
    });
    const open = head(n), line = nl+indent(n)+"  ";
    for (const end of [false,true]) {
      const dir = end ? "end" : "start";
      if (found.has(dir)) continue;
      const button = [
        '<button type="button" data-scroll-edge="'+dir+'"',
        '  style={{position:"sticky", top:0, zIndex:1, display:"block", marginInlineStart:"auto",',
        '    minHeight:44, padding:"6px 12px", borderRadius:12, background:"Canvas", color:"CanvasText"}}',
        '  onClick={event => {',
        '    const region = event.currentTarget.parentElement;',
        '    if (region) region.scrollTop = '+(end ? "region.scrollHeight" : "0")+';',
        '  }}>'+(end ? "前往末尾 ↓" : "回到开头 ↑")+'</button>',
      ].join(line);
      offer(end?"scrollEnd":"scrollStart",component,open,label,labels,open.getText(sf)+line+button);
    }
  }
  function inspect(owner,component) {
    if (!owner.body || !/^[A-Z][\w$]*$/.test(component)) return;
    let root = owner.body;
    if (ts.isBlock(root)) {
      const last = root.statements.at(-1);
      if (!last || !ts.isReturnStatement(last)) return;
      root = last.expression;
    }
    const ids = new Map(), outputs = new Map(), refs = new Map();
    function record(map,key) { if (key) map.set(key,(map.get(key)||0)+1); }
    walk(owner.body,n=>{
      if (ts.isJsxOpeningElement(n) || ts.isJsxSelfClosingElement(n)) {
        record(ids,str(n,"id"));
        if (tag(n)==="output") record(outputs,str(n,"htmlFor"));
        record(refs,symbol(value(n,"ref")));
      }
    });
    const fields = [], prompts = [], labels = [];
    function visit(n,parents,guard,form) {
      n = bare(n);
      if (!n) return;
      if (ts.isJsxExpression(n)) return visit(n.expression,parents,guard,form);
      if (ts.isJsxFragment(n)) return n.children.forEach(c=>visit(c,parents,guard,form));
      if (ts.isConditionalExpression(n)) {
        visit(n.whenTrue,parents,n.whenTrue,form);
        visit(n.whenFalse,parents,n.whenFalse,form);
        return;
      }
      if (ts.isBinaryExpression(n) && n.operatorToken.kind===K.AmpersandAmpersandToken)
        return visit(n.right,parents,n.right,form);
      if (!ts.isJsxElement(n) && !ts.isJsxSelfClosingElement(n)) return;
      const key = tag(n);
      const region = /^(div|section|article|main|aside|nav)$/.test(key);
      if (!safe(n,region)) return;
      if (region && (!attr(n,"ref") || refs.get(symbol(value(n,"ref")))===1))
        scroll(component,n,owner);
      if (attr(n,"hidden")) return;
      const site = {n,parents,guard,form};
      if (key==="output" && ts.isJsxElement(n)) prompts.push(site);
      if (key==="textarea" || key==="input") fields.push(site);
      if (key==="label") labels.push(site);
      if (region || /^(form|header|footer|p|span|fieldset)$/.test(key)) {
        if (key==="form") form=n;
        n.children?.forEach(c=>visit(c,[...parents,n],guard,form));
      }
    }
    visit(root,[],null,null);
    for (const out of prompts) {
      const name = str(out.n,"htmlFor");
      if (!/^[a-zA-Z0-9_:-]{1,80}$/.test(name) || ids.get(name)!==1 || outputs.get(name)!==1) continue;
      const peer = s => s.guard===out.guard && s.form===out.form;
      const control = fields.find(s=>peer(s) && str(s.n,"id")===name);
      if (!control) continue;
      prompt(component,out,control,[
        ...labels.filter(s=>peer(s) && str(s.n,"htmlFor")===name).map(s=>title(s.n)),
        short(str(control.n,"aria-label")),short(str(control.n,"placeholder")),
      ]);
    }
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
