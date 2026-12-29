"""Admission for the installed app's explicit, fixed-price literal-edit grant.

No execution, no authorization by inference, no signing. The independent checker
uses the raw instruction and both full trees, never this plan or the editor.
"""
from dataclasses import dataclass
from hashlib import sha256
import json
import math
import re
import unicodedata

from batch2_protocol import Refusal, digest
from .project_sources import MAX_TEXT, safe_path

EDITOR = "rust-text-edit-v1"
AUDITOR = "python-text-check-v1"
PROGRAMS = {
    "engineer": ("local-text-editor", EDITOR),
    "reviewer": ("local-text-auditor", AUDITOR),
}
SCHEMA = "zhan.local-text.v1"
LOG = "text-check.json"
METHOD = "从本人原话独立定位所有匹配，核对开项原件与完整试用副本的每个字节。"
VERDICT = "独立程序核对通过。只证明按指定规则逐字修订，未判断语义、版式或程序行为。"
FORMATS = (".txt", ".md", ".markdown", ".rst", ".json")
SCOPE = "只支持按原件逐字替换，不能判断语义、改写代码或执行文件。"
EXAMPLE = "请明确写成「把“原词”改成“新词”」，不要附加其他条件。"
_QUOTED = r'(?:“[^“”]{1,96}”|「[^「」]{1,96}」|"[^"]{1,96}")'
_REQUEST = re.compile(r"(?:请 *)?(?:把|将) *(?:(?:所有|全部)文件中的 *)?("+_QUOTED+
                      r") *(?:(?:全部|统一) *)?(?:改成|改为|替换成|替换为) *("+_QUOTED+r") *。?")
_CONTROLS = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f-\x9f]")
_ESCAPES = re.compile(r'\\(?:u[0-9a-fA-F]{4}|.)')


class NotApplicable(ValueError):
    """Only fixed messages, never paths, materials or the original request."""


def _need(ok, reason):
    if not ok:
        raise NotApplicable(reason)


def reserved(person):
    return isinstance(person,dict) and (
        str(person.get("family","")).casefold() in (EDITOR,AUDITOR) or
        str(person.get("member","")).casefold() in {name for name,_ in PROGRAMS.values()})


def program(person,role):
    """Only unmodified, role-specific public identities can offer this grant."""
    name,family = PROGRAMS[role]
    if not isinstance(person,dict) or person.get("member")!=name or person.get("family")!=family:
        return False
    key=person.get("public_key")
    if not isinstance(key,str) or not re.fullmatch("[a-f0-9]{64}",key):
        return False
    return person.get("instance")==role+"-"+sha256(bytes.fromhex(key)).hexdigest()[:32]


def local(engineer,reviewer):
    if not (reserved(engineer) or reserved(reviewer)):
        return False
    _need(program(engineer,"engineer") and program(reviewer,"reviewer"),
          "本机文字修订的施工、复核程序必须成对使用。")
    return True


def instruction(original, signed):
    """An owner's requested revision is a complete new rule on the original."""
    return signed["afterReturn"]["reason"] if "afterReturn" in signed else original


def parse_rule(text):
    _need(type(text) is str and 0<len(text)<=1024 and
          not any(c in text for c in "\r\n\v\f\x85\u2028\u2029"),EXAMPLE)
    result=_REQUEST.fullmatch(text.strip())
    _need(result, EXAMPLE)
    left,right=(value[1:-1] for value in result.groups())
    for value in (left,right):
        _need(value==value.strip() and not any(c in '"“”「」\\' or
              unicodedata.category(c) in ("Cc","Cf","Cs","Zl","Zp") for c in value),EXAMPLE)
    _need(left!=right,"新旧文字相同，没有需要交办的改动。")
    return left,right


def is_rule(text):
    try:
        parse_rule(text)
        return True
    except NotApplicable:
        return False


def wording(fields):
    """Resolve two explicitly entered values. Never extract a rule from prose."""
    _need(type(fields) is dict and set(fields)=={"before","after"}
          and all(type(v) is str and len(v)<=96 for v in fields.values()),EXAMPLE)
    left,right=fields["before"],fields["after"]
    text=f"把“{left}”改成“{right}”"
    _need(parse_rule(text)==(left,right),EXAMPLE)
    return text


def source_types(names):
    _need(all(n.lower().endswith(FORMATS) for n in names),
          "本机文字修订只接收 TXT、Markdown、RST 和 JSON。其他文件请另开受托工程。")


def _proof_bytes(raw,delta):
    """Upper bound the signed edit and the quoted forward diff without editing.

    A diff emits a line from each side at most once. Two hunks are separated
    by at least seven unchanged lines at the fixed Git context depth of 3.
    Terms contain no characters needing a JSON escape. Input controls have
    already been excluded. Reserve space separately for paths and headers.
    """
    lines=raw.count(b"\n")+1
    protected=sum(raw.count(bytes([ch])) for ch in b'"\t\r\n\\')
    quoted=2*(len(raw)+protected)+delta
    return quoted+2*lines+64*(1+lines//7)


def _json_values(code,old,new,count):
    """Reject text hitting keys, structured tokens or escape sequences.

    Count decoded string matches separately. Represent numbers by the original
    spelling so that 1, 1.0 and true cannot be interchanged by Python equality.
    """
    class Number(str):
        pass
    def number(value):
        if not math.isfinite(float(value)):
            raise ValueError
        return Number(value)
    def pairs(items):
        obj=dict(items)
        if len(obj)!=len(items):
            raise ValueError
        return obj
    def parse(value):
        return json.loads(value.removeprefix("\ufeff"),object_pairs_hook=pairs,
                          parse_int=Number,parse_float=number,parse_constant=number)
    def compare(a,b):
        if type(a) is not type(b):
            raise ValueError
        if type(a) is dict:
            if list(a)!=list(b) or any(old in key for key in a):
                raise ValueError
            for key in a:
                key.encode()
            return sum(compare(a[k],b[k]) for k in a)
        if type(a) is list:
            if len(a)!=len(b):
                raise ValueError
            return sum(compare(x,y) for x,y in zip(a,b))
        if type(a) is str:
            a.encode()
            if a.replace(old,new)!=b:
                raise ValueError
            return a.count(old)
        if a!=b:
            raise ValueError
        return 0
    try:
        if compare(parse(code),parse(code.replace(old,new)))!=count:
            raise ValueError
        # Raw replacement may accidentally yield the expected decoded value
        # while editing an escape (e.g. the last digit of a unicode escape).
        # A target cannot contain a backslash, so only its start may intersect.
        if count and "\\" in code:
            pos=code.find(old)
            for escape in _ESCAPES.finditer(code):
                while 0<=pos<escape.start():
                    pos=code.find(old,pos+len(old))
                if pos<0:
                    break
                if pos<escape.end():
                    raise ValueError
    except (ValueError,RecursionError,OverflowError):
        raise NotApplicable("请检查 JSON。只能改文字值，不能改字段名、数字、结构或转义。") from None


@dataclass(frozen=True)
class Plan:
    before: str
    after: str
    matches: dict

    def preview(self):
        return dict(before=self.before, after=self.after, matches=self.matches)


def plan(text, originals, *, previous=None):
    before,after=parse_rule(text)
    source_types(originals)
    _need(1<=len(originals)<=99 and sum(map(len,originals.values()))<=2*MAX_TEXT,
          "原件总量超过工程上限。")
    matches={}
    outputs={}
    total=0
    proof=0
    for path,raw in sorted(originals.items()):
        _need(len(raw)<=MAX_TEXT,"原件过大，请缩小工程范围。")
        try:
            code=raw.decode()
        except UnicodeError:
            raise NotApplicable("原件需要是 UTF-8 文本。") from None
        _need("\r" not in code.replace("\r\n",""),"原件需为 LF 或 CRLF 换行文本。")
        # revision_edits validates the complete tree, not only files with hits.
        _need(not _CONTROLS.search(code),"文件中有无法核对的控制字符，请从项目中移除后再试。")
        count=code.count(before)
        size=len(raw)+count*(len(after.encode())-len(before.encode()))
        total+=size
        _need(size<=MAX_TEXT and total<=2*MAX_TEXT,"改动后会超过单份 2 MiB 或合计 4 MiB。")
        if count:
            proof+=_proof_bytes(raw,size-len(raw))
            try:
                # This is the shape of the eventual receipt's artifact path.
                # A source alone may fit while its written name cannot be read back.
                safe_path("work/g-0000000000/candidate/"+path)
            except Refusal:
                raise NotApplicable("文件路径过长，请缩短后重新开项。") from None
            matches[path]=count
            _need(len(matches)<=4 and sum(matches.values())<=4096,
                  "需要修改超过 4 份文件或 4096 处文字，请缩小范围。")
            if previous:
                outputs["candidate/"+path]=sha256(code.replace(before,after).encode()).hexdigest()
        if path.lower().endswith(".json"):
            _json_values(code,before,after,count)
    _need(matches,"开项原件里找不到这段文字。请核对原词、空格和大小写。")
    # The same signed trial is also embedded as a quoted string in a 32 MiB
    # evidence record. Bound both before allocating either or spending an order.
    from .work_order import LIMIT
    _need(proof<=LIMIT-(512<<10),
          "修改与核对记录可能超过 16 MiB 上限。请减少同批文件或分开交办。")
    _need(not previous or digest(outputs)!=previous,"与本人刚退回的版本相同，请换成新的完整要求。")
    return Plan(before,after,matches)


def checked_originals(manager):
    """Read both sealed trees. Never reuse a preview to authorize a debit."""
    from .work_site import materials
    service=getattr(manager.wb,"text_service",None)
    unavailable="本机施工或复核程序尚未就绪。请从个人空间重新打开这个工程。"
    _need(service is not None and service.available(manager),unavailable)
    inventory={f["path"]:f["sha256"] for f in manager.base["inventory"]}
    files=materials(manager.host.project,inventory,sealed=True)
    # Both readers already check their own inventory hashes. Compare the
    # actual paths and bytes too, including files with zero replacements.
    _need(files==service.originals(),"独审原件与开项时不符，已停止接单。")
    _need(getattr(manager.wb,"text_service",None) is service and service.available(manager),unavailable)
    return files


def admit(manager,text,after_return=None):
    """Check both the active launch and the exact originals before quota use."""
    return plan(after_return["reason"] if after_return else text,checked_originals(manager),
                previous=after_return["outputs"] if after_return else None)
