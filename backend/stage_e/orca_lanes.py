"""One explicit owner's six local checks. No external Orca daemon, model or sign-off."""
from base64 import b64decode, b64encode
from hashlib import sha256
import os
import secrets

from batch2_protocol import Refusal
from verification.review_sources import HEX, digest, require
from . import orca_evidence as evidence, orca_lanes_store as store
from .dialogue_store import Conflict, check, identifier, now
from .legacy_source import _document, read_snapshot
from .orca_lanes_checks import LINES
from .snapshot_selection import _owner

_INVALID = "请核对原件、摘要和有效期，选择完整的 orca-evidence.json。"
_STALE = "六线任务或原件已变动，请重新读取后核对。"
_SALT = secrets.token_hex(32)


def checked(data):
    view = evidence.project(data,now())
    # Only the exact public export shape, including its original attachment bytes.
    require(data==dict(view,schema="orca-evidence/v1",files=data["files"])
            and all(item==dict(meta,base64=item["base64"]) for item,meta in zip(data["files"],view["files"],strict=True)))
    return data


def _copy(selected):
    require(type(selected) is dict and set(selected)=={"name","size","data","snapshot"}
            and selected["name"]==evidence.NAME)
    size, encoded, pin = selected["size"],selected["data"],selected["snapshot"]
    require(type(size) is int and 0<size<=evidence.LIMIT and type(encoded) is str
            and len(encoded)==4*((size+2)//3) and type(pin) is str and HEX.fullmatch(pin))
    raw = b64decode(encoded,validate=True)
    require(len(raw)==size and b64encode(raw).decode()==encoded and sha256(raw).hexdigest()==pin)
    return pin, checked(_document(raw))


def _stamp(root):
    stat = (root/evidence.NAME).lstat()
    return stat.st_dev,stat.st_ino,stat.st_ctime_ns,stat.st_size


class OriginalOrder:
    """A selected V9 order. Never call a mutation in the original order workflow."""
    def __init__(self, service, book, ref):
        from . import owner_goals as goals
        self.service,self.book,self.orders = service,book,service.local_orders
        self.key,self.pin = ref["id"],ref["snapshot"]
        self.session = self.orders.session
        with book._db() as db:
            self.record = goals._get(db,self.key)
        state,accepted = self.record["state"],self.record["accepted"]
        check(self.record["contract"]["requestId"]==self.key and self.record["receipt"]
              and self.record["receipt"]["evidenceSha256"]==self.pin
              and (state=="ready" and accepted is None or
                   state=="accepted" and type(accepted) is int and 0<accepted<=now()),_STALE)
        self.status = dict(ref,state=state,accepted=accepted)
        self.path = self.orders.folder(self.key)
        self.stamps = self._stamps()
        self.confirm(native=True)

    def _stamps(self):
        from .orca_local_goal import _stamp as private_stamp
        return [private_stamp(self.path/"ledger"/name) for name in ("config.json","channel-tasks.json")]

    def confirm(self, *, native=False):
        from . import owner_goals as goals
        def live():
            return (self.service.check() is self.book and self.service.local_orders is self.orders
                    and self.orders.service is self.service and self.orders.session==self.session)
        check(live() and self.orders.folder(self.key)==self.path and self.stamps==self._stamps()
              and not os.path.lexists(self.path/"STOP"),_STALE)
        with self.book._db() as db:
            check(goals._get(db,self.key)==self.record,_STALE)
        proof = goals._proof(self.path,self.record,self.record["receipt"])
        check(proof.get("text") and not proof["expired"] and proof["snapshot"]==self.pin,_STALE)
        if native:
            # A read of the original native decision outside the SQLite transaction.
            self.orders._verify_owner(self.book,self.record,self.session,proof)
            check((proof.get("ownerVerified") is True)==(self.status["state"]=="accepted"),_STALE)
            self.output = proof["text"]
        check(live() and self.stamps==self._stamps(),_STALE)

    def locate(self, result):
        # A separate projection: labels and positions can evolve without reissuing historical receipts.
        from .orca_lanes_facts import locate
        contract = self.record["contract"]
        hashes, facts = locate(contract["steps"][0]["action"],contract["originalInput"],self.output)
        check(hashes["output"]==self.record["receipt"]["attachmentSha256"],_STALE)
        result["sourceDigests"] = hashes
        for row in result["lanes"]:
            row["facts"] = facts[row["key"]]


class Material:
    def __init__(self, service, owner, body):
        self.service = service
        self.reports = {}  # Request-local only, including when six checks share one upload.
        self.host,self.wb,self.book,self.binding = owner
        self.session = self.wb.session
        self.root = self.host.root
        self.pin = getattr(self.wb,"orca_evidence_sha256",None)
        self.mounted = self.pin is not None
        self.order = None
        if "ownerOrder" in body:
            check(not self.mounted and "selected" not in body,_STALE)
            self.order = OriginalOrder(service,self.book,body["ownerOrder"])
            self.pin = self.order.pin
            self.source = digest(["order",self.order.session,self.order.status])
            self.data = checked(read_snapshot(self.order.path/"export",evidence.NAME,limit=65536,sha256=self.pin))
        elif self.mounted:
            require("selected" not in body and type(self.pin) is str and HEX.fullmatch(self.pin))
            self.folder = self.wb.legacy_source
            self.source = evidence._source(self.wb,self.book,self.folder)
            self.stamp = _stamp(self.folder)
            self.data = checked(read_snapshot(self.folder,evidence.NAME,limit=evidence.LIMIT,sha256=self.pin))
        else:
            self.pin,self.data = _copy(body["selected"])
            self.source = "selection"
        self.confirm()

    def confirm(self):
        host,wb,book,binding = _owner(self.service)
        if (host is not self.host or wb is not self.wb or book is not self.book or binding!=self.binding
                or host.root!=self.root or wb.session!=self.session):
            raise Refusal("DISCUSSION_GRANT_REVOKED")
        check(self.data["at"]<=now()<self.data["expires"],_INVALID)
        pin = getattr(wb,"orca_evidence_sha256",None)
        if self.mounted:
            check(pin==self.pin and wb.legacy_source is self.folder and self.stamp==_stamp(self.folder)
                  and self.source==evidence._source(wb,book,self.folder),_STALE)
        else:
            check(pin is None,_STALE)
            if self.order:
                self.order.confirm()

    def seal(self, rows):
        state = [{k:v for k,v in row.items() if k!="report"} for row in rows]
        return digest(["orca-lanes/v1",_SALT,id(self.service),self.session,self.source,self.pin,state])

    def view(self, rows):
        self.confirm()
        return dict(version=1,liveDispatch=False,actionAllowed=False,connected=True,snapshot=self.pin,
                    mode="order" if self.order else "mounted" if self.mounted else "copy",
                    **({"ownerOrder":self.order.status} if self.order else {}),
                    phase=self.data["phase"],at=self.data["at"],
                    expires=self.data["expires"],seal=self.seal(rows),lanes=rows)


def _apply(material, body):
    pin, data, op = material.pin,material.data,body["op"]
    with store.locked(material.root,op=="queue") as base:
        bridge,rows = store.ledger(base,pin,data,material.reports)
        if op=="inspect":
            return material.view(rows)
        check(body["seal"]==material.seal(rows),_STALE)
        material.confirm()
        if op=="queue":
            if bridge is None:
                store.enqueue(base,pin,material.confirm)
        else:
            check(bridge is not None,_STALE)
            if op=="run":
                node = store.claim(bridge,next(row for row in rows if row["key"]==body["lane"]))
            else:
                store.control(bridge,rows,op,material.confirm)
        if op!="run":
            return material.view(store.ledger(base,pin,data,material.reports)[1])

    # Release the queue lock during actual work. Pausing or a lost grant fences delivery.
    receipt = store.work(pin,node,data,material.reports)
    with store.locked(material.root) as base:
        bridge,rows = store.ledger(base,pin,data,material.reports)
        material.confirm()
        check(bridge is not None,_STALE)
        row = next(r for r in rows if r["key"]==body["lane"])
        if row["state"] in ("timeout","interrupted"):
            return material.view(rows)
        check(row["state"]=="running" and row["revision"]==node["payload"]["channelClaimRevision"],_STALE)
        store.deliver(bridge,node,receipt)
        return material.view(store.ledger(base,pin,data,material.reports)[1])


def handle(service, body):
    owner = _owner(service)
    check(type(body) is dict and body.get("op") in ("inspect","queue","run","runAll","pause","resume","review"),_INVALID)
    fields = {"op"}
    if "ownerOrder" in body:
        fields.add("ownerOrder")
        ref = body["ownerOrder"]
        check(body["op"] in ("inspect","review","resume","pause") and type(ref) is dict and set(ref)=={"id","snapshot"}
              and identifier(ref["id"]) and type(ref["snapshot"]) is str and HEX.fullmatch(ref["snapshot"]),_STALE)
    else:
        check(body["op"]!="review",_STALE)
        if "selected" in body:
            fields.add("selected")
    if body["op"]!="inspect":
        fields.add("seal")
        check(type(body.get("seal")) is str and HEX.fullmatch(body["seal"]),_STALE)
    if body["op"]=="run":
        fields.add("lane")
        check(type(body.get("lane")) is str and body["lane"] in LINES,_STALE)
    check(set(body)==fields,_INVALID)
    if body=={"op":"inspect"} and getattr(owner[1],"orca_evidence_sha256",None) is None:
        return dict(version=1,actionAllowed=False,liveDispatch=False,connected=False)
    if "ownerOrder" in body:
        orders = getattr(service,"local_orders",None)
        check(orders is not None and orders.service is service,_STALE)
        with orders.guard:
            return _request(service,_owner(service),body)
    return _request(service,owner,body)


def _request(service, owner, body):
    try:
        material = Material(service,owner,body)
    except Conflict:
        raise
    except store.ERRORS:
        raise Conflict(_INVALID) from None
    try:
        if body["op"] in ("runAll","review"):
            result = _apply(material,dict(op="inspect"))
            check(body["seal"]==result["seal"],_STALE)
            if material.order and result["lanes"][0]["state"]=="new":
                result = _apply(material,dict(op="queue",seal=body["seal"]))
            if not material.order:
                check(any(r["state"]=="queued" for r in result["lanes"]),_STALE)
            elif any(r["state"] not in ("queued","completed") for r in result["lanes"]):
                return result  # A previously interrupted order requires a separate, explicit resume.
            for row in result["lanes"]:
                if row["state"]=="queued":
                    result = _apply(material,dict(op="run",seal=result["seal"],lane=row["key"]))
                    if any(r["key"]==row["key"] and r["state"]!="completed" for r in result["lanes"]):
                        break
        else:
            result = _apply(material,body)
        if material.order and body["op"]!="inspect":
            material.order.confirm(native=True)
            if body["op"]=="review" and all(row["state"]=="completed" for row in result["lanes"]):
                material.order.locate(result)
            material.confirm()
        return result
    except Conflict:
        raise
    except store.ERRORS:
        raise Conflict("无法核对本机六线原账或领取记录。请先重新读取，勿重复派发。") from None
