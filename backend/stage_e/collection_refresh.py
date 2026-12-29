"""Bind a reused collection's read lifecycle to the view that consumes it.

Only a visible source hook with its own read-only loader and stale-response
protection can be reused. Unknown hooks never acquire polling behavior.
"""
from pathlib import PurePosixPath
import re

from .local_author import _require

_ID = r"[A-Za-z_$][\w$]*"


def _reader(source, files, paths, state, hook, field):
    # Resolve the actual relative import in the allowlist, never the filesystem.
    imports = re.findall(rf'import\s*\{{\s*{re.escape(hook)}\s*\}}\s*from\s*["\'](\./[\w-]+)["\']',source)
    if len(imports)!=1:
        return
    path = str(PurePosixPath(paths[state]).parent / imports[0])
    refs = [files[path+ext] for ext in (".ts",".tsx") if path+ext in files]
    if len(refs)!=1:
        return
    signature = rf"export function {re.escape(hook)}\(({_ID}):[^,]+,\s*{_ID}:[^,]+,\s*({_ID}):\s*boolean\)\s*\{{"
    definition = re.search(signature,refs[0])
    if not definition:
        return
    block = refs[0][definition.end():].split("\n}",1)[0]
    client, visible = map(re.escape,definition.groups())
    loader = re.search(rf"const ({_ID}) = useCallback\(\(\) => \{{(.+?)\}}, \[{client}, {visible}\]\);",block,re.S)
    returned = re.search(r"return \{([^{}]+)\};",block)
    if not loader or not returned:
        return
    exposed = {s.strip() for s in returned[1].split(",")}
    if not {loader[1],field}<=exposed or not re.search(rf"const \[{re.escape(field)},\s*{_ID}\] = useState",block):
        return
    body = loader[2]
    if (re.findall(rf"\b{client}\.({_ID})\s*\(",block)!=["list"]
            or f"if (!{definition[1]} || !{definition[2]}) return;" not in body
            or ".catch(" not in body or ".current" not in body or "([])" not in body
            or "setInterval" in block or "setTimeout" in block or ".subscribe(" in block):
        return
    return loader[1]


def attach(paths,files,row,tags,anchors,visible,form):
    """Produce edits at two existing authorized anchors and show both to the engineer."""
    state, idx = anchors[tags[0]]
    consumer = files[paths[row.file]].splitlines()
    prior = "\n".join(consumer[max(0,row.first-36):row.first-1])
    view = re.findall(rf'\{{({_ID})\.({_ID}) === "([-\w]+)" \? \(',prior)
    if len(view)!=1:
        return
    prefix,mode,active = view[0]
    source = files[paths[state]]
    owner, field = form["collection"].split(".")
    guard = form["guard"]
    if not form["options"]["open"][0].startswith(prefix+".") or not re.search(
            r'import \{[^}]*\buseEffect\b[^}]*\} from ["\x27]react["\x27]',source):
        return
    pattern = re.compile(rf'const {re.escape(owner)} = (use[A-Z]\w*)\({re.escape(guard)}, [\w$?.]+, '
                         rf'({re.escape(mode)} === "[\w-]+" && \([\w$".= |]+\))\);')
    found = [(tag,m) for tag,(i,n) in anchors.items() if i==state and n<idx
             and (m:=pattern.fullmatch(visible[i,n].strip()))]
    memo = [(tag,n) for tag,(i,n) in anchors.items() if i==state and 0<idx-n<=15
            and re.fullmatch(rf"const {_ID} = useMemo\(\(\) => \{{",visible[i,n].strip())]
    if len(found)!=1 or len(memo)!=1:
        return
    tag, declaration = found[0]
    mark, n = memo[0]
    query = re.fullmatch(rf"if \(!({_ID})\) return \[\];",visible.get((state,n+1),"").strip())
    loader = _reader(source,files,paths,state,declaration[1],field)
    if not query or not loader or f'"{active}"' in declaration[2]:
        return
    watching = f'{mode} === "{active}"'
    uses = declaration[0].replace(declaration[2],f"({declaration[2]}) || {watching}")
    indent = re.match(r"[ \t]*",visible[state,n])[0]
    refresh = owner+"."+loader
    prompt = (f"\n新页面在 {prefix}.{watching} 显示。现有只读来源 {tag}|{declaration[0]}\n"
              f"在 {mark}|{visible[state,n].strip()} 前加入 {refresh} 的复查。"
              "沿用已有权限，只有新页面打开并且查询非空时才复查，关闭即停止。"
              "refresh 选择合理的复查周期，毫秒为单位。")
    return dict(tag=tag,mark=mark,uses=uses,watching=watching,query=query[1],guard=guard,refresh=refresh,
                mode=mode,indent=indent,prompt=prompt)


def render(scope, interval):
    _require(interval in ("1500","2000","3000"))
    access, query, fn = scope["guard"], scope["query"], scope["refresh"]
    lines = ["useEffect(() => {",
             f'  if (!({scope["watching"]}) || !{access} || !{query}) return;',
             f"  const timer = window.setInterval({fn}, {interval});",
             "  return () => window.clearInterval(timer);",
             f'}}, [{scope["mode"]}, {access}, {query}, {fn}]);']
    return [dict(line=scope["tag"],action="replace",code=scope["uses"]),
            dict(line=scope["mark"],action="before",code="\n".join(scope["indent"]+s for s in lines))]
