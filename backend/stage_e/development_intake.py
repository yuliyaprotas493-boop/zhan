"""Bind a local mandate and its request in the same transaction, before publishing any work."""
from contextlib import closing
import json
import logging
import os
import re
import sqlite3
from uuid import uuid4

from batch2_protocol import Refusal, digest
from .local_project import _publish
from .orchestrator import read_json
from .request_identity import REQUEST_TABLE, request_digest, command, Busy

PERSONAL_REQUEST="personal.v1:"


def _db(manager,*,read_only=False):
    path=manager.wb.root / ".requests.sqlite3"
    if read_only:
        return sqlite3.connect(path.absolute().as_uri()+"?mode=ro",uri=True,timeout=5)
    return sqlite3.connect(path, timeout=5)


def _intent(body):
    return digest([body["project"],body["text"].strip()])


def effective_text(manager,record):
    """Preserve original words in the mandate. The owner may issue a new rule."""
    if getattr(manager,"local_text",False) and "afterReturn" in record:
        return record["afterReturn"]["reason"]
    return record["body"]["text"]


def _matching(manager,db,body):
    """Keep the historical original-text index intact, including on reopen.

    Only literal return orders replace the whole rule. Check their durable
    parent decisions before binding a retry to them. At most 64 orders.
    """
    intent=_intent(body)
    if not getattr(manager,"local_text",False):
        return db.execute("SELECT goal,mandate FROM development_orders WHERE intent=? ORDER BY rowid DESC",
                          (intent,)).fetchall()
    from .owner_return import _decision
    candidates=db.execute("""SELECT d.goal,d.mandate,r.goal FROM development_orders d
        LEFT JOIN development_returns r ON r.successor=d.goal
        WHERE d.intent=? OR r.goal IS NOT NULL ORDER BY d.rowid DESC""",(intent,)).fetchall()
    found=[]
    for gid,ref,parent in candidates:
        if parent:
            _,decision=_decision(db,manager.wb.root,parent)
            if decision["successor"]!=gid:
                raise Refusal("RETURN_REQUIRES_RECONCILIATION")
            if decision["reason"].strip()!=body["text"].strip():
                continue
        found.append((gid,ref))
    return found


def pending(db,ref):
    """Read one staged handoff, optionally with its owner's return.

    Ordinary and legacy transfers store the bare mandate. A text revision
    carries both immutable records until both files have been published.
    """
    row=db.execute("SELECT record FROM development_pending WHERE mandate=?", (ref,)).fetchone()
    if not row:
        return None,None
    order=json.loads(row[0])
    receipt=None
    if type(order) is dict and order.keys()=={"mandate","returnReceipt"}:
        order,receipt=order["mandate"],order["returnReceipt"]
        if type(receipt) is not dict:
            raise Refusal("RETURN_REQUIRES_RECONCILIATION")
    if type(order) is not dict or digest(["mandate",order])!=ref:
        raise Refusal("CHANGED_DEVELOPMENT_REQUEST")
    if receipt is not None:
        from .owner_return import KIND
        if (receipt.get("successor")!=order["goal"] or type(order.get("afterReturn")) is not dict
                or order["afterReturn"].get("receipt")!=digest([KIND,receipt])):
            raise Refusal("RETURN_REQUIRES_RECONCILIATION")
    elif "afterReturn" in order:
        raise Refusal("RETURN_REQUIRES_RECONCILIATION")
    return order,receipt


def _project(manager, gid, ref):
    """Only materialize a committed mandate into an empty directory. Never recreate results."""
    if not re.fullmatch("g-[0-9a-f]{10}",gid):
        raise Refusal("INVALID_GOAL")
    folder = manager.wb.gdir(gid)
    folder.mkdir(exist_ok=True,mode=0o700)
    if folder.is_symlink():
        raise Refusal("INVALID_GOAL")
    with command(manager.wb,gid):
        path = folder/"mandate.json"
        if os.path.lexists(path):
            if path.is_symlink() or read_json(path)!=ref:
                raise Refusal("CHANGED_DEVELOPMENT_REQUEST")
            return False
        if any(p.name!=".command.lock" for p in folder.iterdir()):
            raise Refusal("UNLINKED_WORK")
        with closing(_db(manager)) as db:
            staged,receipt = pending(db,ref)
            mandate = staged if staged is not None else manager.host.resolve(ref)
            body = mandate["body"]
            claim = db.execute("SELECT digest,goal FROM requests WHERE request=?",(body["requestId"],)).fetchone()
            pinned = db.execute("SELECT mandate FROM development_orders WHERE goal=?", (gid,)).fetchone()
            if receipt is not None:
                from .owner_return import check_revision, KIND
                check_revision(db,manager.wb.root,mandate)
        if (mandate["goal"]!=gid or claim!=(request_digest(body),gid) or pinned!=(ref,)
                or body!=manager.body(body["text"],body["requestId"]) or digest(["mandate",mandate])!=ref):
            raise Refusal("CHANGED_DEVELOPMENT_REQUEST")
        manager.check()
        if staged is not None:
            # Only a committed transfer may create a content-addressed record.
            # Flush it before retiring the handoff, then publish the goal pointer.
            personal=body["requestId"].startswith(PERSONAL_REQUEST)
            if not manager.commissioned or not (personal or manager.local_text):
                raise Refusal("CHANGED_DEVELOPMENT_REQUEST")
            if receipt is not None and (not manager.local_text or personal
                    or manager.host.store(KIND,receipt)!=mandate["afterReturn"]["receipt"]):
                raise Refusal("RETURN_REQUIRES_RECONCILIATION")
            if manager.host.store("mandate",mandate)!=ref:
                raise Refusal("CHANGED_DEVELOPMENT_REQUEST")
            with closing(_db(manager)) as db, db:
                db.execute("PRAGMA secure_delete=ON")
                db.execute("DELETE FROM development_pending WHERE mandate=?", (ref,))
        _publish(path,ref)
        return True


def recover(manager):
    # In-flight personal and text orders have a temporary payload. Publication is
    # idempotent across a crash at either side of COMMIT or a durable file write.
    with closing(_db(manager)) as db, db:
        db.execute(REQUEST_TABLE)
        db.execute("""CREATE TABLE IF NOT EXISTS development_reuse(
                    revision TEXT PRIMARY KEY, previous TEXT NOT NULL UNIQUE, goal TEXT NOT NULL,
                    request TEXT NOT NULL, grant_id TEXT NOT NULL, enabled INTEGER NOT NULL CHECK(enabled IN (0,1)))""")
        db.execute("CREATE INDEX IF NOT EXISTS development_reuse_goal ON development_reuse(goal)")
        db.execute("""CREATE TABLE IF NOT EXISTS development_uses(
                    goal TEXT PRIMARY KEY, mandate TEXT NOT NULL, record TEXT NOT NULL UNIQUE)""")
        db.execute("""CREATE TABLE IF NOT EXISTS development_orders(
                   goal TEXT PRIMARY KEY, mandate TEXT NOT NULL UNIQUE, intent TEXT NOT NULL)""")
        db.execute("""CREATE TABLE IF NOT EXISTS development_pending(
                   mandate TEXT PRIMARY KEY, record TEXT NOT NULL)""")
        db.execute("CREATE INDEX IF NOT EXISTS development_intent ON development_orders(intent)")
        db.execute("""CREATE TABLE IF NOT EXISTS development_retries(
                   request TEXT PRIMARY KEY, digest TEXT NOT NULL, goal TEXT NOT NULL)""")
        db.execute("""CREATE TABLE IF NOT EXISTS development_returns(
                   goal TEXT PRIMARY KEY, receipt TEXT NOT NULL UNIQUE, successor TEXT UNIQUE)""")
        db.execute("BEGIN IMMEDIATE")
        old = db.execute("""SELECT goal FROM requests WHERE goal NOT IN
                         (SELECT goal FROM development_orders)""").fetchall()
        for gid, in old:
            try:
                m = manager.mandate(gid)
                db.execute("INSERT INTO development_orders VALUES (?,?,?)",
                           (gid,digest(["mandate",m]),_intent(m["body"])))
            except (Refusal, OSError, KeyError, ValueError, TypeError):
                logging.warning("Existing request %s has no verifiable mandate",gid)
        committed = db.execute("SELECT goal,mandate FROM development_orders").fetchall()
    for gid,ref in committed:
        if os.path.lexists(manager.wb.gdir(gid)/"mandate.json"):
            continue
        try:
            _project(manager,gid,ref)
        except (Busy,Refusal,ValueError,KeyError,OSError):
            logging.warning("Unlinked development order %s needs reconciliation",gid)


def _open(manager,gid):
    # A new tab has a new request ID. Do not repeat in-flight or uncertain work.
    directory = manager.wb.gdir(gid)
    stop = read_json(directory/"development-stop.json",{}) or {}
    if stop.get("reason") in ("rejected","proposal","unchanged","authority","budget"):
        from .proposal_trace import check_call, key_for
        mandate = manager.mandate(gid)
        for p in directory.glob("proposal-*-*"):
            if p.is_dir():
                try:
                    check_call(manager,mandate,key_for(manager,gid,p.name))
                except (ValueError,KeyError,TypeError,OSError,Refusal):
                    return True
        return False
    return True


def remaining(manager, db):
    used, = db.execute("SELECT COUNT(*) FROM development_orders").fetchone()
    return max(0, manager.config["orders"]-used)


def _register(manager,db,body,gid,*,after_return=None,check_source=None,return_receipt=None):
    # This is the single quota check for both new goals and owner-requested revisions.
    if getattr(manager,"continuation",None) is not None:
        raise Refusal("EXISTING_ORDERS_ONLY")
    if getattr(manager,"commissioned",False) and not remaining(manager,db):
        raise Refusal("ENGINEERING_ORDER_LIMIT")
    if check_source is None and not getattr(manager,"local_text",False):
        ref = (manager.prepare(body,gid) if after_return is None
               else manager.prepare(body,gid,after_return=after_return))
    else:
        record = (manager.describe(body,gid) if after_return is None
                  else manager.describe(body,gid,after_return=after_return))
        if check_source is not None:
            check_source(record)
        ref = digest(["mandate",record])
        if return_receipt is not None:
            record = dict(mandate=record,returnReceipt=return_receipt)
        db.execute("INSERT INTO development_pending VALUES (?,?)",
                   (ref,json.dumps(record,ensure_ascii=False,separators=(",",":"))))
    db.execute("INSERT INTO requests VALUES (?,?,?)",(body["requestId"],request_digest(body),gid))
    db.execute("INSERT INTO development_orders VALUES (?,?,?)",(gid,ref,_intent(body)))
    return ref


def lookup(db,key):
    rows=db.execute("""SELECT digest,goal FROM requests WHERE request=? UNION ALL
                       SELECT digest,goal FROM development_retries WHERE request=?""",(key,key)).fetchall()
    if len(rows)>1:
        raise Refusal("AMBIGUOUS_DEVELOPMENT_REQUEST")
    return rows[0] if rows else None


def receive(manager,body,*,check_source=None,expected_remaining=None):
    key = body["requestId"]
    if isinstance(key,str) and key.startswith(PERSONAL_REQUEST)!=(check_source is not None):
        raise Refusal("BOUND_PERSONAL_REQUEST_REQUIRED")
    if type(key) is not str or not re.fullmatch(r"[a-zA-Z0-9._:-]{1,128}", key):
        raise ValueError("无效的请求编号")
    if getattr(manager,"local_text",False):
        # _intent normalizes outer whitespace. A new malformed request may
        # never inherit success from a prior order through this lookup.
        from .text_scope import parse_rule
        parse_rule(body["text"])
    checksum = request_digest(body)
    intent = _intent(body)
    with closing(_db(manager)) as db, db:
        if check_source is not None or getattr(manager,"local_text",False):
            # Keep uncommitted pages out of project files on revocation.
            db.execute("PRAGMA cache_spill=OFF")
        db.execute("BEGIN IMMEDIATE")
        # A waiting sender may have lost the project grant. Even an alias for
        # an existing goal is a durable change and needs current authority.
        manager.check()
        if expected_remaining is not None and (
                check_source is None or type(expected_remaining) is not int or expected_remaining<=0 or
                not manager.commissioned or remaining(manager,db)!=expected_remaining):
            raise Refusal("CHANGED_ENGINEERING_GRANT")
        row = lookup(db,key)
        if row:
            if row[0]!=checksum:
                raise ValueError("请求编号已绑定其他内容")
            gid = row[1]
            saved = db.execute("SELECT mandate FROM development_orders WHERE goal=?",(gid,)).fetchone()
            if not saved:
                raise Busy("登记记录不全，待核对")
            ref, = saved
        else:
            active = _matching(manager,db,body)
            for gid,ref in active:
                if _open(manager,gid):
                    db.execute("INSERT INTO development_retries VALUES (?,?,?)",(key,checksum,gid))
                    break
            else:
                gid = "g-"+uuid4().hex[:10]
                ref = _register(manager,db,body,gid,check_source=check_source)
        check_text = row is None and getattr(manager,"local_text",False)
        if check_text:
            # A new order or alias is still provisional. Both trees can take
            # time to read. Do this *before* rechecking the source and terms.
            from .text_scope import checked_originals
            checked_originals(manager)
        if check_text or check_source is not None:
            # A personal sender holds the note snapshot through COMMIT.
            # Failure rolls back request, quota and any retry alias together.
            staged,_ = pending(db,ref)
            order = staged if staged is not None else manager.host.resolve(ref)
            if check_source is not None:
                check_source(order)
            elif order["team"]!=manager.assigned_team():
                raise Refusal("CHANGED_ENGINEERING_GRANT")
        manager.check()
    if _project(manager,gid,ref):
        manager.queue.enqueue(gid)
    record = manager.mandate(gid)
    if _intent(dict(record["body"],text=effective_text(manager,record)))!=intent:
        raise Refusal("CHANGED_DEVELOPMENT_REQUEST")
    return manager.host.view(gid)
