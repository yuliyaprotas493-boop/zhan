"use strict";

// Project the same summary into the collapsed row. Never expose a new field,
// lift a permission check, change a filter, or invoke an arbitrary renderer.
module.exports = function rowBinding(ts, sf, checker, emit, group) {
  const {component, element, name, guard, labels, param, same, visible, children, bare, id, tag} = group;
  const K = ts.SyntaxKind;
  const expr = n => n && ts.isJsxExpression(n) && n.expression;
  const text = n => n.getText(sf);
  const attr = key => {
    const a = element.openingElement.attributes.properties.filter(p => p.name?.getText(sf) === key);
    return a.length === 1 && expr(a[0].initializer);
  };
  const access = (x, arg) => ts.isPropertyAccessExpression(x) && !x.questionDotToken &&
    same(x.expression, arg) && id(x.name);
  // Allow only the original, local string formatter. Reuse it verbatim so
  // visibility or redaction branches run in the same order as on expansion.
  function formatter(x) {
    if (!ts.isCallExpression(x) || !id(x.expression) || x.questionDotToken ||
        x.arguments.length !== 1 || !same(x.arguments[0],param)) return false;
    const fn = checker.getSymbolAtLocation(x.expression)?.valueDeclaration;
    if (!fn || !ts.isFunctionDeclaration(fn) || fn.parent !== sf || !fn.body ||
        fn.asteriskToken || fn.modifiers?.some(m=>m.kind===K.AsyncKeyword) || fn.parameters.length!==1) return false;
    const [p]=fn.parameters, arg=p.name;
    if (!id(arg) || p.initializer || p.dotDotDotToken) return false;
    function simple(n) {
      const v = bare(n);
      if (!v) return false;
      if (ts.isStringLiteralLike(v) || access(v,arg)) return true;
      return ts.isBinaryExpression(v) && [K.PlusToken,K.EqualsEqualsEqualsToken,K.ExclamationEqualsEqualsToken,
        K.AmpersandAmpersandToken,K.BarBarToken].includes(v.operatorToken.kind) && simple(v.left) && simple(v.right);
    }
    const ret=n=>ts.isReturnStatement(n) && simple(n.expression);
    const body=fn.body.statements;
    return body.length > 0 && ret(body.at(-1)) && body.slice(0,-1).every(s=>
      ts.isIfStatement(s) && simple(s.expression) && ret(s.thenStatement) && !s.elseStatement);
  }
  if (tag(element)!=="button" || id(name)===id(param) || guard.replace(/^!/,"")===id(param)) return;
  const key=attr("key"), expanded=attr("aria-expanded");
  if (!key || !access(key,param) || !expanded || !ts.isBinaryExpression(expanded) ||
      expanded.operatorToken.kind!==K.EqualsEqualsEqualsToken) return;
  const state = text(expanded.right)===text(key) ? expanded.left :
                text(expanded.left)===text(key) ? expanded.right : null;
  if (!state || !(id(state) || ts.isPropertyAccessExpression(state) && id(state.expression) &&
      id(state.name) && !state.questionDotToken) || text(key)===text(state)) return;
  const parts=children(element);
  if (parts.length!==2) return;
  const [summary, detail] = parts;
  const condition=expr(detail);
  if (!visible(summary) || !["span","div"].includes(tag(summary)) || !condition ||
      !ts.isBinaryExpression(condition) || condition.operatorToken.kind!==K.AmpersandAmpersandToken ||
      text(condition.left)!==text(expanded)) return;
  const value=bare(condition.right);
  if (tag(value)!=="span" || !visible(value) ||
      value.openingElement.attributes.properties.some(a=>id(a.name)!=="className" || !a.initializer ||
        !ts.isStringLiteralLike(a.initializer))) return;
  const child=children(value);
  if (child.length!==1) return;
  const shown=expr(child[0]);
  if (!shown || !(formatter(shown) || access(shown,param))) return;
  const old=text(summary), end=summary.closingElement.getStart(sf)-summary.getStart(sf);
  if (sf.text.indexOf(old)!==summary.getStart(sf) || sf.text.lastIndexOf(old)!==summary.getStart(sf)) return;
  for (const label of labels) {
    const when=(guard ? guard+" && " : "")+id(name)+" === "+JSON.stringify(label)+" && !("+text(expanded)+")";
    const addition="{"+when+" && "+text(value)+"}";
    const replacement=old.slice(0,end)+addition+old.slice(end);
    if (replacement.length<=3000) emit({kind:"summary", label, component,
      first:sf.getLineAndCharacterOfPosition(summary.getStart(sf)).line+1,
      edits:[{old,new:replacement}]});
  }
};
