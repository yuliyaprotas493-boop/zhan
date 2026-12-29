"use strict";

// Source ranges only. Scope and bindings come from the supplied compilation unit.
module.exports = function context(ts, inspect, units) {
  const output = [];
  const id = n => n && ts.isIdentifier(n) ? n.text : "";
  const jsx = n => ts.isJsxElement(n) || ts.isJsxSelfClosingElement(n);
  const head = n => ts.isJsxElement(n) ? n.openingElement : n;
  const attr = (n,k) => head(n).attributes.properties.find(a=>id(a.name)===k)?.initializer;
  const literal = n => n && ts.isStringLiteralLike(n) ? n.text : "";
  const method = n => ts.isCallExpression(n) && (id(n.expression.name) || id(n.expression));
  const norm = s => s.replace(/\s+/gu," ").trim();
  function hidden(n) {
    const tag=id(head(n).tagName);
    return !tag || /^(script|style|template|noscript)$/.test(tag) || literal(attr(n,"type"))==="hidden" ||
      head(n).attributes.properties.some(a=>{
        if (!ts.isJsxAttribute(a)) return true;
        const k=id(a.name), value=a.initializer?.getText() || "";
        if (["inert","hidden","aria-hidden"].includes(k)) return !/^(\{false\}|["']false["'])$/.test(value);
        if (k==="className") return /\b(hidden|invisible|sr-only|opacity-0|d-none)\b/i.test(value);
        if (k==="style") return !/^\{\{/.test(value) || /display|visibility|opacity|\.\.\./i.test(value);
        return false;
      });
  }
  function walk(n, visit) {
    if (visit(n)!==false) ts.forEachChild(n,child=>walk(child,visit));
  }
  for (const [index,[ext,text]] of units.entries()) {
    const {sf,errors,checker}=inspect(ext,text);
    if (errors.length) continue;
    const line=pos=>sf.getLineAndCharacterOfPosition(pos).line+1;
    const span=n=>({first:line(n.getStart(sf)),last:line(n.end-1)});
    const banned=[];
    walk(sf,n=>{if(jsx(n) && hidden(n)){banned.push(span(n));return false;}});
    const valid=n=>{
      const {first,last}=span(n);
      return last-first<20 && n.end-n.getStart(sf)<2200 && !banned.some(x=>first<=x.last && x.first<=last);
    };
    const decl=n=>checker.getSymbolAtLocation(n)?.valueDeclaration;
    function caption(n) {
      if (ts.isJsxText(n)) return n.text;
      if (ts.isJsxExpression(n)) return n.expression ? caption(n.expression) : "";
      if (ts.isJsxElement(n)) return n.children.map(caption).join("");
      if (id(n)) {
        const d=decl(n);
        return d && ts.isVariableDeclaration(d) && d.parent.flags & ts.NodeFlags.Const ? literal(d.initializer) : "";
      }
      return literal(n);
    }
    function owner(component,fn) {
      if (!/^[A-Z]/.test(component) || !fn || !ts.isFunctionLike(fn) || !fn.body) return;
      const block=fn.body, sites=[], facts=[], symbols=new Map();
      const statements=ts.isBlock(block) ? block.statements : [];
      function register(n,kind,evidence) {
        if (!valid(n)) return;
        const i=facts.length;
        facts.push({...span(n),kind,evidence:norm(evidence).slice(0,120),refs:[]});
        return i;
      }
      for (const s of statements) {
        if (ts.isFunctionDeclaration(s) && s.body && id(s.name)) {
          symbols.set(s,register(s,"handler",id(s.name)));
        }
        if (!ts.isVariableStatement(s) || s.declarationList.declarations.length!==1) continue;
        const d=s.declarationList.declarations[0], x=d.initializer;
        if (!x) continue;
        const hook=/^use(State|Reducer|Ref)$/.test(method(x));
        const handler=ts.isFunctionLike(x) || method(x)==="useCallback";
        const i=register(s,hook?"state":handler?"handler":"declaration",d.name.getText(sf));
        if (id(d.name)) symbols.set(d,i);
        else for (const b of d.name.elements) if (id(b.name)) symbols.set(b,i);
      }
      function refs(n,i) {
        if (i===undefined) return;
        const links=new Set();
        function record(x) {
          if (!ts.isIdentifier(x)) return;
          const target=symbols.get(decl(x));
          if (target!==undefined && target!==i) links.add(target);
        }
        walk(n,record);
        // Include the direct display condition without traversing another branch.
        for (let child=n; child.parent; child=child.parent) {
          const p=child.parent;
          if (ts.isParenthesizedExpression(p)) continue;
          if (ts.isBinaryExpression(p) && p.right===child && p.operatorToken.kind===ts.SyntaxKind.AmpersandAmpersandToken)
            walk(p.left,record);
          else if (ts.isConditionalExpression(p)) walk(p.condition,record);
          else break;
        }
        facts[i].refs=[...links].slice(0,12);
      }
      for (const [d,i] of symbols) if (i!==undefined && !facts[i].refs.length)
        refs(ts.isBindingElement(d) ? d.parent.parent : d,i);

      function visit(n,parent) {
        if (!n) return;
        if (ts.isParenthesizedExpression(n) || ts.isJsxExpression(n)) return visit(n.expression,parent);
        if (ts.isConditionalExpression(n)) {
          visit(n.whenTrue,n.whenTrue);
          visit(n.whenFalse,n.whenFalse);
        } else if (ts.isBinaryExpression(n) && n.operatorToken.kind===ts.SyntaxKind.AmpersandAmpersandToken) {
          visit(n.right,parent);
        } else if (ts.isJsxFragment(n)) {
          n.children.forEach(child=>visit(child,n));
        } else if (method(n)==="map" && ts.isPropertyAccessExpression(n.expression)) {
          const where=ts.isJsxExpression(n.parent)?n.parent:n;
          const i=register(where,"list",n.expression.expression.getText(sf)+".map");
          if (i!==undefined) {
            refs(n,i);
            sites.push({n,parent,i});
          }
          const cb=n.arguments[0];
          if (cb && ts.isArrowFunction(cb)) returns(cb.body,n);
        } else if (jsx(n) && !hidden(n)) {
          const tag=id(head(n).tagName);
          const action=["a","button"].includes(tag) || ["button","link"].includes(literal(attr(n,"role")));
          const field=["input","select","textarea"].includes(tag);
          const direct=n.children?.some(x=>ts.isJsxText(x) && x.text.trim());
          const labels=[attr(n,"aria-label"),attr(n,"placeholder"),attr(n,"title"),
                        field?attr(n,"value"):action||direct?n:null]
            .filter(Boolean).map(x=>norm(caption(x))).filter(s=>s && s.length<=120);
          if (field || action || labels.length) {
            const i=register(n,field||action?"control":"element",labels[0] || tag);
            if (i!==undefined) {
              refs(n,i);
              facts[i].labels=[...new Set(labels)];
              sites.push({n,parent,i});
            }
          }
          if (n.children) n.children.forEach(child=>visit(child,n));
        }
      }
      function returns(body,parent) {
        if (!ts.isBlock(body)) return visit(body,parent);
        for (const s of body.statements) if (ts.isReturnStatement(s)) visit(s.expression,s);
      }
      returns(block,fn);
      if (sites.length>256) return;
      for (const {n,parent,i} of sites) {
        if (!facts[i].labels?.length) continue;
        const related=[];
        for (const peer of sites) {
          if (peer.i===i || facts[peer.i].kind==="element") continue;
          const list=facts[peer.i].kind==="list";
          const wrapper=p=>jsx(p) && /^(div|nav|ul|ol|header|fieldset)$/.test(id(head(p).tagName));
          const adjacent=peer.parent===parent || peer.parent.parent===parent && wrapper(peer.parent) ||
            list && facts[i].kind==="element" && wrapper(parent) && parent.parent===peer.parent;
          const enclosing=peer.n.pos<=n.pos && peer.n.end>=n.end;
          if (!adjacent && !enclosing) continue;
          const a=facts[i], b=facts[peer.i], distance=Math.max(0,a.first-b.last,b.first-a.last);
          if (distance>6 || (a.kind==="element" && b.last<a.first)) continue;
          if (sites.some(s=>s.parent===parent && s.i!==i && s.i!==peer.i &&
              facts[s.i].kind==="element" && s.n.pos>=Math.min(n.end,peer.n.end) &&
              s.n.end<=Math.max(n.pos,peer.n.pos))) continue;
          related.push({i:peer.i,rank:distance+(list?0:2)});
        }
        facts[i].peers=related.sort((a,b)=>a.rank-b.rank).slice(0,6).map(x=>x.i);
      }
      if (sites.length) output.push({index,component,facts});
    }
    for (const s of sf.statements) {
      if (ts.isFunctionDeclaration(s)) owner(id(s.name),s);
      if (ts.isVariableStatement(s)) for (const d of s.declarationList.declarations)
        owner(id(d.name),d.initializer);
    }
  }
  return output;
};
