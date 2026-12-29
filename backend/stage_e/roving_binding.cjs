"use strict";

// Bind only named, flat groups of native buttons. Keep the original Tab order,
// native activation, click handler and render conditions intact.
module.exports = function roving(ts, sf, checker, emit) {
  const K = ts.SyntaxKind, text = sf.text;
  const marker = "data-arrow-opener";
  if (sf.parseDiagnostics.length || sf.bindDiagnostics?.length || text.toLowerCase().includes(marker)) return;
  const id = n => n && ts.isIdentifier(n) ? n.text : "";
  const head = n => ts.isJsxElement(n) ? n.openingElement : n;
  const tag = n => id(head(n).tagName);
  const props = n => head(n).attributes.properties;
  const attr = (n,key) => props(n).find(a => id(a.name) === key);
  const start = n => n.getStart(sf);
  function bare(n) {
    while (n && (ts.isParenthesizedExpression(n) || ts.isAsExpression(n) || ts.isSatisfiesExpression(n)))
      n = n.expression;
    return n;
  }
  function value(n,key) {
    const v = attr(n,key)?.initializer;
    return v && ts.isJsxExpression(v) ? bare(v.expression) : v;
  }
  function literal(n,key) {
    const v = value(n,key);
    return v && ts.isStringLiteralLike(v) ? v.text : "";
  }
  function path(n) {
    return !!id(n) || !!n && ts.isPropertyAccessExpression(n) && !n.questionDotToken && path(n.expression);
  }
  function condition(n) {
    return path(n) || !!n && ts.isBinaryExpression(n) && n.operatorToken.kind === K.EqualsEqualsEqualsToken &&
      path(n.left) && (ts.isStringLiteralLike(n.right) || ts.isNumericLiteral(n.right));
  }
  function safe(n) {
    const keys = props(n).map(a => id(a.name));
    return new Set(keys).size === keys.length && !keys.some(k => !k ||
      /^(?:onKey.*|onFocus.*|onBlur.*|contentEditable|dangerouslySetInnerHTML|autoFocus|tabIndex|aria-activedescendant|aria-keyshortcuts|accessKey|form)$/i.test(k));
  }
  function button(n) {
    if (!n || !ts.isJsxElement(n) || tag(n) !== "button" || !safe(n) ||
        literal(n,"type") !== "button" || attr(n,"aria-expanded") ||
        (attr(n,"role") && literal(n,"role") !== "menuitem")) return false;
    const action = value(n,"onClick");
    if (!action || !(path(action) || ts.isArrowFunction(action) || ts.isFunctionExpression(action))) return false;
    // Moving focus must never enter an embedded editor or trigger another action.
    function conflict(child) {
      if (ts.isJsxElement(child) || ts.isJsxSelfClosingElement(child)) {
        if (!/^(span|strong|em|b|i|small|svg|path|circle|line|polyline|polygon|rect|g|title|use)$/.test(tag(child)) ||
            !safe(child) || attr(child,"onClick")) return true;
      }
      return ts.forEachChild(child,conflict);
    }
    return !n.children.some(conflict) && (attr(n,"aria-label") || attr(n,"aria-labelledby") ||
      n.children.some(c => ts.isJsxText(c) ? c.text.trim() : !ts.isJsxExpression(c) || c.expression));
  }
  function mapped(n) {
    if (!n || !ts.isCallExpression(n) || n.arguments.length !== 1 ||
        !ts.isPropertyAccessExpression(n.expression) || id(n.expression.name) !== "map") return false;
    const list = bare(n.expression.expression), callback = bare(n.arguments[0]);
    if (!(path(list) || (ts.isArrayLiteralExpression(list) && list.elements.length >= 2)) ||
        !ts.isArrowFunction(callback) || callback.modifiers?.length) return false;
    return button(bare(callback.body));
  }
  function items(group) {
    let count = 0, loop = false;
    for (const child of group.children) {
      if (ts.isJsxText(child) && !child.text.trim()) continue;
      if (ts.isJsxSelfClosingElement(child) && /^(div|span)$/.test(tag(child)) && safe(child) &&
          props(child).every(a => /^(className|aria-hidden)$/.test(id(a.name)))) continue;
      if (ts.isJsxExpression(child)) {
        if (!child.expression) continue;
        if (loop || !mapped(bare(child.expression))) return false;
        loop = true;
      } else if (button(child)) count++;
      else return false;
    }
    // Do not include separate close/utility buttons in a repeated set.
    return loop ? count === 0 : count >= 2;
  }

  // Both focus entry and subsequent moves use the currently rendered controls.
  // No selector, source expression or handler comes from the model.
  function binding(group, opener) {
    const indent = text.slice(text.lastIndexOf("\n",start(group)-1)+1,start(group)).match(/^[ \t]*/)[0] + "  ";
    const choices = [
      '  const items = Array.from(group.querySelectorAll("button")).filter(button =>',
      '    button.parentElement === group && button.type === "button" && !button.matches(":disabled") &&',
      '    !button.closest(\'[hidden], [inert], [contenteditable], [aria-hidden="true"], [aria-disabled="true"]\') &&',
      '    button.checkVisibility?.({checkOpacity: true, checkVisibilityCSS: true}));',
    ];
    const entry = opener ? [
      'ref={group => {',
      '  if (!group || group.hasAttribute("data-arrow-opener-seen")) return;',
      '  group.setAttribute("data-arrow-opener-seen", "");',
      '  const opener = group.ownerDocument.activeElement;',
      '  if (!opener?.matches(\'button[data-arrow-opener][aria-expanded="true"]:focus-visible\') ||',
      '      opener.parentElement !== group.parentElement) return;',
      ...choices,
      '  items[0]?.focus();',
      '}}',
    ] : [];
    // Let the browser and the existing close handler run first. Restore the
    // opener only when unmounting left focus on the document body.
    const restore = opener ? [
      '  if (event.key === "Escape" || event.key === "Enter") {',
      '    const triggers = group.parentElement?.querySelectorAll(":scope > button[data-arrow-opener]");',
      '    const trigger = triggers?.length === 1 && triggers[0];',
      '    group.ownerDocument.defaultView?.requestAnimationFrame(() => {',
      '      if (!group.isConnected && group.ownerDocument.activeElement === group.ownerDocument.body &&',
      '          trigger instanceof HTMLButtonElement && trigger.isConnected) trigger.focus();',
      '    });',
      '    return;',
      '  }',
    ] : [];
    return [...entry,
      'onKeyDown={event => {',
      '  if (event.defaultPrevented || event.nativeEvent.isComposing || event.nativeEvent.keyCode === 229 ||',
      '      event.altKey || event.ctrlKey || event.metaKey || event.shiftKey) return;',
      '  const group = event.currentTarget;',
      '  const active = group.ownerDocument.activeElement;',
      '  if (event.target !== active || active?.parentElement !== group) return;',
      ...restore,
      '  if (event.key !== "ArrowLeft" && event.key !== "ArrowRight") return;',
      ...choices,
      '  const index = items.findIndex(button => button === active);',
      '  if (index < 0 || items.length < 2) return;',
      '  event.preventDefault();',
      '  const step = event.key === "ArrowRight" ? 1 : -1;',
      '  items[(index + step + items.length) % items.length]?.focus();',
      '}}',
    ].join((text.includes("\r\n") ? "\r\n" : "\n") + indent);
  }
  function edit(n, addition) {
    const open = head(n), old = open.getText(sf), offset = open.tagName.end - start(open);
    const updated = old.slice(0,offset) + " " + addition + old.slice(offset);
    if (updated.length > 3000 || text.indexOf(old) !== start(open) || text.lastIndexOf(old) !== start(open)) return;
    return {old,new:updated};
  }
  function inspect(fn, component) {
    if (!fn.body || !/^[A-Z][$\w]*$/.test(component)) return;
    let root = fn.body;
    if (ts.isBlock(root)) {
      const last = root.statements.at(-1);
      if (!last || !ts.isReturnStatement(last)) return;
      root = last.expression;
    }
    const groups = [], triggers = [];
    // Follow JSX render paths only, ignoring props, callbacks and unknown wrappers.
    function visit(n, parent, guard) {
      n = bare(n);
      if (!n) return;
      if (ts.isConditionalExpression(n)) {
        visit(n.whenTrue,parent,bare(n.condition));
        visit(n.whenFalse,parent,null);
      } else if (ts.isBinaryExpression(n) && n.operatorToken.kind === K.AmpersandAmpersandToken) {
        if (bare(n.left).kind !== K.FalseKeyword) visit(n.right,parent,bare(n.left));
      } else if (ts.isJsxExpression(n)) visit(n.expression,parent,guard);
      else if (ts.isJsxFragment(n)) n.children.forEach(child => visit(child,parent,guard));
      else if (ts.isJsxElement(n) && safe(n)) {
        if (tag(n) === "button" && literal(n,"type") === "button" && value(n,"onClick") && attr(n,"aria-expanded"))
          triggers.push({parent,node:n});
        if (!/^(div|section|nav|aside|main|header|footer|article|dialog|menu)$/.test(tag(n)) ||
            attr(n,"hidden") || attr(n,"inert") || attr(n,"aria-hidden") || attr(n,"onClick")) return;
        const role = attr(n,"role") ? literal(n,"role") : tag(n) === "nav" ? "navigation" : tag(n);
        if (/^(menu|menubar|toolbar|dialog|navigation)$/.test(role)) {
          const label = literal(n,"aria-label").trim().replace(/\s+/gu," ");
          if (label && label.length <= 80 && !/[\p{C}]|&[#\w]+;/u.test(label) &&
              !attr(n,"aria-labelledby") && !attr(n,"ref") && items(n) &&
              !checker.resolveName("Array",n,ts.SymbolFlags.Value | ts.SymbolFlags.Alias,false))
            groups.push({group:n,parent,guard,label,role});
        }
        n.children.forEach(child => visit(child,n,null));
      }
    }
    visit(root,null,null);
    for (const {group,parent,guard,label,role} of groups) {
      // Only transfer focus on keyboard opening if the sibling disclosure
      // exposes the same simple condition as the branch rendering this popup.
      const linked = !/^(dialog|menu)$/.test(role) || !condition(guard) ? [] :
        triggers.filter(t => t.parent === parent && value(t.node,"aria-expanded")?.getText(sf) === guard.getText(sf));
      if (linked.length > 1) continue;
      const opener = linked[0]?.node;
      if (opener && checker.resolveName("HTMLButtonElement",group,ts.SymbolFlags.Value | ts.SymbolFlags.Alias,false)) continue;
      if (opener && attr(opener,"aria-controls") &&
          (!literal(group,"id") || literal(opener,"aria-controls") !== literal(group,"id"))) continue;
      const edits = [edit(group,binding(group,opener))];
      if (opener) edits.push(edit(opener,marker+'=""'));
      if (edits.every(Boolean)) emit({kind:"roving",label,component,
        first:sf.getLineAndCharacterOfPosition(start(group)).line+1,edits});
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
