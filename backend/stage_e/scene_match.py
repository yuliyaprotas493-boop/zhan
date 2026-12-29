"""Rank existing visible captions only. A match grants neither edits nor execution."""
from difflib import SequenceMatcher
import re
import unicodedata


_QUOTE = re.compile(r"""「([^」]+)」|『([^』]+)』|“([^”]+)”|‘([^’]+)’|"([^"]+)"|(?<![a-z])'([^']+)'(?![a-z])|`([^`]+)`""")
_CLAUSE = re.compile(r"[,。;!?\n]|而是|只(?:改|调整|要)|\bbut\b")
_EXCLUDE = re.compile(r"不要|不用|无需|别(?:动|改|调整|碰|把|去)|不是|并非|保留|保持|改成|改为|替换成|"
                      r"\b(?:not|don't|don’t|except|exclude|keep|ignore|leave|rather than|instead of|rename .+ to)\b")
_KEEP = re.compile(r"^(?:按钮|标题|文字|区域|入口|button\s+)?(?:也|都)?(?:保持不变|不变|不用改|不要改|别动|别改|unchanged\b)")
_ROLE = re.compile(r"^(?:这[个处]|的)?(?:按钮|开关|入口|标题|标签|菜单|选项|列表|区域|面板|文字|"
                   r"(?:button|heading|label|menu|tab|panel|link)\b)")
_CONTEXT = re.compile(r"^(?:这[个处])?(?:(?:列表|菜单|页面|区域|面板|页)?(?:里|下的|中的)|页的|页面|区域的|菜单的|(?:menu|panel|page)\s+(?:in|under|with)\b)")
_WORD = re.compile(r"[a-z0-9_]")


def _norm(s):
    s = unicodedata.normalize("NFKC",s).casefold()
    # Keep word boundaries in Latin phrases, tolerate spacing around Han text.
    return re.sub(r"(?<=[\u3400-\u9fff]) +| +(?=[\u3400-\u9fff])", "", " ".join(s.split()))


def _literal(part):
    left = r"(?<![a-z0-9_])" if _WORD.match(part[0]) else ""
    right = r"(?![a-z0-9_])" if _WORD.match(part[-1]) else ""
    return re.compile(left + re.escape(part) + right)


def _mentions(text, label, quotes, context):
    # Prefer whole visible names. For fragments require a long contiguous
    # phrase covering at least half the caption, never a bag of shared words.
    parts = {label}
    parts.update(q for _,_,q in quotes if len(q)>=2 and _literal(q).search(label))
    parts.update(p.strip() for p in re.split(r"[·,、/|]",label) if len(p.strip())>=4)
    if label not in text:
        m = SequenceMatcher(None,label,text,autojunk=False).find_longest_match()
        if m.size>=4 and m.size*2>=len(label):
            parts.add(label[m.a:m.a+m.size].strip())
    for part in parts:
        if not part or text.count(part)>32:
            continue
        for hit in _literal(part).finditer(text):
            start,end = hit.span()
            quote = next(((a,b,q) for a,b,q in quotes if a<=start and end<=b),None)
            if quote:
                start,end,quoted = quote
                if part != quoted:
                    continue
            elif len(part)<2 or (part!=label and _WORD.match(part[0]) and not re.search(r"[\u3400-\u9fff]",part)):
                continue
            before,after = context[:start].rstrip(),context[end:].lstrip()
            prefix = _CLAUSE.split(before)[-1]
            if _EXCLUDE.search(prefix) or _KEEP.match(after):
                continue
            score = (8 if quote else 4) + (4 if part==label else 0)
            score += -2 if _CONTEXT.match(after) else 2 if _ROLE.match(after) else 0
            yield start,end,score


def match(wish, scenes):
    """Zero-based indices into surface_author.options(...).values(), in relevance order."""
    if type(wish) is not str or not 1<=len(wish)<=4096:
        return []
    if isinstance(scenes,dict):
        scenes = list(scenes.values())
    if not isinstance(scenes,(tuple,list)) or not 1<=len(scenes)<=64:
        return []
    text = _norm(wish)
    quotes = [(m.start(),m.end(),next(x for x in m.groups() if x).strip()) for m in _QUOTE.finditer(text)]
    if len(quotes)>24:
        return []
    # Quoted captions may themselves contain negation or punctuation.
    context = _QUOTE.sub(lambda m: " " * len(m[0]), text)
    hits = []
    for i,row in enumerate(scenes):
        if not isinstance(row,dict) or type(row.get("label")) is not str or not 1<=len(row["label"])<=120:
            return []
        label = _norm(row["label"])
        if label and any(c.isalnum() for c in label):
            hits.extend((a,b,score,i) for a,b,score in _mentions(text,label,quotes,context))
            if len(hits)>256:
                return []
    # Shorter names embedded in an exact longer match are not separate targets.
    best = {}
    for a,b,score,i in hits:
        if any(c<=a and b<=d and (rank>score or rank==score and d-c>b-a) for c,d,rank,_ in hits):
            continue
        best[i] = max(score,best.get(i,0))
    ranked = sorted(best,key=lambda i:(-best[i],i))
    if not ranked:
        return []
    # Do not force a choice by truncating a tie.
    if len(ranked)>3 and best[ranked[2]]==best[ranked[3]]:
        return [i for i in ranked if best[i]>best[ranked[2]]]
    return ranked[:3]
