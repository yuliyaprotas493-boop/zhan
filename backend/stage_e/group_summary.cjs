"use strict";

// The count is derived from the exact callback binding used for visible rows.
// Never duplicate a predicate, traverse the unfiltered input, or run user code.
module.exports = function summaries(ts, inspect, units, onGroup) {
  const K = ts.SyntaxKind, sites = [];
  const id = n => n && ts.isIdentifier(n) && /^[a-zA-Z_$][\w$]*$/.test(n.text) ? n.text : null;
  const bare = n => n && ts.isParenthesizedExpression(n) ? bare(n.expression) : n;
  const tag = n => n && ts.isJsxElement(n) && id(n.openingElement.tagName);
  const children = n => n.children.filter(x => !ts.isJsxText(x) || x.text.trim());
  const str = n => n && ts.isStringLiteralLike(n) && n.text.trim();
  function find(root, test) {
    const out = [];
    function visit(n) { if (test(n)) out.push(n); ts.forEachChild(n,visit); }
    visit(root);
    return out;
  }
  function css(n) {
    n=bare(n);
    if (!n) return false;
    if (ts.isStringLiteralLike(n)) return !/(hidden|invisible|sr-only|opacity-0|d-none|visually-hidden)/i.test(n.text);
    if (ts.isConditionalExpression(n)) return css(n.whenTrue) && css(n.whenFalse);
    return ts.isBinaryExpression(n) && n.operatorToken.kind === K.PlusToken && css(n.left) && css(n.right);
  }
  function visible(n) {
    if (ts.isJsxFragment(n)) return true;
    if (!/^(main|section|article|nav|aside|div|header|ul|ol|li|p|span|strong|b|button|a|h[1-6])$/.test(tag(n))) return false;
    return n.openingElement.attributes.properties.every(a => {
      const key = ts.isJsxAttribute(a) && ts.isIdentifier(a.name) && a.name.text;
      if (!key || /^(hidden|aria-hidden|aria-label|aria-labelledby|inert|style|dangerouslySetInnerHTML|role)$/.test(key)) return false;
      const x = a.initializer;
      return key !== "className" || css(x && ts.isJsxExpression(x) ? x.expression : x);
    });
  }
  function rendered(n, root) {
    for (let p=n.parent; p; p=p.parent) {
      if (!visible(p)) return false;
      if (p===root) return true;
    }
    return false;
  }
  const method = (n,key) => n && ts.isCallExpression(n) && !n.questionDotToken &&
    ts.isPropertyAccessExpression(n.expression) && !n.expression.questionDotToken && id(n.expression.name)===key;
  function mapper(call) {
    if (!method(call,"map") || call.arguments.length!==1) return;
    const fn=call.arguments[0];
    if (ts.isArrowFunction(fn) && !fn.modifiers && fn.parameters.length===1 &&
        !fn.parameters[0].initializer && !fn.parameters[0].dotDotDotToken) return fn;
  }
  function branch(expr) {
    const n=bare(expr);
    if (!ts.isArrayLiteralExpression(n) || !n.elements.length || n.elements.length>20) return;
    const labels=[];
    let clipped=false;
    for (const pair of n.elements) {
      if (!ts.isArrayLiteralExpression(pair) || pair.elements.length!==2) return;
      const label=str(pair.elements[0]), list=pair.elements[1];
      if (!label || labels.includes(label) || (!id(list) && !method(list,"slice") && !method(list,"filter"))) return;
      clipped ||= method(list,"slice");
      labels.push(label);
    }
    return {labels,clipped};
  }
  function analyze(sf,checker,index,component,fn) {
    const same=(a,b) => id(a) && id(a)===id(b) && checker.getSymbolAtLocation(a)?.valueDeclaration===b.parent;
    const block=fn.body;
    if (!block || fn.asteriskToken || fn.modifiers?.some(m=>m.kind===K.AsyncKeyword)) return;
    const last=ts.isBlock(block) ? block.statements.at(-1) : null;
    const root=bare(last ? ts.isReturnStatement(last) && last.expression : block);
    if (!root || !visible(root)) return;
    const maps=find(root,n=>method(n,"map"));
    if (maps.length!==2) return;
    const [outer,inner]=maps, group=mapper(outer), row=mapper(inner);
    if (!group || !row || !ts.isJsxExpression(outer.parent) || !rendered(outer.parent,root) ||
        !ts.isJsxExpression(inner.parent) || !id(outer.expression.expression)) return;
    const pair=group.parameters[0].name;
    if (!ts.isArrayBindingPattern(pair) || pair.elements.length!==2 ||
        pair.elements.some(e=>!ts.isBindingElement(e) || e.initializer || e.dotDotDotToken || !id(e.name))) return;
    const [name,list]=pair.elements.map(e=>e.name);
    let section=bare(group.body), display=list;
    // A local filtered view is safe only when both the map and the new count
    // consume the same const. Do not evaluate an inline predicate twice.
    if (ts.isBlock(section)) {
      const [decl,ret]=section.statements;
      if (section.statements.length!==2 || !ts.isVariableStatement(decl) ||
          !(decl.declarationList.flags & ts.NodeFlags.Const) || decl.declarationList.declarations.length!==1 ||
          !ts.isReturnStatement(ret) || !ret.expression) return;
      const local=decl.declarationList.declarations[0];
      if (!id(local.name) || !method(local.initializer,"filter") ||
          !same(local.initializer.expression.expression,list)) return;
      display=local.name;
      section=bare(ret.expression);
    }
    if (!same(inner.expression.expression,display)) return;
    if (ts.isConditionalExpression(section)) {
      const test=bare(section.condition);
      if (!ts.isPrefixUnaryExpression(test) || test.operator!==K.ExclamationToken ||
          !ts.isPropertyAccessExpression(test.operand) || id(test.operand.name)!=="length" ||
          !same(test.operand.expression,display) || section.whenTrue.kind!==K.NullKeyword) return;
      section=bare(section.whenFalse);
    }
    if (!visible(section) || children(section).length!==2) return;
    const [heading,container]=children(section);
    if (!/^h[1-6]$/.test(tag(heading)) || !visible(heading) || children(heading).length!==1) return;
    const title=children(heading)[0];
    if (!ts.isJsxExpression(title) || !same(title.expression,name)) return;
    let layer=container;
    while (visible(layer) && children(layer).length===1) layer=children(layer)[0];
    if (layer!==inner.parent) return;
    const element=bare(row.body), param=row.parameters[0].name;
    if (!visible(element) || !id(param) || !find(element,n=>{
      if (!ts.isJsxExpression(n) || !n.expression || !rendered(n,element)) return false;
      const x=n.expression;
      return same(x,param) || (ts.isPropertyAccessExpression(x) && same(x.expression,param));
    }).length) return;

    const source=outer.expression.expression;
    const d=checker.getSymbolAtLocation(source)?.valueDeclaration;
    let labels=[],guard="";
    if (d && ts.isVariableDeclaration(d) && d.parent.parent.parent===block &&
        d.parent.flags & ts.NodeFlags.Const && d.initializer) {
      const expr=bare(d.initializer);
      if (ts.isConditionalExpression(expr)) {
        const yes=branch(expr.whenTrue), no=branch(expr.whenFalse);
        if (!yes || !no || yes.clipped===no.clipped) return;
        const test=bare(expr.condition);
        const neg=ts.isPrefixUnaryExpression(test) && test.operator===K.ExclamationToken;
        const flag=neg ? test.operand : test;
        if (!id(flag) || !fn.parameters.some(p=>ts.isObjectBindingPattern(p.name) &&
            p.name.elements.some(e=>same(flag,e.name))) || [id(name),id(list),id(display)].includes(id(flag))) return;
        guard=(yes.clipped!==neg ? "!" : "")+id(flag);
        labels=(yes.clipped ? no : yes).labels;
      } else {
        const full=branch(expr);
        if (!full || full.clipped) return;
        labels=full.labels;
      }
    } else if (!fn.parameters.some(p=>same(source,p.name) || ts.isObjectBindingPattern(p.name) &&
               p.name.elements.some(e=>same(source,e.name)))) return;
    const line=n=>sf.getLineAndCharacterOfPosition(n).line+1;
    const anchor=heading.getText(sf);
    if (sf.text.split(anchor).length!==2 || anchor.length>512) return;
    const hints=labels.length ? labels : find(root,n=>ts.isJsxText(n) && n.text.trim() &&
      /^h[1-6]$/.test(tag(n.parent)) && rendered(n,root)).map(n=>n.text.trim());
    if (!hints.length) return;
    if (onGroup && labels.length)
      onGroup({component, guard, labels, name, element, param, heading, same, visible, rendered, children, bare, id, tag});
    return {index,component,label:hints.join("、"),expression:id(display),guard,anchor,
      line:line(heading.getStart(sf)),first:line(outer.getStart(sf)),last:line(outer.end)};
  }
  for (const [index,[ext,text]] of units.entries()) {
    const {sf,checker,errors}=inspect(ext,text);
    if (errors.length) return [];
    for (const s of sf.statements) {
      const decls=ts.isFunctionDeclaration(s) ? [s] :
        ts.isVariableStatement(s) && s.declarationList.flags & ts.NodeFlags.Const ? s.declarationList.declarations : [];
      for (const decl of decls) {
        const component=id(decl.name), fn=ts.isVariableDeclaration(decl) ? decl.initializer : decl;
        if (!component || !/^[A-Z]/.test(component) || !fn || !ts.isFunctionLike(fn)) continue;
        const site=analyze(sf,checker,index,component,fn);
        if (site) sites.push(site);
      }
    }
  }
  return sites.filter(x=>sites.filter(y=>x.component===y.component).length===1);
};
