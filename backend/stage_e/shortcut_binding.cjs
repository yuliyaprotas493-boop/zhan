"use strict";

// Project source is data. Never inline a handler, read a prop a second time,
// or re-evaluate a render condition on a keyboard event.
module.exports = function shortcuts(ts, sf, checker, emit) {
  const K = ts.SyntaxKind;
  const marker = "data-editor-shortcut";
  if (sf.parseDiagnostics.length || sf.bindDiagnostics?.length ||
      sf.text.toLowerCase().includes(marker)) return;
  const id = n => n && ts.isIdentifier(n) ? n.text : "";
  function bare(n) {
    while (n && ts.isParenthesizedExpression(n)) n = n.expression;
    return n;
  }
  const element = n => ts.isJsxElement(n) || ts.isJsxSelfClosingElement(n);
  const head = n => ts.isJsxElement(n) ? n.openingElement : n;
  const tag = n => id(head(n).tagName);
  const props = n => head(n).attributes.properties;
  const attr = (n, name) => props(n).find(a => id(a.name) === name);
  function value(a) {
    const v = a?.initializer;
    return v && ts.isJsxExpression(v) ? bare(v.expression) : v;
  }
  const literal = n => n && ts.isStringLiteralLike(n) ? n.text : null;
  const bool = n => n?.kind === K.TrueKeyword || n?.kind === K.FalseKeyword;
  function simple(n) {
    n = bare(n);
    if (!n) return false;
    if (id(n) || bool(n) || literal(n) !== null || ts.isNumericLiteral(n) || n.kind === K.NullKeyword) return true;
    if (ts.isPropertyAccessExpression(n)) return !!id(n.name) && simple(n.expression);
    if (ts.isPrefixUnaryExpression(n)) return n.operator === K.ExclamationToken && simple(n.operand);
    return ts.isBinaryExpression(n) && [K.AmpersandAmpersandToken, K.BarBarToken,
      K.EqualsEqualsEqualsToken, K.ExclamationEqualsEqualsToken, K.GreaterThanToken,
      K.LessThanToken, K.GreaterThanEqualsToken, K.LessThanEqualsToken].includes(n.operatorToken.kind)
      && simple(n.left) && simple(n.right);
  }

  // Accept only an existing lexical function and a fixed invocation. In
  // particular, never turn an event parameter into a keyboard event.
  function action(button, owner) {
    let call = value(attr(button, "onClick")), args = [];
    if (call && ts.isArrowFunction(call)) {
      if (call.parameters.length || call.modifiers?.length) return false;
      call = bare(call.body);
      if (ts.isVoidExpression(call)) call = bare(call.expression);
      if (!ts.isCallExpression(call) || call.questionDotToken || call.typeArguments ||
          call.arguments.length > 1 || !call.arguments.every(x => bool(x) || literal(x) !== null)) return false;
      args = call.arguments;
      call = call.expression;
    }
    if (!id(call)) return false;
    const d = checker.getSymbolAtLocation(call)?.valueDeclaration;
    if (!d || !ts.isBlock(owner.body)) return false;
    let fn;
    if (ts.isFunctionDeclaration(d) && d.parent === owner.body) fn = d;
    if (ts.isVariableDeclaration(d) && d.parent.flags & ts.NodeFlags.Const &&
        d.parent.parent.parent === owner.body && d.end < button.getStart(sf)) fn = bare(d.initializer);
    return !!fn && !!fn.body && (ts.isFunctionDeclaration(fn) || ts.isArrowFunction(fn) ||
      ts.isFunctionExpression(fn)) && !fn.asteriskToken && fn.parameters.length === args.length &&
      fn.parameters.every(p => id(p.name) && !p.dotDotDotToken && !p.initializer);
  }

  // Include literal alternatives and nested static captions when checking for
  // a conflicting name, even if the other button itself cannot be bound.
  function captions(button) {
    const result = new Set();
    function collect(n) {
      if (ts.isJsxText(n) || ts.isStringLiteralLike(n)) {
        result.add(n.text.trim().replace(/ +/g, " "));
      } else if (ts.isJsxElement(n) || ts.isJsxFragment(n)) n.children.forEach(collect);
      else if (ts.isJsxExpression(n) && n.expression) collect(bare(n.expression));
      else if (ts.isConditionalExpression(n)) {
        collect(bare(n.whenTrue));
        collect(bare(n.whenFalse));
      }
    }
    collect(button);
    return result;
  }
  function label(button) {
    if (!ts.isJsxElement(button)) return "";
    const children = button.children.filter(c => !ts.isJsxText(c) || c.text.trim());
    if (children.length !== 1) return "";
    const c = children[0];
    const text = ts.isJsxText(c) ? c.text : ts.isJsxExpression(c) ? literal(bare(c.expression)) : null;
    if (!text || /[\p{Cc}\p{Cf}]|&(?:#\w+|\w+);/u.test(text.trim())) return "";
    return text.trim().replace(/ +/g, " ");
  }

  // Follow direct JSX children only. Loops, aliases, render props, nested
  // callbacks and unknown wrappers cannot establish one editor per form.
  function path(n, root) {
    for (;;) {
      if (element(n)) {
        const names = props(n).map(a => id(a.name));
        if (!/^[a-z][a-z0-9]*$/.test(tag(n)) || new Set(names).size !== names.length ||
            names.some(x => !x || /^(?:hidden|inert|aria-hidden|aria-disabled|style|form|contentEditable|dangerouslySetInnerHTML|aria-keyshortcuts|accessKey|onKey.*)$/i.test(x)) ||
            ["dialog", "details", "template", "noscript"].includes(tag(n))) return false;
        const disabled = attr(n, "disabled");
        if (disabled && (!simple(value(disabled)) || value(disabled).kind === K.TrueKeyword ||
            literal(value(disabled)) !== null)) return false;
      }
      if (n === root) return true;
      const p = n.parent;
      if (ts.isJsxElement(p) || ts.isJsxFragment(p) || ts.isParenthesizedExpression(p) ||
          ts.isJsxExpression(p) && !p.dotDotDotToken ||
          ts.isBinaryExpression(p) && p.operatorToken.kind === K.AmpersandAmpersandToken &&
            p.right === n && simple(p.left) && p.left.kind !== K.FalseKeyword ||
          ts.isConditionalExpression(p) && p.condition !== n && simple(p.condition) && !bool(p.condition)) {
        n = p;
      } else return false;
    }
  }

  // The exact combination owns Enter even if the action is currently absent.
  // Otherwise a single-line control could submit an unrelated default action.
  const modifiers = {Ctrl:"ctrlKey", Meta:"metaKey", Shift:"shiftKey", Alt:"altKey"};
  function handler(mod, indent) {
    const mismatch = Object.keys(modifiers).map(k => (k === mod ? "!" : "") + "event." + modifiers[k]).join(" || ");
    return [
      "onKeyDown={event => {",
      '  if (event.defaultPrevented || event.key !== "Enter" || event.nativeEvent.isComposing || event.nativeEvent.keyCode === 229 ||',
      "      " + mismatch + ") return;",
      "  const field = event.currentTarget;",
      "  if (event.target !== field || field.ownerDocument.activeElement !== field) return;",
      "  event.preventDefault();",
      '  if (event.repeat || field.readOnly || field.matches(":disabled") || !field.form) return;',
      '  if (field.closest("form") !== field.form || typeof field.form.querySelectorAll !== "function" ||',
      '      field.form.querySelectorAll("textarea, input").length !== 1) return;',
      '  const actions = field.form.querySelectorAll("button[' + marker + ']");',
      "  const action = actions[0];",
      "  if (actions.length !== 1 || !(action instanceof HTMLButtonElement) || action.form !== field.form ||",
      '      action.type !== "button" || action.matches(":disabled") ||',
      '      action.closest(\'[hidden], [inert], [aria-hidden="true"], [aria-disabled="true"]\') ||',
      "      !action.checkVisibility?.({checkOpacity: true, checkVisibilityCSS: true})) return;",
      "  action.click();",
      "}}",
    ].join((sf.text.includes("\r\n") ? "\r\n" : "\n") + indent);
  }
  function edit(n, insertion) {
    const old = n.getText(sf), start = n.getStart(sf);
    const offset = head(n).tagName.end - start;
    if (old.length + insertion.length + 1 > 3000 ||
        sf.text.indexOf(old) !== start || sf.text.lastIndexOf(old) !== start) return null;
    return {old, new: old.slice(0, offset) + " " + insertion + old.slice(offset)};
  }
  function analyze(form, owner, component, root) {
    const fields = [], buttons = [];
    function scan(n) {
      if (element(n)) {
        const kind = tag(n);
        if (!/^[a-z][a-z0-9]*$/.test(kind) || (kind === "form" && n !== form) ||
            props(n).some(a => !id(a.name) || ["contentEditable", "dangerouslySetInnerHTML"].includes(id(a.name)))) return true;
        if (kind === "button") buttons.push(n);
        if (kind === "textarea" || kind === "input") {
          const type = attr(n, "type");
          if (type && (kind !== "input" || literal(value(type)) !== "text")) return true;
          fields.push(n);
        }
      }
      return ts.forEachChild(n, scan);
    }
    if (scan(form) || fields.length !== 1) return;
    const field = fields[0];
    if (!path(field, root) || attr(field, "readOnly") || attr(field, "list") ||
        checker.resolveName("HTMLButtonElement", field, ts.SymbolFlags.Value | ts.SymbolFlags.Alias, false)) return;
    const pos = sf.getLineAndCharacterOfPosition(field.getStart(sf));
    const indent = " ".repeat(Math.min(40, pos.character + 2));
    const counts = new Map();
    for (const b of buttons)
      for (const caption of captions(b)) counts.set(caption, (counts.get(caption) || 0) + 1);
    for (const button of buttons) {
      const name = label(button);
      if (!name || name.length > 120 || counts.get(name) !== 1 ||
          literal(value(attr(button, "type"))) !== "button" || !path(button, root) ||
          attr(button, "aria-label") || attr(button, "aria-labelledby") ||
          !action(button, owner)) continue;
      const target = edit(button, marker + '=""');
      if (!target) continue;
      for (const mod of Object.keys(modifiers)) {
        const editor = edit(head(field), handler(mod, indent));
        if (editor) emit({kind:"shortcut", label:name, component,
          first:sf.getLineAndCharacterOfPosition(button.getStart(sf)).line + 1,
          key:mod + "+Enter", edits:[editor, target]});
      }
    }
  }
  function inspect(owner, name) {
    if (!owner?.body || !/^[A-Z][$\w]*$/.test(name)) return;
    let root = owner.body;
    if (ts.isBlock(root)) {
      const last = root.statements.at(-1);
      if (!last || !ts.isReturnStatement(last)) return;
      root = last.expression;
    }
    root = bare(root);
    if (!root || !(ts.isJsxElement(root) || ts.isJsxFragment(root))) return;
    function visit(n) {
      if (ts.isJsxElement(n) && tag(n) === "form") analyze(n, owner, name, root);
      else if (!ts.isFunctionLike(n)) ts.forEachChild(n, visit);
    }
    visit(root);
  }
  for (const s of sf.statements) {
    if (ts.isFunctionDeclaration(s)) inspect(s, id(s.name));
    if (ts.isVariableStatement(s) && s.declarationList.flags & ts.NodeFlags.Const)
      for (const d of s.declarationList.declarations) {
        const f = bare(d.initializer);
        if (f && (ts.isArrowFunction(f) || ts.isFunctionExpression(f))) inspect(f, id(d.name));
      }
  }
};
