"use strict";

// An opt-in change to one proven preference lifecycle. No resolution outside
// the supplied syntax trees, and no user wording or option captions in code.
module.exports = function appearance(ts, units) {
  const one = xs => xs?.length === 1 ? xs[0] : undefined;
  const K = ts.SyntaxKind, auto = "followsSystemColorScheme";
  const media = 'window.matchMedia("(prefers-color-scheme: dark)")';
  const available = 'typeof window !== "undefined" && typeof window.matchMedia === "function"';
  if (!units.length || units.some(u => u.errors.length || u.sf.parseDiagnostics.length ||
      /\r(?!\n)|[\u2028\u2029]|prefers-color-scheme|followsSystemColorScheme/.test(u.sf.text))) return [];
  const files = new Map(units.map(u => [u.sf,u]));
  const id = n => n && ts.isIdentifier(n) && /^[$a-zA-Z_][$\w]*$/.test(n.text) && n.text === n.getText() ? n.text : "";
  const str = n => n && ts.isStringLiteralLike(n) ? n.text : "";
  const member = n => n && ts.isPropertyAccessExpression(n) && !n.questionDotToken && id(n.name);
  const call = n => n && ts.isCallExpression(n) && !n.questionDotToken;
  function bare(n) {
    while (n && (ts.isParenthesizedExpression(n) || ts.isAsExpression(n))) n = n.expression;
    return n;
  }
  function find(n, check) {
    const rows = [];
    function visit(x) {
      if (check(x)) rows.push(x);
      ts.forEachChild(x, visit);
    }
    if (n) visit(n);
    return rows;
  }
  function symbol(n, name = id(n)) {
    return files.get(n.getSourceFile()).checker.resolveName(name, n, ts.SymbolFlags.Value | ts.SymbolFlags.Alias, false);
  }
  const decl = n => id(n) && one(symbol(n)?.declarations);
  function local(n) {
    const d = decl(n);
    if (d && ts.isVariableDeclaration(d) && d.parent.flags & ts.NodeFlags.Const) return d;
  }
  function imported(n) {
    const d = decl(n);
    if (!d || !ts.isImportSpecifier(d) || ts.isTypeOnlyImportDeclaration(d)) return;
    const path = str(d.parent.parent.parent.moduleSpecifier);
    const links = files.get(n.getSourceFile()).links;
    return {name:id(d.propertyName || d.name), path, unit:links && Object.hasOwn(links,path) && units[links[path]]};
  }
  function definition(n) {
    const d = decl(n);
    if (d && ts.isFunctionDeclaration(d) && ts.isSourceFile(d.parent)) return d;
    const imp = imported(n);
    if (imp?.unit) return one(imp.unit.sf.statements.filter(s => ts.isFunctionDeclaration(s) &&
      id(s.name) === imp.name && s.modifiers?.some(m=>m.kind === K.ExportKeyword)));
  }
  const react = (n,name) => {
    const spec = imported(n);
    return spec?.path === "react" && spec.name === name;
  };
  const prop = (n,key) => member(n) === key ? n.expression : undefined;
  const result = fn => {
    const s = fn?.body?.statements?.at(-1);
    return s && ts.isReturnStatement(s) && bare(s.expression);
  };
  const attr = (head,key) => {
    const v = one(head.attributes.properties.filter(p=>p.name?.text === key))?.initializer;
    return v && ts.isJsxExpression(v) && bare(v.expression);
  };
  const impure = fn => !fn?.body || fn.asteriskToken || fn.modifiers?.some(m=>m.kind === K.AsyncKeyword);
  const rawNames = ["window","localStorage","JSON","Object","Set","undefined"];
  const line = n => n.getSourceFile().getLineAndCharacterOfPosition(n.getStart()).line + 1;

  // A single JSX parent supplies both state and dispatch via a hook result
  // (possibly spread into a plain object) and renders that state as data-theme.
  function provider(fn, group, key) {
    const [model,state,...rest] = group.state.split(".");
    const [root,setter,...tail] = group.setter.split(".");
    if (!setter || !state || rest.length || tail.length || root !== model) return;
    const param = one(fn.parameters)?.name;
    const binding = param && ts.isObjectBindingPattern(param) && one(param.elements.filter(e=>id(e.name)===model));
    if (!binding || binding.initializer || binding.dotDotDotToken) return;
    const input = id(binding.propertyName || binding.name);
    const sites = units.flatMap(u => find(u.sf,n => ts.isJsxSelfClosingElement(n) && definition(n.tagName) === fn));
    const site = one(sites);
    if (!site || site.attributes.properties.some(ts.isJsxSpreadAttribute)) return;
    let origin = local(attr(site,input));
    if (!origin?.initializer) return;
    if (ts.isObjectLiteralExpression(origin.initializer)) {
      const [spread,...others] = origin.initializer.properties;
      if (!spread || !ts.isSpreadAssignment(spread) || others.some(p => !id(p.name) || [state,setter].includes(id(p.name)))) return;
      origin = local(spread.expression);
    }
    if (!call(origin?.initializer)) return;
    const hook = definition(origin.initializer.expression);
    const parent = ts.findAncestor(site,ts.isFunctionLike);
    if (impure(hook) || !/^use[A-Z]/.test(id(hook.name)) || !parent || origin.parent.parent.parent !== parent.body) return;
    const data = ts.findAncestor(site,n => ts.isJsxElement(n) &&
      local(prop(prop(attr(n.openingElement,"data-theme"),key),state)) === origin);
    if (!data) return;
    const returned = result(hook);
    if (!returned || !ts.isObjectLiteralExpression(returned) || returned.properties.some(ts.isSpreadAssignment)) return;
    function slot(name) {
      const p = one(returned.properties.filter(p=>id(p.name)===name));
      return p && decl(p.initializer || p.name);
    }
    const read = slot(state), write = slot(setter);
    if (!read || !write || !ts.isBindingElement(read) || !ts.isArrayBindingPattern(read.parent) ||
        read.parent.elements[0] !== read || read.parent.elements[1] !== write || !id(read.name) || !id(write.name)) return;
    const pair = read.parent.parent;
    if (!ts.isVariableDeclaration(pair) || pair.parent.parent.parent !== hook.body ||
        !call(pair.initializer) || !react(pair.initializer.expression,"useState")) return;
    const init = one(pair.initializer.arguments);
    if (!init || !ts.isArrowFunction(init) || init.parameters.length || !call(init.body) || init.body.arguments.length) return;
    const effect = one(hook.body.statements.filter(s => {
      if (!ts.isExpressionStatement(s) || !call(s.expression) || !react(s.expression.expression,"useEffect")) return false;
      const [cb,deps] = s.expression.arguments;
      return cb && ts.isArrowFunction(cb) && deps && ts.isArrayLiteralExpression(deps) && decl(one(deps.elements)) === read;
    }))?.expression;
    const save = one(effect?.arguments[0].body.statements)?.expression;
    if (!call(save) || decl(one(save.arguments)) !== read) return;
    const updates = find(fn.body, n => member(n)===setter && decl(n.expression)===binding);
    return {pair,updates,load:definition(init.body.expression),save:definition(save.expression),effect:id(effect.expression)};
  }

  // Track JSON.parse through a typed local alias. Only mark a choice as
  // explicit at the existing successful whitelist assignment.
  function persistence(load, save, key, choices) {
    if (impure(load) || impure(save) || load.getSourceFile() !== save.getSourceFile() || load.parameters.length) return;
    const parameter = one(save.parameters);
    if (!id(parameter?.name)) return;
    const base = load.body.statements[0]?.declarationList?.declarations[0];
    if (!id(base?.name) || !call(base.initializer) || base.initializer.arguments.length) return;
    const defaults = result(definition(base.initializer.expression));
    if (!defaults || !ts.isObjectLiteralExpression(defaults) || defaults.properties.some(ts.isSpreadAssignment) ||
        !choices.includes(str(one(defaults.properties.filter(p=>id(p.name)===key))?.initializer))) return;
    const method = (n,obj,k) => call(n) && id(prop(n.expression,k))===obj;
    const get = one(find(load.body,n=>method(n,"localStorage","getItem")));
    const set = one(find(save.body,n=>method(n,"localStorage","setItem")));
    if (!get || !set || set.arguments.length!==2 || !ts.isVariableDeclaration(get.parent)) return;
    const token = local(one(get.arguments)), encode = set.arguments[1];
    if (!str(token?.initializer) || local(set.arguments[0]) !== token || !method(encode,"JSON","stringify") ||
        decl(one(encode.arguments)) !== parameter) return;
    const parse = one(find(load.body,n=>method(n,"JSON","parse")));
    if (!parse || !ts.isVariableDeclaration(parse.parent) || local(one(parse.arguments)) !== get.parent) return;
    const assignment = one(find(load.body,n=>ts.isBinaryExpression(n) && n.operatorToken.kind===K.EqualsToken &&
      local(prop(n.left,key))===base));
    const guard = assignment?.parent.parent.parent;
    if (!guard || !ts.isIfStatement(guard) || !ts.isBlock(guard.thenStatement) ||
        one(guard.thenStatement.statements)!==assignment.parent || guard.elseStatement) return;
    const input = local(prop(bare(assignment.right),key));
    if (!input || input!==parse.parent && local(bare(input.initializer))!==parse.parent) return;
    const condition = guard.expression;
    const test = ts.isBinaryExpression(condition) && condition.operatorToken.kind===K.AmpersandAmpersandToken ?
      condition.right : condition;
    if (!call(test) || local(prop(bare(one(test.arguments)),key))!==input) return;
    const allowed = local(prop(test.expression,"has"))?.initializer;
    if (!allowed || !ts.isNewExpression(allowed) || id(allowed.expression)!=="Set") return;
    const values = one(allowed.arguments);
    if (!values || !ts.isArrayLiteralExpression(values) || values.elements.length!==choices.length ||
        !choices.every(c=>values.elements.some(v=>str(v)===c))) return;
    if (find(load.body,ts.isReturnStatement).some(s=>local(s.expression)!==base) ||
        [base,assignment,encode].some(n=>rawNames.some(name=>symbol(n,name)?.declarations?.length))) return;
    return {base,assignment,encode,param:id(parameter.name),factory:definition(base.initializer.expression)};
  }

  // Preserve the original full lines. Edits are short, unique and reversible.
  function change(node, replace) {
    const sf = node.getSourceFile(), text = sf.text;
    const start = text.lastIndexOf("\n",node.getStart()-1)+1, end = text.indexOf("\n",node.end);
    const old = text.slice(start,end<0 ? text.length : end+1);
    if (old.length>3000 || text.indexOf(old)!==text.lastIndexOf(old)) return;
    const indent = old.slice(0,node.getStart()-start);
    const replacement = replace(node.getText(),indent);
    if (replacement.includes("\n") && !/^[ \t]*$/.test(indent)) return;
    const next = indent+replacement.replace(/\n/g,text.includes("\r\n") ? "\r\n" : "\n")+text.slice(node.end,start+old.length);
    if (next.length>3000 || node.getText().includes("\n")) return;
    return {index:units.indexOf(files.get(sf)),old,new:next};
  }

  function edits(source, store, field, key) {
    const {pair,effect} = source;
    const {base,assignment,encode,param} = store;
    const state = id(pair.name.elements[0].name), setter = id(pair.name.elements[1].name);
    if (["current","media","applyScheme","nextScheme","window","undefined"].includes(setter) ||
        symbol(pair,"window") || symbol(pair,auto) || symbol(base,auto)) return;
    const follow = v => `"${auto}" in ${v} && ${v}.${auto} === true`;
    const changes = [
      change(base.parent.parent,(old,pad)=>[old,
        `Object.assign(${id(base.name)}, { ${auto}: true });`,
        `if (${available}) ${id(base.name)}.${key} = ${media}.matches ? "dark" : "light";`,
      ].join("\n"+pad)),
      change(assignment.parent,(old,pad)=>old+"\n"+pad+`Object.assign(${id(base.name)}, { ${auto}: false });`),
      change(encode,()=>`JSON.stringify({ ...${param}, ${auto}: undefined, ${key}: ${follow(param)} ? undefined : ${param}.${key} })`),
      change(field,old=>old+`, ${auto}: false`),
      change(pair.parent.parent,(old,pad)=>[old,
        `const ${auto} = ${follow(state)};`,
        `${effect}(() => {`,
        `  if (!${auto} || !(${available})) return;`,
        `  const media = ${media};`,
        "  const applyScheme = () => {",
        '    const nextScheme = media.matches ? "dark" : "light";',
        `    ${setter}(current => ${follow("current")} && current.${key} !== nextScheme`,
        `      ? { ...current, ${key}: nextScheme } : current);`,
        "  };",
        '  media.addEventListener?.("change", applyScheme);',
        "  applyScheme();",
        '  return () => media.removeEventListener?.("change", applyScheme);',
        `}, [${auto}]);`,
      ].join("\n"+pad)),
    ];
    // Account for every dispatch through the same prop. Only an explicit
    // full reset using the loader's own factory restores automatic mode.
    const click = ts.findAncestor(field,ts.isCallExpression);
    if (!source.updates.includes(click.expression)) return;
    for (const ref of source.updates) {
      if (ref===click.expression) continue;
      if (!call(ref.parent) || ref.parent.expression!==ref) return;
      const arg = one(ref.parent.arguments);
      if (call(arg) && !arg.arguments.length && definition(arg.expression)===store.factory) {
        const event = ts.findAncestor(arg,ts.isJsxAttribute);
        if (changes.length>=6 || symbol(arg,"Object") || symbol(arg,"window") ||
            id(event?.name)!=="onClick" || id(event.parent.parent.tagName)!=="button") return;
        changes.push(change(arg,old=>`Object.assign(${old}, { ${auto}: true }, ${available} ? { ${key}: ${media}.matches ? "dark" : "light" } : {})`));
        continue;
      }
      if (!arg || !ts.isArrowFunction(arg) || !ts.isObjectLiteralExpression(bare(arg.body))) return;
      const [spread,...props] = bare(arg.body).properties;
      const prev = one(arg.parameters);
      if (!spread || !prev || !ts.isSpreadAssignment(spread) || decl(spread.expression)!==prev ||
          props.some(p=>!id(p.name) || id(p.name)===key)) return;
    }
    return changes.every(Boolean) && new Set(changes.map(c=>c.index+":"+c.old)).size === changes.length && changes;
  }

  // choice_state already verifies visible, literal labels, highlighted
  // selection, functional updates and the map callback's lexical bindings.
  const facts = require("./choice_state.cjs")(ts, i=>units[i], units.map((_,i)=>[i]));
  const titles = facts.flatMap(f=>f.titles);
  if (titles.length>64) return [];
  const candidates = [];
  for (const [index,unit] of units.entries()) {
    const sf = unit.sf;
    for (const group of facts[index].groups) {
      const {component,first,label,options} = group;
      const button = one(find(sf,n=>ts.isJsxElement(n) && id(n.openingElement.tagName)==="button" &&
        line(n)===first && [...sf.text.slice(sf.getLineStarts()[first-1],n.getStart())].length+1===group.column));
      const map = button && ts.findAncestor(button,ts.isCallExpression);
      if (!map || member(map.expression)!=="map") continue;
      let list = bare(map.expression.expression);
      if (id(list)) list = bare(local(list)?.initializer);
      if (!list || !ts.isArrayLiteralExpression(list)) continue;
      const choices = list.elements.map(e=>str(ts.isArrayLiteralExpression(e) ? e.elements[0] : e));
      if (!choices.includes("light") || !choices.includes("dark")) continue;
      const fn = ts.findAncestor(map,ts.isFunctionDeclaration);
      const click = attr(button.openingElement,"onClick");
      const callback = bare(click.body).arguments[0];
      if (!fn || !ts.isArrowFunction(callback) || id(fn.name)!==component) continue;
      const field = bare(callback.body).properties[1], key = id(field.name);
      if (!key || !/^[$_a-zA-Z][$\w]*$/.test(component) ||
          titles.filter(t=>t===label).length!==1) return [];
      const source = provider(fn,group,key);
      if (!source) continue;
      const store = persistence(source.load,source.save,key,choices);
      if (!store) continue;
      const changes = edits(source,store,field,key);
      if (changes) candidates.push({index,kind:"appearance",component,first,label,context:options.join(" "),edits:changes});
    }
  }
  return candidates.length===1 ? candidates : [];
};
