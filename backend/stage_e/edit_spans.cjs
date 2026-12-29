"use strict";

// Only the pinned compiler gets to resolve source offsets. Return positions,
// never code. Each replacement must also occupy a complete node after editing.
module.exports = function spans(ts, inspect, units) {
  const result = [];
  for (const [index, unit] of units.entries()) {
    const {sf, errors} = inspect(...unit);
    if (errors.length) throw Error("input does not parse");
    const pos = n => sf.getLineAndCharacterOfPosition(n);
    const jsx = n => ts.isJsxElement(n) || ts.isJsxFragment(n) || ts.isJsxSelfClosingElement(n);
    const parent = n => ts.isJsxElement(n) || ts.isJsxFragment(n);
    function emit(kind, start, end, body) {
      const a = pos(start), b = pos(end);
      if (a.line !== b.line || b.character > 4096) return;
      if (result.length >= 32768) throw Error("too many spans");
      // Convert UTF-16 columns to Python string indices, including astral text.
      const column = p => Array.from(sf.text.slice(start - a.character, p)).length;
      result.push([index, a.line + 1, column(start), column(end), kind,
                   body ? pos(body.getStart(sf)).line + 1 : 0, body ? pos(body.end - 1).line + 1 : 0]);
    }
    function node(kind, n, body) {
      if (n && n.end > n.getStart(sf)) emit(kind, n.getStart(sf), n.end, body);
    }
    function visit(n) {
      if (ts.isConditionalExpression(n)) {
        node("guard", n.condition, n.whenTrue);
        node("guard", n.condition, n.whenFalse);
      }
      if (ts.isBinaryExpression(n) && n.operatorToken.kind === ts.SyntaxKind.AmpersandAmpersandToken &&
          !(ts.isBinaryExpression(n.parent) && n.parent.left === n))
        node("guard", n.left, n.right);
      if (ts.isJsxOpeningElement(n) || ts.isJsxSelfClosingElement(n))
        emit("add", n.tagName.end, n.tagName.end);
      if (ts.isJsxAttribute(n)) node("attr", n);
      if (ts.isJsxText(n) && n.text.trim()) {
        const start = n.pos + n.text.length - n.text.trimStart().length;
        emit("text", start, start + n.text.trim().length);
      }
      if ((jsx(n) || ts.isJsxExpression(n)) && parent(n.parent)) {
        emit("before", n.getStart(sf), n.getStart(sf));
        emit("after", n.end, n.end);
        node("child", n);
      }
      if (ts.isJsxExpression(n)) node("expr", n.expression);
      if (ts.isVariableDeclaration(n)) node("init", n.initializer);
      if (ts.isExpressionStatement(n)) node("call", n.expression);
      ts.forEachChild(n, visit);
    }
    visit(sf);
  }
  return result;
};
