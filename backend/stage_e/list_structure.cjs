"use strict";

// Only inspect JSX text nodes backed by the callback's own row parameter.
// Never derive a search key from metadata, handlers, or hidden alternatives.
module.exports = function lists(ts, inspect, units) {
  const K = ts.SyntaxKind;
  const id = n => n && ts.isIdentifier(n) && /^[a-zA-Z_$][\w$]*$/.test(n.text) ? n.text : null;
  const str = n => n && ts.isStringLiteralLike(n) ? n.text.trim() : null;
  const bare = n => n && ts.isParenthesizedExpression(n) ? bare(n.expression) : n;
  const jsx = n => ts.isJsxElement(n) || ts.isJsxSelfClosingElement(n);
  const head = n => ts.isJsxElement(n) ? n.openingElement : n;
  const tag = n => jsx(n) && id(head(n).tagName);
  const attr = (n,k) => head(n).attributes.properties.find(a => id(a.name)===k);
  const value = a => a && a.initializer && ts.isJsxExpression(a.initializer) ? a.initializer.expression : a?.initializer;
  const method = n => ts.isCallExpression(n) && ts.isPropertyAccessExpression(n.expression)
    && !n.questionDotToken && !n.expression.questionDotToken && id(n.expression.name);
  const constants = block => block.statements.filter(s => ts.isVariableStatement(s)
    && s.declarationList.flags & ts.NodeFlags.Const).flatMap(s => [...s.declarationList.declarations]);
  function find(root,test) {
    const out = [];
    function visit(n) {
      if (test(n)) out.push(n);
      ts.forEachChild(n,visit);
    }
    visit(root);
    return out;
  }
  function visible(n) {
    if (!/^[a-z]/.test(tag(n) || "") || ["template","script","style","noscript","details","dialog"].includes(tag(n))) return false;
    const attrs = head(n).attributes.properties;
    if (attrs.some(a => !ts.isJsxAttribute(a) || !ts.isIdentifier(a.name) || ["hidden","aria-hidden","style","inert","dangerouslySetInnerHTML"].includes(a.name.text))) return false;
    const css = value(attr(n,"className"));
    return !css || !find(css,x => /\b(hidden|invisible|sr-only)\b/.test(str(x) || "")).length;
  }
  function rendered(child,root) {
    for (let n=child.parent; n; n=n.parent) {
      if (!ts.isJsxFragment(n) && !visible(n)) return false;
      if (n===root) return true;
    }
    return false;
  }
  function hookFor(sf) {
    let namespace = null;
    for (const s of sf.statements) {
      if (!ts.isImportDeclaration(s) || str(s.moduleSpecifier)!=="react" || !s.importClause || s.importClause.isTypeOnly) continue;
      const {namedBindings:b, name} = s.importClause;
      if (id(name)) namespace=id(name);
      if (b && ts.isNamespaceImport(b)) namespace=id(b.name);
      if (b && ts.isNamedImports(b)) for (const e of b.elements)
        if (!e.isTypeOnly && id(e.propertyName || e.name)==="useState") return id(e.name);
    }
    return namespace && namespace+".useState";
  }
  function position(n,sf) {
    const start=n.getStart(sf), p=sf.getLineAndCharacterOfPosition(start);
    const prefix=sf.text.slice(start-p.character,start);
    return {line:p.line+1,column:[...prefix].length+1,clean:!prefix.trim()};
  }
  // Allow only pre-existing, row-local partitions. Dynamic queries or external
  // state in a predicate make an additional search ambiguous.
  function predicate(n,param) {
    n=bare(n);
    if (ts.isPropertyAccessExpression(n)) return id(n.expression)===param;
    if (ts.isPrefixUnaryExpression(n)) return n.operator===K.ExclamationToken && predicate(n.operand,param);
    if (ts.isBinaryExpression(n)) return [K.EqualsEqualsEqualsToken,K.ExclamationEqualsEqualsToken,
      K.AmpersandAmpersandToken,K.BarBarToken].includes(n.operatorToken.kind)
      && predicate(n.left,param) && predicate(n.right,param);
    return str(n)!==null || ts.isNumericLiteral(n) || [K.NullKeyword,K.TrueKeyword,K.FalseKeyword].includes(n.kind);
  }
  function partition(expr,grouped,locals,props) {
    function stream(n,depth=0) {
      if (!n || depth>6) return;
      if (id(n)) {
        if (props.has(id(n))) return {base:id(n),short:false};
        return stream(locals.get(id(n)),depth+1);
      }
      if (ts.isPropertyAccessExpression(n) && props.has(id(n.expression)) && id(n.name))
        return {base:id(n.expression)+"."+id(n.name),short:false};
      const op=method(n);
      if (!["filter","slice"].includes(op)) return;
      const base=stream(n.expression.expression,depth+1);
      if (!base || base.short) return;
      const [a,b]=n.arguments;
      if (op==="slice") return n.arguments.length===2 && ts.isNumericLiteral(a) && a.text==="0"
        && ts.isNumericLiteral(b) && Number(b.text)>0 ? {...base,short:true} : null;
      if (!a || !ts.isArrowFunction(a) || a.parameters.length!==1 || n.arguments.length!==1) return;
      const param=id(a.parameters[0].name);
      if (param && predicate(a.body,param)) return base;
    }
    function branch(n) {
      const labels=[], members=[];
      if (grouped) {
        if (!ts.isArrayLiteralExpression(n) || !n.elements.length || n.elements.length>12) return;
        for (const pair of n.elements) {
          if (!ts.isArrayLiteralExpression(pair) || pair.elements.length!==2) return;
          const label=str(pair.elements[0]);
          if (!label || labels.includes(label)) return;
          labels.push(label);
          members.push(stream(pair.elements[1]));
        }
      } else members.push(stream(n));
      const first=members[0];
      if (first && members.every(x => x && x.base===first.base && x.short===first.short))
        return {...first,labels};
    }
    if (!ts.isConditionalExpression(expr)) {
      const all=branch(expr);
      return all && !all.short ? {guard:"",labels:all.labels} : null;
    }
    const test=bare(expr.condition);
    const negated=ts.isPrefixUnaryExpression(test) && test.operator===K.ExclamationToken;
    const name=id(negated ? test.operand : test);
    if (!props.has(name)) return;
    const yes=branch(bare(expr.whenTrue)), no=branch(bare(expr.whenFalse));
    if (!yes || !no || yes.short===no.short || yes.base!==no.base) return;
    return {guard:(yes.short!==negated ? "!" : "")+name,labels:(yes.short?no:yes).labels};
  }
  // Reject explicit non-string field types. External types or JSX without
  // annotations remain unproved: the consumer must still test typeof.
  function fieldAllowed(sf,fn,inner,source,grouped,field) {
    function resolve(t) {
      if (!t || !ts.isTypeReferenceNode(t)) return t;
      const decl=sf.statements.find(s => (ts.isTypeAliasDeclaration(s) || ts.isInterfaceDeclaration(s))
        && id(s.name)===id(t.typeName));
      return decl?.type || decl;
    }
    function member(t,k) {
      return resolve(t)?.members?.find(p => ts.isPropertySignature(p) && id(p.name)===k)?.type;
    }
    function element(t) {
      if (!t) return;
      if (ts.isArrayTypeNode(t)) return t.elementType;
      if (ts.isTypeReferenceNode(t) && ["Array","ReadonlyArray"].includes(id(t.typeName))) return t.typeArguments?.[0];
    }
    const declared=constants(fn.body).find(d => id(d.name)===source)?.type;
    let row=element(declared || member(fn.parameters[0]?.type,source));
    if (grouped && row && ts.isTupleTypeNode(row)) row=element(row.elements[1]);
    const type=member(inner.arguments[0].parameters[0].type || row,field);
    return !type || resolve(type)?.kind===K.StringKeyword;
  }
  function candidate(sf,index,component,fn,hook) {
    if (!fn.body || !ts.isBlock(fn.body) || fn.modifiers?.some(m => m.kind===K.AsyncKeyword)) return;
    const block=fn.body, first=block.statements[0], ret=block.statements.at(-1);
    if (!first || !ts.isReturnStatement(ret) || !ret.expression || ts.isExpressionStatement(first)) return;
    const root=bare(ret.expression);
    if (!ts.isJsxFragment(root) && !ts.isJsxElement(root)) return;
    const start=position(first,sf), end=position(ret,sf);
    if (!start.clean || !end.clean || fn.asteriskToken) return;
    const locals=new Map(), props=new Set(), params=new Set();
    for (const p of fn.parameters) {
      if (id(p.name)) params.add(id(p.name));
      if (ts.isObjectBindingPattern(p.name)) for (const x of p.name.elements)
        if (id(x.name) && !x.dotDotDotToken) params.add(id(x.name));
    }
    for (const param of params) props.add(param);
    for (const d of constants(block)) {
      if (id(d.name) && d.initializer) locals.set(id(d.name),bare(d.initializer));
      if (ts.isObjectBindingPattern(d.name) && d.initializer && (params.has(id(d.initializer))
          || ts.isPropertyAccessExpression(d.initializer) && params.has(id(d.initializer.expression))))
        for (const x of d.name.elements) if (id(x.name) && !x.dotDotDotToken && !x.initializer) props.add(id(x.name));
    }
    const binding=hook.split(".")[0];
    if (props.has(binding) || locals.has(binding) || find(block,n =>
        (ts.isBindingElement(n) || ts.isVariableDeclaration(n) || ts.isFunctionDeclaration(n)) && id(n.name)===binding).length) return;
    if (find(block,n => jsx(n) && (!/^[a-z]/.test(tag(n) || "") || ["input","select","textarea","form","search"].includes(tag(n))
        || ["search","searchbox"].includes(str(value(attr(n,"role")))) || attr(n,"onInput") || attr(n,"contentEditable"))).length) return;
    const maps=find(root,n => method(n)==="map");
    if (maps.length<1 || maps.length>2) return;
    const grouped=maps.length===2, outer=maps[0], inner=maps.at(-1);
    for (const map of maps) {
      if (!id(map.expression.expression) || !ts.isJsxExpression(map.parent) || map.arguments.length!==1
          || !ts.isArrowFunction(map.arguments[0]) || map.arguments[0].parameters.length!==1
          || !map.parent.getText(sf).startsWith("{"+id(map.expression.expression)+".map(")) return;
    }
    const line=position(outer.parent,sf), mapPos=position(inner.parent,sf);
    const wrapper=outer.parent.parent;
    if (!line.clean || !rendered(outer.parent,root) || !ts.isJsxFragment(wrapper)
        && !["main","section","div","article","aside","nav"].includes(tag(wrapper))) return;
    const source=id(outer.expression.expression), rows=id(inner.expression.expression);
    const init=locals.get(source) || (props.has(source) && outer.expression.expression);
    if (!init) return;
    const meta=partition(init,grouped,locals,props);
    if (!meta || meta.guard && !params.has(meta.guard.replace(/^!/,""))) return;
    if (grouped) {
      const cb=outer.arguments[0], pair=cb.parameters[0].name;
      if (!ts.isArrayBindingPattern(pair) || pair.elements.length!==2
          || !pair.elements.every(x => ts.isBindingElement(x) && !x.dotDotDotToken && !x.initializer && id(x.name))
          || id(pair.elements[1].name)!==rows) return;
      let group=bare(cb.body);
      if (ts.isConditionalExpression(group)) {
        const test=bare(group.condition);
        if (group.whenTrue.kind!==K.NullKeyword || !ts.isPrefixUnaryExpression(test) || test.operator!==K.ExclamationToken
            || !ts.isPropertyAccessExpression(test.operand) || id(test.operand.expression)!==rows
            || id(test.operand.name)!=="length") return;
        group=bare(group.whenFalse);
      }
      if (!rendered(inner.parent,group) || !find(group,n => ts.isJsxExpression(n)
          && id(n.expression)===id(pair.elements[0].name) && rendered(n,group)).length) return;
    }
    const callback=inner.arguments[0], item=id(callback.parameters[0].name), row=bare(callback.body);
    if (!item || !ts.isJsxElement(row)) return;
    const fields=new Set();
    for (const node of find(row,ts.isJsxExpression)) {
      const x=node.expression;
      if (x && ts.isPropertyAccessExpression(x) && id(x.expression)===item && id(x.name)
          && rendered(node,row)) fields.add(id(x.name));
    }
    if (fields.size!==1 || !fieldAllowed(sf,fn,inner,source,grouped,[...fields][0])) return;
    const labels=[...meta.labels],hints=[];
    for (const node of find(root,ts.isJsxText)) {
      const label=node.text.trim().replace(/\s+/gu," ");
      if (!label || label.length>120 || ts.findAncestor(node,ts.isFunctionLike)!==fn
          || ts.findAncestor(node,n => jsx(n) && !visible(n))) continue;
      if (!grouped && /^h[1-6]$/.test(tag(node.parent))) labels.push(label);
      else if (["button","a"].includes(tag(node.parent))) hints.push(label);
    }
    const prop = fn.parameters.flatMap(p => ts.isObjectBindingPattern(p.name)?[...p.name.elements]:[])
      .find(x => id(x.name)===meta.guard.replace(/^!/,""));
    if (meta.guard && (!prop || prop.initializer && ![K.TrueKeyword,K.FalseKeyword].includes(prop.initializer.kind))) return;
    const flag=prop && {name:id(prop.propertyName || prop.name),fallback:prop.initializer?.kind===K.TrueKeyword};
    return {index,component,flag,kind:grouped?"grouped":"simple",hook,hookLine:start.line,returnLine:end.line,
      line:line.line,column:line.column,source,rows,item,field:[...fields][0],mapLine:mapPos.line,mapColumn:mapPos.column,
      guard:meta.guard,labels:labels.slice(0,12),hints:[...new Set(hints)].slice(0,8)};
  }
  const rows=[],uses=new Map();
  for (const [index,[ext,source]] of units.entries()) {
    const {sf,errors}=inspect(ext,source);
    if (errors.length) return [];
    for (const el of find(sf,n => /^[A-Z]/.test(tag(n) || ""))) {
      const name=tag(el);
      const flags=new Map();
      for (const a of head(el).attributes.properties) {
        if (!ts.isJsxAttribute(a)) { flags.set(null,null); continue; }
        const v=value(a);
        flags.set(id(a.name),!a.initializer || v?.kind===K.TrueKeyword ? true : v?.kind===K.FalseKeyword ? false : null);
      }
      if (!uses.has(name)) uses.set(name,[]);
      uses.get(name).push(flags);
    }
    const hook=hookFor(sf);
    if (!hook) continue;
    for (const decl of [...sf.statements.filter(ts.isFunctionDeclaration),...constants(sf)]) {
      const name=id(decl.name);
      const fn=ts.isVariableDeclaration(decl)?decl.initializer:decl;
      if (!name || !/^[A-Z]/.test(name) || !fn || !ts.isFunctionLike(fn)) continue;
      const result=candidate(sf,index,name,fn,hook);
      if (result) rows.push(result);
    }
  }
  return rows.filter(x => {
    if (rows.filter(y=>x.component===y.component).length!==1) return false;
    const calls=uses.get(x.component) || [];
    if (!calls.length) return true;
    if (!x.flag) return calls.length===1;
    const modes=calls.map(attrs => attrs.has(null) ? null :
      attrs.has(x.flag.name) ? attrs.get(x.flag.name) : x.flag.fallback);
    return !modes.includes(null) && modes.filter(v=>v!==x.guard.startsWith("!")).length===1;
  }).map(({flag,...site}) => site);
};
