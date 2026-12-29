"""One signed engineering hand-off. The key holder never runs inside ProjectHost."""
from hashlib import sha256
import json
import os
import re

from batch2_protocol import digest
from .project_sources import safe_path

ENGINE = "local.engineering.v1"
LIMIT = 16*1024*1024
TRIAL = "zhan.change.trial.engineering.v1"
RECEIVED = "zhan.engineering.received.v1"
RECEIPT_SUFFIX = ".received"
REVIEW_NOTICES = (".context",".context-final",".assigned",".assigned-joint",".nonconforming",
                  ".assigned-addendum",".held-addendum",".unresolved")
REUSE = "zhan.engineering-reuse.v1"
OBJECTIVE = "在授权项目副本上组织施工、独审和交付"
LABEL = "受托工程作者"
REQUEST = "zhan.engineering.request.v1"
RETURN = "zhan.engineering.submission.v1"
LOCAL_REVIEW = "qwen3-4b"
_HEX = re.compile(r"[0-9a-f]{64}")
_FIELDS = ("goal","round","scope","baseline","original","author","reviewer","sources")
_NOTES = ("understanding","rationale","acceptance")


def require(ok, reason="工程委托或回件与原件不符。"):
    if not ok:
        raise ValueError(reason)


def encoded(data):
    return json.dumps(data,sort_keys=True,ensure_ascii=False,separators=(",",":"),allow_nan=False).encode()


def awaiting_trial(folder,number):
    """Even an unreadable pointer to a decision or later round fences new review work."""
    later=("order-2","requested-2","proposal-2","trial-2","decision-2","revalidated-2") if number==1 else ()
    return not any(os.path.lexists(folder/(name+".json"))
                   for name in (f"decision-{number}","approved-plan","meta",*later))


def file_comparisons(mandate):
    """Optional grant revisions known at intake. Neither a grant nor an assertion of use."""
    require("comparisons" not in mandate)
    if "fileComparisons" not in mandate:
        return []
    refs=mandate["fileComparisons"]
    require(type(refs) is list and 1<=len(refs)<=8
            and all(type(ref) is str and _HEX.fullmatch(ref) for ref in refs)
            and len(set(refs))==len(refs))
    return refs


def identity(person):
    require(type(person) is dict and person.keys()=={"member","family","instance","public_key"})
    for k in ("member","family","instance"):
        require(type(person[k]) is str and re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9._-]{1,95}",person[k]),
                "请核对成员编号、实例编号和来源。")
    require(type(person["public_key"]) is str and _HEX.fullmatch(person["public_key"])
            and any(bytes.fromhex(person["public_key"])), "无效的公钥。")


def _family(person):
    name=person["family"].casefold()
    if name.startswith(("gpt","openai","codex","chatgpt")):
        return "gpt"
    if name.startswith(("qwen","alibaba.qwen")):
        return "qwen"
    if name.startswith("rust"):
        return "rust"
    return name


def separate(engineer, reviewer):
    from . import text_scope
    for person in (engineer,reviewer):
        identity(person)
    text_scope.local(engineer,reviewer)
    require(all(engineer[k].casefold()!=reviewer[k].casefold() for k in engineer),
            "工程作者与独审员须使用各自的成员、实例、来源和公钥。")
    require(_family(engineer)!=_family(reviewer) and _family(reviewer)!="rust",
            "不能让施工来源或写入内核审核自己的结果。")
    if _family(reviewer)=="qwen":
        require(engineer["family"].casefold()=="gpt" and reviewer["family"].casefold()==LOCAL_REVIEW,
                "本机审查只支持受托 GPT 作者与固定 Qwen3-4B 独审程序。")


def configuration(engineer,reviewer,orders):
    separate(engineer,reviewer)
    require(type(orders) is int and 1<=orders<=64,"每个项目可委托 1 到 64 张工单。")
    # An accepted revision writes up to four files and one manifest. Unapproved
    # drafts never reach Rust. The host has no model budget in this mode.
    return dict(version=2,engine=ENGINE,engineer=engineer,reviewer=digest(reviewer),
                orders=orders,files=4,calls=0,steps=orders*5)


def validate_config(config):
    require(set(config)=={"version","engine","engineer","reviewer","orders","files","calls","steps"})
    identity(config["engineer"])
    require(all(type(config[k]) is int for k in ("version","orders","files","calls","steps"))
            and config["version"]==2 and config["engine"]==ENGINE and 1<=config["orders"]<=64
            and config["calls"]==0 and config["files"]==4 and config["steps"]==config["orders"]*5
            and type(config["reviewer"]) is str and _HEX.fullmatch(config["reviewer"]))


def validate_feedback(reason):
    require(type(reason) is str and 0<len(reason.strip())<=480 and len(reason)<=480
            and not re.search(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f-\x9f\ud800-\udfff]",reason),
            "请用一至四百八十字说明哪些地方需要修改。")


def ticket(fields,engineer,mandate,previous,*,after_return=None):
    order = {k:fields[k] for k in _FIELDS}
    order.update(protocol=REQUEST,engineer=engineer,mandate=mandate,previous=previous)
    if after_return is not None:
        order["afterReturn"]=after_return
    validate_ticket(order)
    return order


def validate_ticket(order):
    require(type(order) is dict and set(order)-{"afterReturn"}=={*_FIELDS,"protocol","engineer","mandate","previous"}
            and order["protocol"]==REQUEST and type(order["round"]) is int and order["round"] in (1,2)
            and re.fullmatch("g-[a-f0-9]{10}",order["goal"]) and _HEX.fullmatch(order["mandate"])
            and _HEX.fullmatch(order["baseline"]) and type(order["author"]) is str and order["author"].strip()
            and type(order["original"]) is str and 0<len(order["original"].strip())<=1024)
    separate(order["engineer"],order["reviewer"])
    require(order["author"] != order["reviewer"]["member"])
    scope=order["scope"]
    require(type(scope) is dict and scope.keys()=={"org_id","project_id","project_root_digest"}
            and _HEX.fullmatch(scope["project_root_digest"]) and all(type(s) is str and s for s in scope.values()))
    require(type(order["sources"]) is dict and 1<=len(order["sources"])<=99)
    for path,value in order["sources"].items():
        require(safe_path(path) and _HEX.fullmatch(value))
    if "afterReturn" in order:
        earlier=order["afterReturn"]
        require(type(earlier) is dict and set(earlier)=={"goal","capsule","receipt","outputs","reason"}
                and type(earlier["goal"]) is str and re.fullmatch("g-[0-9a-f]{10}",earlier["goal"])
                and earlier["goal"]!=order["goal"] and all(type(earlier[k]) is str and _HEX.fullmatch(earlier[k])
                for k in ("capsule","receipt","outputs")))
        validate_feedback(earlier["reason"])
    prev=order["previous"]
    if order["round"]==1:
        require(prev is None)
    else:
        require(type(prev) is dict and set(prev)=={"request","decision","reason","outputs"}
                and all(_HEX.fullmatch(prev[k]) for k in ("request","decision","outputs"))
                and type(prev["reason"]) is str and 0<len(prev["reason"].strip())<=640)


def validate_notes(notes):
    require(type(notes) is dict and set(notes)==set(_NOTES) and type(notes["acceptance"]) is list
            and 1<=len(notes["acceptance"])<=8, "需要修改说明、理由和一至八条可验证标准。")
    for value in (notes["understanding"],notes["rationale"],*notes["acceptance"]):
        require(type(value) is str and 0<len(value.strip())<=640 and len(value)<=640
                and not re.search(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f-\x9f]",value), "请用简明文字说明修改。")


def statement(order,notes,edit_hash,outputs,patch):
    """Both live and offline reviewers reconstruct the same signed bytes."""
    validate_ticket(order)
    validate_notes(notes)
    require(_HEX.fullmatch(edit_hash) and type(outputs) is dict and 1<=len(outputs)<=4)
    for name,value in outputs.items():
        require(name.startswith("candidate/") and name[10:] in order["sources"]
                and _HEX.fullmatch(value) and value!=order["sources"][name[10:]])
    require(type(patch) is str and patch)
    if order["previous"]:
        require(digest(outputs)!=order["previous"]["outputs"],"退回后没有改动，不会再次送审。")
    if "afterReturn" in order:
        require(digest(outputs)!=order["afterReturn"]["outputs"],"本人退回的版本没有改动，不会再次送审。")
    return dict(protocol=RETURN,order=digest(order),notes=notes,edits=edit_hash,
                outputs=outputs,patch=sha256(patch.encode()).hexdigest())


def verify(person,record,signature):
    from cryptography.exceptions import InvalidSignature
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
    require(type(signature) is str and re.fullmatch("[a-f0-9]{128}",signature))
    try:
        Ed25519PublicKey.from_public_bytes(bytes.fromhex(person["public_key"])).verify(
            bytes.fromhex(signature),encoded(record))
    except InvalidSignature:
        raise ValueError("工程作者与签署回件不符。") from None


def receiving(mandate,number,trial,reviewer):
    """Record receipt of material. This conveys no assignment or decision."""
    require(type(number) is int and number in (1,2) and type(trial) is str and _HEX.fullmatch(trial))
    return dict(protocol=RECEIVED,project=mandate["body"]["project"],goal=mandate["goal"],
                mandate=digest(["mandate",mandate]),round=number,trial=trial,
                reviewer=reviewer["instance"])


def received(folder,mandate,number,trial,reviewer):
    from verification.review_sources import parse, read
    require(type(trial) is str and _HEX.fullmatch(trial))
    path=folder/(trial+RECEIPT_SUFFIX)
    if not os.path.lexists(path):
        return False
    expected=receiving(mandate,number,trial,reviewer)
    raw=read(path,4096)
    item=parse(raw)
    require(type(item) is dict and item.keys()=={"record","signature"}
            and raw==encoded(dict(record=expected,signature=item["signature"])),
            "独审领件记录与当前试件不一致。")
    verify(reviewer,expected,item["signature"])
    return True


def check_entry(order,entry,packet):
    require(type(entry) is dict and set(entry)=={"mandate","round","result","signature"}
            and entry["mandate"]==order["mandate"] and type(entry["round"]) is int and entry["round"]==order["round"]
            and type(entry["result"]) is dict and set(entry["result"])=={*_NOTES,"edits"})
    result=entry["result"]
    require(type(result["edits"]) is list and 1<=len(result["edits"])<=4)
    notes={k:result[k] for k in _NOTES}
    record=statement(order,notes,digest(result["edits"]),packet["outputs"],packet["patch"])
    verify(order["engineer"],record,entry["signature"])
    signed=dict(engineer=order["engineer"],mandate=order["mandate"],previous=order["previous"],
                edits=record["edits"],signature=entry["signature"])
    if "afterReturn" in order:
        signed["afterReturn"]=order["afterReturn"]
    return signed


def check_trial(packet):
    signed=packet["submission"]
    require(packet["protocol"]==TRIAL and type(signed) is dict
            and set(signed)-{"afterReturn"}=={"engineer","mandate","previous","edits","signature"}
            and ("afterReturn" not in signed or type(signed["afterReturn"]) is dict))
    order=ticket(packet,signed["engineer"],signed["mandate"],signed["previous"],
                 after_return=signed.get("afterReturn"))
    notes={k:packet[k] for k in _NOTES}
    record=statement(order,notes,signed["edits"],packet["outputs"],packet["patch"])
    verify(order["engineer"],record,signed["signature"])
    return signed
