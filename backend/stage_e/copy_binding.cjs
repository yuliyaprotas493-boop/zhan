"use strict";

// Only copy a single plain string that is already being rendered. Capture it
// once inside its render guard, never scrape a container or read a record again.
module.exports = function copy(ts, sf, checker, emit) {
  if (sf.parseDiagnostics.length || sf.bindDiagnostics?.length) return;
  const K = ts.SyntaxKind, text = sf.text;
  const id = n => n && ts.isIdentifier(n) ? n.text : "";
  const tag = n => n && ts.isJsxElement(n) ? id(n.openingElement.tagName) : "";
  const decl = n => checker.getSymbolAtLocation(n)?.valueDeclaration;
  const start = n => n.getStart(sf);
  const props = n => n.openingElement.attributes.properties;
  const attr = (n,key) => props(n).find(a => id(a.name) === key);
  const children = n => n.children.filter(c => ts.isJsxText(c) ? c.text.trim() : !ts.isJsxExpression(c) || c.expression);
  const str = n => n && ts.isStringLiteralLike(n) ? n.text : "";
  const privateName = /password|passcode|token|secret|credential|auth|private|api.?key|cookie|session|密码|密钥|口令|令牌|证件|隐私|验证码|秘密|身份证|银行卡/i;
  function bare(n) {
    while (n && ts.isParenthesizedExpression(n)) n = n.expression;
    return n;
  }
  function value(n,key) {
    const v = attr(n,key)?.initializer;
    return v && ts.isJsxExpression(v) ? bare(v.expression) : v;
  }
  function safe(n) {
    const names = props(n).map(a => id(a.name)), css = value(n,"className");
    return new Set(names).size === names.length &&
      names.every(k => /^(className|id|key|ref|lang|dir|aria-label)$/.test(k)) &&
      (!css || !!str(css) && !/hidden|invisible|sr-only|d-none|opacity-0/i.test(str(css)));
  }
  function field(expr) {
    if (!expr) return false;
    const member = ts.isPropertyAccessExpression(expr) && !expr.questionDotToken;
    const root = member ? expr.expression : expr;
    if (!id(root) || privateName.test(id(root)) ||
        !/^(title|heading|subject|body|text|content|description|message)$/i.test(id(member ? expr.name : expr))) return false;
    const d = decl(root);
    if (!d || privateName.test(d.getText(sf))) return false;
    if (ts.isParameter(d)) return !d.initializer;
    if (!ts.isBindingElement(d) || d.initializer || d.dotDotDotToken || d.propertyName) return false;
    const binding = d.parent.parent;
    if (ts.isParameter(binding)) return !binding.initializer;
    if (!ts.isVariableDeclaration(binding) || !(binding.parent.flags & ts.NodeFlags.Const) ||
        !ts.isArrayBindingPattern(d.parent) || d.parent.elements[0] !== d) return false;
    const init = bare(binding.initializer);
    if (!init || !ts.isCallExpression(init) || id(init.expression) !== "useState" ||
        init.arguments.some(x => x.kind !== K.NullKeyword && !(ts.isStringLiteralLike(x) && x.text === ""))) return false;
    const imported = decl(init.expression) || checker.getSymbolAtLocation(init.expression)?.declarations?.[0];
    return !!imported && ts.isImportSpecifier(imported) && !imported.isTypeOnly && !imported.propertyName &&
      !imported.parent.parent.isTypeOnly && str(imported.parent.parent.parent.moduleSpecifier) === "react";
  }
  function simple(n, params = []) {
    n = bare(n);
    if (!n) return false;
    if (id(n)) return !params.includes(decl(n));
    if (ts.isPrefixUnaryExpression(n)) return n.operator === K.ExclamationToken && simple(n.operand,params);
    return ts.isBinaryExpression(n) && [K.BarBarToken,K.AmpersandAmpersandToken].includes(n.operatorToken.kind)
      && simple(n.left,params) && simple(n.right,params);
  }
  // A local button factory must forward both arguments directly. No callback
  // wrappers, prop spreads, extra effects or permissions derived from the label.
  function action(site, owner) {
    let node = site, label, factory, params = [];
    if (ts.isJsxExpression(site)) {
      const call = bare(site.expression);
      if (!call || !ts.isCallExpression(call) || !id(call.expression) || call.questionDotToken ||
          call.arguments.length !== 2 || !ts.isArrowFunction(call.arguments[1])) return;
      const d = decl(call.expression);
      if (!d || !ts.isVariableDeclaration(d) || !(d.parent.flags & ts.NodeFlags.Const) ||
          d.parent.parent.parent !== owner.body || !d.initializer || !ts.isArrowFunction(d.initializer)) return;
      const fn = d.initializer;
      params = [...fn.parameters];
      if (fn.modifiers?.length || ![2,3].includes(params.length) || params.some(p => !id(p.name) || p.dotDotDotToken) ||
          params[0].initializer || params[1].initializer || params.length === 3 &&
          params[2].initializer?.kind !== K.FalseKeyword) return;
      node = bare(fn.body);
      factory = id(call.expression);
      label = str(bare(call.arguments[0]));
    }
    if (tag(node) !== "button" || str(value(node,"type")) !== "button") return;
    const keys = props(node).map(a => id(a.name));
    if (new Set(keys).size !== keys.length || keys.some(k => !/^(type|className|disabled|onClick)$/.test(k))) return;
    const disabled = attr(node,"disabled"), css = value(node,"className");
    if (disabled && !simple(value(node,"disabled"),params)) return;
    const visible = v => str(v) && !/hidden|invisible|sr-only|d-none|opacity-0/i.test(str(v));
    if (css && !visible(css) && !(params.length === 3 && ts.isConditionalExpression(css) &&
        id(css.condition) && decl(css.condition) === params[2] && visible(css.whenTrue) && visible(css.whenFalse))) return;
    const click = value(node,"onClick"), parts = children(node);
    if (!click || parts.length !== 1) return;
    const caption = parts[0], expr = ts.isJsxExpression(caption) && bare(caption.expression);
    if (factory) {
      if (!id(expr) || decl(expr) !== params[0] || !id(click) || decl(click) !== params[1]) return;
    } else {
      if (!id(click) && !ts.isArrowFunction(click)) return;
      label = ts.isJsxText(caption) ? caption.text : str(expr);
    }
    const match = /^(?:修改|编辑|更改|edit\s+|revise\s+)\s*([\p{L}\p{N}][\p{L}\p{N} ]{0,47})$/iu.exec(label.trim());
    if (!match || privateName.test(match[1])) return;
    const name = match[1], title = JSON.stringify((/^[a-z]/i.test(label.trim()) ? "Copy " : "复制") + name);
    const render = handler => factory ? factory+"("+title+", "+handler+")" :
      '<button type="button"'+["className","disabled"].map(k => attr(node,k) ? " "+attr(node,k).getText(sf) : "").join("")+
      " onClick={"+handler+"}>{"+title+"}</button>";
    return {site,label:name,render};
  }
  function inspectGroup(group, owner, component) {
    if (group.end - start(group) > 2600 || attr(group,"ref")) return;
    const parts = children(group), fields = [], actions = [];
    for (const child of parts) {
      if (/^(h[1-6]|p)$/.test(tag(child))) {
        const list = children(child);
        if (list.length === 1 && ts.isJsxExpression(list[0])) {
          const expr = bare(list[0].expression);
          if (field(expr) && safe(child) && !attr(child,"ref") && !attr(child,"aria-label")) fields.push(expr);
          else if (expr && (id(expr) || ts.isPropertyAccessExpression(expr))) return;
        }
      }
      let row = child;
      if (ts.isJsxExpression(row)) {
        const x = bare(row.expression);
        if (x && ts.isBinaryExpression(x) && x.operatorToken.kind === K.AmpersandAmpersandToken &&
            simple(x.left)) row = bare(x.right);
      }
      if (/^(div|footer)$/.test(tag(row)) && safe(row)) {
        const items = children(row);
        if (items.length !== 1) continue;
        row = items[0];
      }
      const item = action(row,owner);
      if (item && (row === child || ts.isJsxElement(row.parent))) actions.push(item);
    }
    if (fields.length !== 1 || actions.length !== 1) return;
    const [fieldNode] = fields, [{site,label,render}] = actions;
    const old = group.getText(sf), base = start(group);
    if (site.end <= fieldNode.end || /复制|\bcopy\b|\.clipboard\b/i.test(old) ||
        text.indexOf(old) !== base || text.lastIndexOf(old) !== base ||
        ["navigator","window"].some(key => checker.resolveName(key,site,ts.SymbolFlags.Value | ts.SymbolFlags.Alias,false))) return;
    let captured = "displayedText";
    while (old.includes(captured)) captured += "_";
    const nl = text.includes("\r\n") ? "\r\n" : "\n";
    const indent = n => text.slice(text.lastIndexOf("\n",start(n)-1)+1,start(n)).match(/^[ \t]*/)[0];
    const line = nl + indent(site) + "  ";
    const callback = [
      "async () => {",
      "  try {",
      "    await navigator.clipboard.writeText("+captured+");",
      "  } catch {",
      '    window.alert("未能复制，请检查浏览器的剪贴板权限。");',
      "  }",
      "}",
    ].join(line);
    const add = line+'{typeof '+captured+' === "string" && '+captured+'.length > 0 && '+render(callback)+'}';
    const body = text.slice(base,start(fieldNode)) + captured + text.slice(fieldNode.end,site.end) + add + text.slice(site.end,group.end);
    const wrap = ts.isJsxElement(group.parent) || ts.isJsxFragment(group.parent);
    const replacement = (wrap ? "{" : "") + "(" + captured + " => (" + nl + indent(group) + body +
      nl + indent(group) + "))(" + fieldNode.getText(sf) + ")" + (wrap ? "}" : "");
    if (replacement.length <= 3000) emit({kind:"copy",component,label,
      first:sf.getLineAndCharacterOfPosition(start(fieldNode)).line+1,edits:[{old,new:replacement}]});
  }
  function inspect(owner,component) {
    if (!owner.body || !/^[A-Z][$\w]*$/.test(component)) return;
    let root = owner.body;
    if (ts.isBlock(root)) {
      const last = root.statements.at(-1);
      if (!last || !ts.isReturnStatement(last)) return;
      root = last.expression;
    }
    function visit(n) {
      n = bare(n);
      if (!n) return;
      if (ts.isJsxExpression(n)) visit(n.expression);
      else if (ts.isJsxFragment(n)) n.children.forEach(visit);
      else if (ts.isBinaryExpression(n) && n.operatorToken.kind === K.AmpersandAmpersandToken &&
          simple(n.left)) visit(n.right);
      else if (/^(div|main|article|section|aside|dialog)$/.test(tag(n)) && safe(n)) {
        inspectGroup(n,owner,component);
        n.children.forEach(visit);
      }
    }
    visit(root);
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
