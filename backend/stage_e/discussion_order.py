"""Owner-only bridge to one already approved, read-only duplicate report."""
import re
import sqlite3

from batch2_protocol import Refusal, digest
from .deliberations import ORDER_WAIT_SECONDS
from .local_project import _LocalOrders
from .project_intent import DUPLICATES, OBJECTIVE, match_objective, preview
from .project_queue import check_claims, validate_identity
from .project_sources import MAX_BINARY, read_source
from .roster import LEAD, WORKERS

# Only a separate, positive deletion request may be set aside. The entire
# remaining question, including any stated count, must pass normal admission.
_DELETE = re.compile(
    r"(?P<question>.+?)(?:[，,。！!？?；;] *|并且?|然后|再)"
    r"(?:请)?(?:帮我|给我)?(?:并且?|然后|再|顺便)?"
    r"(?:(?:删掉?|删除|清理)(?:多余|重复|相同|一样)的?(?:文件|那份|副本)?"
    r"|(?:把|将)?(?:多余|重复|相同|一样)的?(?:文件|那份|副本)?(?:删掉?|删除|只留一份)"
    r"|(?:能删的)?(?:删掉?|删除))吧?[。！!？?]?"
)
# A shared object can follow two verbs ("找出并删除重复文件"). Preserve
# every qualifier on the object for the ordinary whole-batch admission check.
_SHARED = re.compile(
    r"(?P<find>(?:请)?(?:帮我|给我|为我)?(?:查找|找出|找找|找一下|列出|检查))"
    r"(?:并且?|然后|再)(?:删掉?|删除|清理)"
    r"(?P<files>(?:这些文件里|项目里|项目中)?(?:内容相同|重复)的?文件)[。！!?？]?"
)


def _read_part(text):
    if len(text) > 100:
        return
    if pair := _SHARED.fullmatch(text):
        return pair["find"] + pair["files"]
    clause = _DELETE.fullmatch(text)
    if clause and not re.search("别|不|勿", clause["question"]):
        return clause["question"].strip()


def _inspect(book, view):
    host = book.host
    first = view["history"][0]
    if (first.get("requestedWork") is not True or view["hidePreview"] or view["status"] != "open"
            or not isinstance(host, _LocalOrders) or getattr(host, "approved_objective", None) != OBJECTIVE
            or DUPLICATES not in host.approved_options):
        return None
    text = view["original"].strip()
    # An old unmatched note can now match a whole order. In that case only
    # show independently registered progress, never offer a new command.
    legacy = match_objective(host, text) == DUPLICATES
    question = text if legacy else _read_part(text)
    if not question:
        return None
    summary, ref = preview(host, question)
    if (summary["objective"] != DUPLICATES or ref != host.approved_options[DUPLICATES]
            or summary["files"] != host.inventory_count):
        return None
    plan = host.plan(ref)
    origin = [book.binding, view["id"], first["revision"], first["at"], ref]
    confirmation = digest(["discussion-preview-v1", origin, text, summary["confirmation"]])
    request = digest(["discussion-order-v1", origin])
    item = dict(objective=DUPLICATES, files=summary["files"])
    claims, rows = check_claims(host, ref)
    if ref in claims:
        key = claims[ref]
        if key not in rows:
            return None
        _, gid = rows[key]
        host._check_goal(gid)
        meta = host.workbench.meta(gid)
        saved = meta["text"]
        if meta["goalId"] != gid:
            raise Refusal("ORDER_IDENTITY_CHANGED")
        validate_identity(host, ref, meta, claims, rows)
        if not legacy and key == request:
            if saved != DUPLICATES:
                raise Refusal("ORDER_IDENTITY_CHANGED")
        elif view["revision"] == 1 or all(e["kind"] == "answer" for e in view["history"][1:]):
            # After a follow-up answer this is still a *different* order.
            # Offer only a read-only pointer, never reuse its confirmation.
            item["existing"] = True
        else:
            return None
        item["goalId"] = gid
    elif (not legacy and view["revision"] == 1 and summary["autoStart"] and getattr(host, "auto_flow", None)
          and request not in claims.values() and all(key in rows for key in claims.values())):
        item["confirmation"] = confirmation
    else:
        return None
    return item, confirmation, request, plan


def local_order(book, view):
    """An unavailable or incomplete order must never prevent reading the note."""
    try:
        found = _inspect(book, view)
        return found[0] if found else None
    except (Refusal, KeyError, IndexError, ValueError, TypeError, OSError, sqlite3.Error):
        return None


def submit(book, topic, body):
    if (set(body) != {"revision", "objective", "confirmation"} or type(body["revision"]) is not int
            or body["revision"] != 1 or body["objective"] != DUPLICATES):
        raise ValueError("invalid order selection")
    # Serialize with edits and withdrawals across processes. No private event,
    # request record or business status is written to this journal.
    # Queue confirmations at BEGIN IMMEDIATE. Never retry a possibly committed submission.
    with book._db(write=True, timeout=ORDER_WAIT_SECONDS) as db:
        if book.authorize() is not True:
            raise Refusal("DISCUSSION_GRANT_REVOKED")
        view, _ = book._read(db, topic)
        host = book.host
        if (view["revision"] != body["revision"] or getattr(host, "confirm_plan", True) is not False
                or not getattr(host, "auto_flow", None)):
            raise Refusal("STALE_DISCUSSION")
        found = _inspect(book, view)
        if not found:
            raise Refusal("NO_APPROVED_ORDER")
        item, confirmation, request, plan = found
        if confirmation != body["confirmation"] or item.get("existing"):
            raise Refusal("CHANGED_INTENT")
        if "goalId" in item:
            return host.view(item["goalId"])
        for entry in plan["inventory"]:
            read_source(host.project, entry, MAX_BINARY)
        members = host.ports["C"].target.registry(host.scope["org_id"])
        workers = plan.get("worker_ids", WORKERS[:plan["lanes"]])
        if any(members.get_member(mid)["status"] != "active" for mid in (*workers, LEAD)):
            raise Refusal("MEMBER_INACTIVE")
        if book.authorize() is not True:
            raise Refusal("DISCUSSION_GRANT_REVOKED")
        result = host.submit_text(DUPLICATES, request_id=request)
        host._check_goal(result["id"])
        return result
