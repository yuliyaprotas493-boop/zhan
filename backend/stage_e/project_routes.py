"""Restricted V9 surface for a single trusted, server-selected project."""
import logging

from batch2_protocol import Refusal

from .routes import PREFIX
from .text_scope import NotApplicable


def _response(host, view):
    # Access can be withdrawn during a long submit, resume or handoff.
    host._check_goal(view["id"])
    return 200, view, "json"


def dispatch(host, path, body=None, *, progress=False):
    # GET is the only caller with body=None. Never pass proposals or grants through.
    try:
        trial = getattr(host.workbench, "trial", None)
        if (trial and body is not None and not path.endswith("/verify")
                and not (path.endswith("/action") and body == {"action": "pause"})
                and not trial.intact()):
            return 409, {"error": "trial files changed"}, "json"
        discussions = PREFIX + "/deliberations"
        channels = PREFIX + "/channel-desk"
        if path in (channels, channels + "/decide"):
            from .channel_desk import dispatch as channel_dispatch
            return channel_dispatch(host, path[len(channels) + 1:], body)
        dialogue = PREFIX + "/dialogue"
        if path == dialogue or path.startswith(dialogue + "/"):
            from .dialogue import dispatch as converse
            return converse(host, path[len(dialogue) + 1:], body)
        shelf=getattr(host.workbench,"project_shelf",None)
        if path==PREFIX+"/project-shelf" or path.startswith(PREFIX+"/project-shelf/"):
            if shelf is None or shelf.host is not host:
                return 403,{"error":"请从本机个人空间进入。"},"json"
            from .project_shelf import ProjectExists
            try:
                if progress:
                    return 200,shelf.handle(path,body,progress=True),"json"
                return 200,shelf.handle(path,body),"json"
            except ProjectExists:
                return 409,{"projectExists":True},"json"
        intake=getattr(host.workbench,"personal_intake",None)
        private=PREFIX+"/personal-intake"
        if path==private or path.startswith(private+"/"):
            if intake is None or getattr(host,"personal_space",False):
                return 403,{"error":"个人空间未连接。"},"json"
            return 200,intake.handle(path[len(private)+1:],body),"json"
        if getattr(host, "personal_space", False) is True:
            # Only existing private discussion operations and public roster
            # projections. New project endpoints never become available here.
            journals = path == discussions or path.startswith(discussions + "/")
            member = path.removeprefix(PREFIX + "/members/")
            roster = path in (PREFIX + "/members", PREFIX + "/constitution", PREFIX + "/directory")
            roster = roster or (path != member and bool(member) and "/" not in member)
            if body is None and path == PREFIX + "/workspaces":
                host.plan(host.roster_ref)
                try:
                    allowed = host.check_discussion_grant() is True
                except Refusal:
                    allowed = False
                listing=dict(workspaces=[], session=host.workbench.session,
                             personalSpace="discussion-only", deliberations=allowed)
                if shelf and allowed:
                    listing["projectShelf"]=shelf.info
                return 200,listing,"json"
            if journals and body is not None:
                relative = path[len(discussions)+1:]
                journals = (relative in ("", "quote-preview") or relative.endswith("/events")) and "requestedWork" not in body
            if not journals and not (roster and body is None):
                return 403, dict(error="个人空间仅供记录和讨论。尚未授权执行。", actionAllowed=False), "json"
        if path == discussions or path.startswith(discussions + "/"):
            from .deliberations import dispatch as discuss
            return discuss(host, path[len(discussions) + 1:], body)
        if body is not None and path == PREFIX + "/intent-preview":
            if set(body) != {"text"}:
                return 400, {"error": "text required"}, "json"
            from .project_intent import preview
            try:
                return 200, preview(host, body["text"])[0], "json"
            except Refusal as exc:
                if (str(exc) == "UNSUPPORTED_INTENT" and hasattr(host, "deliberations")
                        and host.check_discussion_grant() is True):
                    return 403, {"error": "unsupported intent", "canDiscuss": True}, "json"
                raise
        if body is not None and path == PREFIX + "/goals":
            if hasattr(host,"changes") and set(body) != {"text","requestId"}:
                return 403, {"error":"only original goal text is accepted"}, "json"
            if set(body) == {"text", "requestId", "confirmation"}:
                from .project_intent import confirm
                return _response(host, confirm(host, body))
            if set(body) == {"text", "requestId"}:
                return _response(host, host.submit_text(body["text"], request_id=body["requestId"]))
            if set(body) != {"projectPlanRef", "requestId"}:
                return 400, {"error": "projectPlanRef and requestId required"}, "json"
            view = host.submit(body["projectPlanRef"], request_id=body["requestId"])
            return _response(host, view)
        if body is None and path in (PREFIX + "/members", PREFIX + "/constitution", PREFIX + "/directory"):
            from .roster import project_members
            return 200, project_members(host, charter=path.endswith("/constitution"),
                                        directory=path.endswith("/directory")), "json"
        if path.startswith(PREFIX + "/members/"):
            mid, _, op = path[len(PREFIX + "/members/"):].partition("/")
            if body is None and not op:
                from .office import member_profile
                return 200, member_profile(host, mid), "json"
            if body is not None and op == "office":
                from .office import mandate
                return 200, mandate(host, mid, body), "json"
            return 404, {"error": "unsupported member operation"}, "json"
        if body is None and path == PREFIX + "/workspaces":
            wb = host.workbench
            visible = []
            for row in wb.list_goals():
                try:
                    host._check_goal(row["id"])
                except Refusal:
                    logging.debug('Excluded a workspace outside the active grant')
                    continue
                visible.append(row)
            listing = {"workspaces": visible, "session": wb.session}
            if shelf:
                listing["projectShelf"]=shelf.info
            if intake is not None:
                listing["personalIntake"]=intake.connection
            if hasattr(host,"changes"):
                from .development_view import list_early
                listing["development"] = list_early(host.changes,visible)
            if getattr(host, "rehearsal", False) and getattr(host, "trial_no_signer", False):
                listing["trialNoSigner"] = True
            if hasattr(host, "deliberations"):
                try:
                    listing["deliberations"] = host.check_discussion_grant() is True
                except (Refusal, OSError, ValueError):
                    listing["deliberations"] = False
            if getattr(host, "approved_objective", None):
                ref = host.plan_for_text(host.scope.copy(), host.approved_objective)
                if ref:
                    plan = host.plan(ref)
                    listing["approvedObjective"] = plan["objective"]
                    if "inventory" in plan and hasattr(host, "auto_flow"):
                        listing["inventorySize"] = len(plan["inventory"])
                        if plan.get("report") == "costs":
                            from .project_queue import remaining
                            basis = plan["costBasis"]
                            listing["costComparison"] = True
                            listing["costScope"] = {k: basis[k] for k in ("minMonths", "maxMonths", "budgetFen")}
                            listing["remainingObjectives"] = remaining(host)
                        from .project_intent import DUPLICATES, HANDOVER
                        option = getattr(host, "approved_options", {}).get(DUPLICATES)
                        if option and host.plan(option).get("report") == "duplicates":
                            listing["duplicateObjective"] = DUPLICATES
                        option = getattr(host, "approved_options", {}).get(HANDOVER)
                        if option and host.plan(option).get("report") == "handover":
                            from .project_queue import remaining
                            listing["handoverObjective"] = HANDOVER
                            listing["remainingObjectives"] = remaining(host)
                        assigned = getattr(host, "mandated_objective", None)
                        if assigned:
                            listing["remainingObjectives"] = [
                                name for name in listing["remainingObjectives"] if name == assigned]
                            listing["reviewObjective"] = assigned
                            if assigned == DUPLICATES and getattr(host, "review_questions", False) is True:
                                listing["reviewQuestions"] = True
            return 200, listing, "json"
        prefix = PREFIX + "/workspaces/"
        if path.startswith(prefix):
            gid, sep, op = path[len(prefix):].partition("/")
            if body is None and not sep:
                return _response(host, host.view(gid))
            if op in ("archive","proof","trial-copy") and body is not None:
                from .change_download import download
                return 200, download(host,gid,body,proof=op=="proof",trial_copy=op=="trial-copy"), "application/zip"
            if op in ("learning-check", "learning-followup") and body is not None and hasattr(host,"changes"):
                host._check_goal(gid)
                from .learning_check import compare, followup
                check = followup if op == "learning-followup" else compare
                summary = check(host,gid,body)
                host._check_goal(gid)
                return 200, summary, "json"
            if op == "learning" and body is not None and hasattr(host,"changes"):
                host._check_goal(gid)
                from .reuse_grant import change
                return _response(host, change(host.changes,gid,body))
            if op == "return" and body is not None and getattr(getattr(host,"changes",None),"commissioned",False):
                if not isinstance(body,dict) or set(body)!={"capsuleSha256","action","reason"}:
                    return 400, {"error": "capsuleSha256, action and reason required"}, "json"
                from .owner_return import decide
                return _response(host, decide(host.changes,gid,body))
            if op == "accept" and body is not None:
                if set(body) != {"capsuleSha256"}:
                    return 400, {"error": "capsuleSha256 required"}, "json"
                from .project_acceptance import accept
                return _response(host, accept(host, gid, body["capsuleSha256"]))
            if op == "verify" and (body is None or body == {}):
                from .project_verification import verify
                return 200, verify(host, gid, refresh=body is not None), "json"
            if op == "action" and body is not None:
                if set(body) != {"action"} or body["action"] not in ("pause", "resume"):
                    return 409, {"error": "该项目仅支持暂停和恢复，修订须另行授权"}, "json"
                return _response(host, host.control(gid, body["action"]))
            if body == {} and op in ("advance", "handoff"):
                run = host.advance if op == "advance" else host.handoff
                return _response(host, run(gid))
        return 404, {"error": "unsupported project operation"}, "json"
    except Refusal as exc:
        if str(exc) == "WORKSPACE_REPLIES_PENDING":
            return 409, {"error": "仍有成员正在回复，请先等待或停止回复，再切换工作区。", "pendingReplies": True}, "json"
        if str(exc) == "WORKSPACE_SWITCH_BUSY":
            return 409, {"error": "正在切换工作区。", "switchBusy": True}, "json"
        if str(exc)=="ENGINEERING_ORDER_LIMIT":
            return 409, {"error":"project order limit reached","orderLimitReached":True}, "json"
        if hasattr(host,"changes") and str(exc) in ("OWNER_GRANT_REVOKED","DEVELOPMENT_GRANT_REQUIRED"):
            return 403, {"error":"本次研发授权已停止，已关闭项目内容。", "grantStopped":True}, "json"
        if str(exc) in ("ORDER_ALREADY_CHOSEN", "REQUEST_ALREADY_BOUND"):
            return 403, {"error": "order already claimed"}, "json"
        return 403, {"error": "project access refused"}, "json"
    except KeyError:
        return 404, {"error": "workspace not found"}, "json"
    except NotApplicable as exc:
        return 409, {"error":str(exc),"textScope":True}, "json"
    except ValueError:
        return 409, {"error": "invalid or conflicting project request"}, "json"
    except Exception:
        # A host failure can include source paths or private record identifiers.
        return 503, {"error": "project state requires reconciliation"}, "json"
