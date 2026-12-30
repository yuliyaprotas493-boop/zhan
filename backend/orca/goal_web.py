"""Loopback-only owner console. No public listener or anonymous control API."""
import argparse; from functools import cache; import hmac
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json; import logging; import mimetypes
import os
from pathlib import Path
import re
import secrets
import stat
import sys
import threading
import time
from urllib.parse import urlsplit

sys.path.insert(0, str(Path(__file__).resolve().parent))
import mobile_goal as mobile
from review_receipt import review_receipt_view
import goal_planner
import goal_response
import owner_session
import resource_config
import goal_intake
import goal_schedule
import repository_workspace
import github_issue_queue
import stage_e_mount

mr = mobile.runner.mr
log = logging.getLogger(__name__)

@cache
def _warn_refresh():
    log.warning("Public model refresh failed; ranking may be unavailable")


def plan_view(result):
    return goal_response.plan_view(result, mr.org.SEATS)


def review_candidates(author_seat):
    return [{"id": sid, "label": mr.org.SEATS[sid][0]}
            for sid in mr.org.SEATS
            if mr.org.permits(sid, "review", author_seat=author_seat)]


def load_github_issue_policy(path, config_path):
    path = Path(path)
    if not path.is_absolute() or path.is_symlink() or not stat.S_ISREG(path.lstat().st_mode) or path.stat().st_mode & 0o077:
        raise ValueError("private regular webhook policy required")
    policy = json.loads(path.read_text())
    required = {"version", "source", "eventKind", "acceptNewIssues", "repository", "config", "channel", "authorization"}
    allowed = required | {"proposalTtlSeconds", "acceptIssueUpdates", "acceptIssueComments", "issueCommenterIds"}
    commenters = policy.get("issueCommenterIds") if isinstance(policy, dict) else None
    accept_updates = policy.get("acceptIssueUpdates", False) if isinstance(policy, dict) else False
    accept_comments = policy.get("acceptIssueComments", False) if isinstance(policy, dict) else False
    if (not isinstance(policy, dict) or not required <= set(policy) <= allowed
            or type(policy["version"]) is not int or policy["version"] != 1
            or policy["source"] != "github" or policy["eventKind"] != "issue"
            or policy["acceptNewIssues"] is not True or "eventObjectId" in policy or "deliveryCommit" in policy
            or not isinstance(policy["repository"], str)
            or not re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", policy["repository"])
            or policy["config"] != str(Path(config_path).resolve())
            or not isinstance(policy["channel"], str) or not policy["channel"]
            or type(policy.get("proposalTtlSeconds", 3600)) is not int
            or not 60 <= policy.get("proposalTtlSeconds", 3600) <= 604800
            or type(accept_updates) is not bool
            or "acceptIssueComments" in policy and type(accept_comments) is not bool
            or accept_updates and (policy.get("eventKind") != "issue"
            or policy.get("acceptNewIssues") is not True or "eventObjectId" in policy or "deliveryCommit" in policy)
            or accept_comments is True and (not isinstance(commenters, list) or not commenters
            or any(type(value) is not int or value < 1 for value in commenters)
            or len(set(commenters)) != len(commenters))
            or accept_comments is not True and "issueCommenterIds" in policy):
        raise ValueError("invalid GitHub issue policy")
    config = mobile.wake.read_config(config_path)
    mobile.ChannelTasks(config["db"]).get_channel(policy["channel"])
    goal_intake.request(policy, "github", "policy validation", mobile.time.time())
    if policy["authorization"]["expiresAt"] <= mobile.time.time():
        raise ValueError("expired GitHub issue policy")
    return policy


def load_linear_issue_policy(path, config_path):
    path = Path(path)
    if not path.is_absolute() or path.is_symlink() or not stat.S_ISREG(path.lstat().st_mode) or path.stat().st_mode & 0o077:
        raise ValueError("private regular webhook policy required")
    policy = json.loads(path.read_text())
    required = {"version", "source", "eventKind", "acceptNewIssues", "organization",
                "config", "channel", "authorization"}
    allowed = required | {"proposalTtlSeconds", "acceptIssueUpdates", "acceptIssueStatusUpdates",
                          "acceptIssueComments", "issueCommenterIds"}
    commenters = policy.get("issueCommenterIds") if isinstance(policy, dict) else None
    accept_comments = policy.get("acceptIssueComments", False) if isinstance(policy, dict) else False
    uuid_pattern = r"[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}"
    if (not isinstance(policy, dict) or not required <= set(policy) <= allowed
            or type(policy["version"]) is not int or policy["version"] != 1
            or policy["source"] != "linear" or policy["eventKind"] != "issue"
            or policy["acceptNewIssues"] is not True or "eventObjectId" in policy or "deliveryCommit" in policy
            or type(policy.get("acceptIssueUpdates", False)) is not bool
            or type(policy.get("acceptIssueStatusUpdates", False)) is not bool
            or "acceptIssueComments" in policy and type(accept_comments) is not bool
            or accept_comments is True and (not isinstance(commenters, list) or not 1 <= len(commenters) <= 500
            or any(not isinstance(value, str) or not re.fullmatch(uuid_pattern, value) for value in commenters)
            or len({value.casefold() for value in commenters}) != len(commenters))
            or accept_comments is not True and "issueCommenterIds" in policy
            or not isinstance(policy["organization"], str)
            or not re.fullmatch(r"[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}",
                                policy["organization"])
            or policy["config"] != str(Path(config_path).resolve())
            or not isinstance(policy["channel"], str) or not policy["channel"]
            or type(policy.get("proposalTtlSeconds", 3600)) is not int
            or not 60 <= policy.get("proposalTtlSeconds", 3600) <= 604800):
        raise ValueError("invalid Linear issue policy")
    config = mobile.wake.read_config(config_path)
    mobile.ChannelTasks(config["db"]).get_channel(policy["channel"])
    goal_intake.request(policy, "linear", "policy validation", mobile.time.time())
    if policy["authorization"]["expiresAt"] <= mobile.time.time():
        raise ValueError("expired Linear issue policy")
    return policy


def load_github_check_policy(path, config_path, repository):
    path = Path(path)
    if not path.is_absolute() or path.is_symlink() or not stat.S_ISREG(path.lstat().st_mode) or path.stat().st_mode & 0o077:
        raise ValueError("private regular webhook policy required")
    policy = json.loads(path.read_text())
    required = {"version", "source", "eventKind", "acceptFailedCheckRuns", "repository",
                "config", "channel", "goalId", "deliveryId", "deliveryCommit", "checkAppId", "authorization"}
    if (not isinstance(policy, dict) or not required <= set(policy) <= required | {"proposalTtlSeconds"}
            or type(policy["version"]) is not int or policy["version"] != 1
            or policy["source"] != "github" or policy["eventKind"] != "check_run"
            or policy["acceptFailedCheckRuns"] is not True or "eventObjectId" in policy
            or not isinstance(repository, str) or policy["repository"] != repository
            or not re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", policy["repository"])
            or policy["config"] != str(Path(config_path).resolve())
            or not isinstance(policy["channel"], str) or not policy["channel"]
            or not isinstance(policy["goalId"], str) or not policy["goalId"]
            or not isinstance(policy["deliveryId"], str) or not re.fullmatch(r"[0-9a-f]{64}", policy["deliveryId"])
            or not isinstance(policy["deliveryCommit"], str) or not re.fullmatch(r"[0-9a-f]{40}", policy["deliveryCommit"])
            or type(policy["checkAppId"]) is not int or policy["checkAppId"] < 1
            or type(policy.get("proposalTtlSeconds", 3600)) is not int
            or not 60 <= policy.get("proposalTtlSeconds", 3600) <= 604800):
        raise ValueError("invalid GitHub check-run policy")
    config = mobile.wake.read_config(config_path)
    mobile.ChannelTasks(config["db"]).get_channel(policy["channel"])
    import reviewed_git
    delivery = reviewed_git.export(config_path, policy["goalId"], policy["deliveryId"])
    if delivery["commit"] != policy["deliveryCommit"]:
        raise ValueError("check-run policy does not match the current reviewed delivery")
    goal_intake.request(policy, "github", "policy validation", mobile.time.time())
    if policy["authorization"]["expiresAt"] <= mobile.time.time():
        raise ValueError("expired GitHub check-run authorization")
    return policy


def load_github_review_policy(path, config_path, repository):
    path = Path(path)
    if not path.is_absolute() or path.is_symlink() or not stat.S_ISREG(path.lstat().st_mode) or path.stat().st_mode & 0o077:
        raise ValueError("private regular webhook policy required")
    policy = json.loads(path.read_text())
    required = {"version", "source", "eventKind", "acceptDeliveryFeedback", "repository", "config",
                "channel", "goalId", "deliveryId", "deliveryCommit", "pullNumber", "reviewerIds",
                "allowedPaths", "authorization"}
    if (not isinstance(policy, dict) or not required <= set(policy) <= required | {"proposalTtlSeconds"}
            or type(policy["version"]) is not int or policy["version"] != 1
            or policy["source"] != "github" or policy["eventKind"] != "pull_request_feedback"
            or policy["acceptDeliveryFeedback"] is not True or "eventObjectId" in policy
            or not isinstance(repository, str) or policy["repository"] != repository
            or not re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", policy["repository"])
            or policy["config"] != str(Path(config_path).resolve())
            or not isinstance(policy["channel"], str) or not policy["channel"]
            or not isinstance(policy["goalId"], str) or not policy["goalId"]
            or not isinstance(policy["deliveryId"], str) or not re.fullmatch(r"[0-9a-f]{64}", policy["deliveryId"])
            or not isinstance(policy["deliveryCommit"], str) or not re.fullmatch(r"[0-9a-f]{40}", policy["deliveryCommit"])
            or type(policy["pullNumber"]) is not int or policy["pullNumber"] < 1
            or not isinstance(policy["reviewerIds"], list) or not 1 <= len(policy["reviewerIds"]) <= 100
            or any(type(item) is not int or item < 1 for item in policy["reviewerIds"])
            or len(set(policy["reviewerIds"])) != len(policy["reviewerIds"])
            or not isinstance(policy["allowedPaths"], list) or not 1 <= len(policy["allowedPaths"]) <= 500
            or any(not isinstance(item, str) or not item or len(item) > 1024 or "\x00" in item
                   or item.startswith("/") or "\\" in item or ".." in item.split("/")
                   for item in policy["allowedPaths"])
            or len(set(policy["allowedPaths"])) != len(policy["allowedPaths"])
            or type(policy.get("proposalTtlSeconds", 3600)) is not int
            or not 60 <= policy.get("proposalTtlSeconds", 3600) <= 604800):
        raise ValueError("invalid GitHub pull-request feedback policy")
    config = mobile.wake.read_config(config_path)
    mobile.ChannelTasks(config["db"]).get_channel(policy["channel"])
    import reviewed_git
    delivery = reviewed_git.export(config_path, policy["goalId"], policy["deliveryId"])
    if delivery["commit"] != policy["deliveryCommit"]:
        raise ValueError("review policy does not match the current reviewed delivery")
    goal_intake.request(policy, "github", "policy validation", mobile.time.time())
    if policy["authorization"]["expiresAt"] <= mobile.time.time():
        raise ValueError("expired GitHub review authorization")
    return policy


def load_mobile_intake_policy(path, policy):
    if policy is None:
        raise ValueError("mobile intake policy required")
    if isinstance(policy, dict):
        p = policy
    else:
        p = owner_session.read_policy(policy)
    if (not isinstance(p, dict) or p.get("config") != str(Path(path).resolve())
            or p.get("source") != "mobile" or not isinstance(p.get("channel"), str)
            or not p["channel"] or not isinstance(p.get("authorization"), dict)):
        raise ValueError("current mobile intake policy required")
    cfg = mobile.wake.read_config(path)
    mobile.ChannelTasks(cfg["db"]).get_channel(p["channel"])
    return p


def active_goal_status(store, db, registrations, channel, request_id, data_dir=None):
    if not isinstance(request_id, str) or not re.fullmatch(r"[0-9a-f]{64}", request_id):
        return None
    goal = goal_planner.existing_goal(store, request_id)
    if goal is None or goal.get("channel_id") != channel:
        return None
    row = next((item for item in registrations if item.get("id") == goal.get("id")), None)
    if row is None:
        return None
    try:
        if mobile.wake.authorization_digest(db, goal) != row.get("authorizationDigest"):
            return None
        status = mobile.runner.snapshot_status(store, goal["id"],
                                              mobile.runner.load_goal(store, goal["id"]), db=db, data_dir=data_dir)
    except (KeyError, OSError, TypeError, ValueError):
        return None
    phase = status.get("phase")
    if phase not in {"ready", "waiting", "blocked", "deadline_reached", "waiting_user_acceptance",
                     "user_accepted", "completed", "cancelled", "failed", "paused"}:
        return None
    return {"id": goal["id"], "phase": phase}


def _manual_proposal(record):
    return (isinstance(record, dict) and "delegationBinding" not in record
            and goal_planner.goal_origin.known_plan(record))


def dispatch(path, policy, body, repository=None, *, github_issue_queue_path=None,
             github_check_run_queue_path=None, github_review_queue_path=None, linear_issue_queue_path=None,
             linear_issue_policy=None, schedule_registry_path=None, repository_workspace_source=None):
    cfg = mobile.wake.read_config(path)
    db, data = cfg["db"], Path(cfg["dataDir"])
    action = body["action"]
    if action == "issue_queue_status":
        if github_issue_queue_path is None:
            return {"enabled": False}
        return {"enabled": True, "counts": github_issue_queue.status(github_issue_queue_path)}
    if action == "check_run_queue_status":
        if github_check_run_queue_path is None:
            return {"enabled": False}
        return {"enabled": True, "counts": github_issue_queue.status(github_check_run_queue_path)}
    if action == "review_queue_status":
        if github_review_queue_path is None:
            return {"enabled": False}
        return {"enabled": True, "counts": github_issue_queue.status(github_review_queue_path)}
    if action == "linear_issue_queue_status":
        if linear_issue_queue_path is None:
            return {"enabled": False}
        return {"enabled": True, "counts": github_issue_queue.status(linear_issue_queue_path)}
    if action == "intake_ticket_history":
        if set(body) != {"action", "queue", "source", "itemId"}:
            raise ValueError("invalid ticket history request")
        queue_paths = {"github_issues": github_issue_queue_path,
                       "linear_issues": linear_issue_queue_path}
        queue_name = body["queue"]
        queue_path = queue_paths.get(queue_name)
        source = "linear" if queue_name == "linear_issues" else "github"
        if queue_path is None or body["source"] != source:
            raise ValueError("ticket history queue unavailable")
        inbox = dispatch(path, policy, {"action": "intake_inbox"}, repository,
                         github_issue_queue_path=github_issue_queue_path,
                         github_check_run_queue_path=github_check_run_queue_path,
                         github_review_queue_path=github_review_queue_path,
                         linear_issue_queue_path=linear_issue_queue_path,
                         linear_issue_policy=linear_issue_policy,
                         schedule_registry_path=schedule_registry_path,
                         repository_workspace_source=repository_workspace_source)
        item_id = body["itemId"]
        if not isinstance(item_id, str) or not any(
                item.get("queue") == queue_name and item.get("id") == item_id
                for item in inbox.get("items", [])):
            raise ValueError("ticket history item unavailable")
        return github_issue_queue.ticket_history(
            queue_path, queue_name, source, item_id,
            policy=linear_issue_policy if source == "linear" else None)
    if action == "intake_inbox":
        if set(body) != {"action"}:
            raise ValueError("invalid intake inbox request")
        sources = (("github_issues", "github", github_issue_queue_path),
                   ("github_check_runs", "github", github_check_run_queue_path),
                   ("github_pr_feedback", "github", github_review_queue_path),
                   ("linear_issues", "linear", linear_issue_queue_path))
        enabled = any(queue_path is not None for _, _, queue_path in sources)
        if not enabled:
            return {"enabled": False, "items": [], "limit": github_issue_queue.INBOX_MAX_ITEMS}
        items = []
        for queue_name, source, queue_path in sources:
            if queue_path is not None:
                if source == "linear" and linear_issue_policy is not None:
                    items.extend(github_issue_queue.recent(queue_path, queue_name, source,
                                                          policy=linear_issue_policy))
                else:
                    items.extend(github_issue_queue.recent(queue_path, queue_name, source))
        items.sort(key=lambda item: (item["receivedAt"] or 0, item["queue"], item["id"]), reverse=True)
        issue_proposals = {}
        for item in items:
            if (item.get("kind") in ("issue", "issue_update")
                    and type(item.get("sourceIssueId")) is int
                    and isinstance(item.get("proposalRequest"), str)):
                # Items are newest-first, so retain the latest processed proposal per GitHub Issue.
                issue_proposals.setdefault(item["sourceIssueId"], item["proposalRequest"])
        linear_issue_proposals = {}
        for item in items:
            if (item.get("kind") in ("linear_issue", "linear_issue_update")
                    and isinstance(item.get("sourceLinearIssueId"), str)
                    and isinstance(item.get("proposalRequest"), str)):
                # Items are newest-first, so retain the latest processed proposal per Linear Issue.
                linear_issue_proposals.setdefault(item["sourceLinearIssueId"], item["proposalRequest"])
        for item in items:
            source_issue_id = item.pop("sourceIssueId", None)
            source_linear_issue_id = item.pop("sourceLinearIssueId", None)
            if (item.get("source") == "linear"
                    and re.fullmatch(github_issue_queue.LINEAR_UUID_PATTERN, item.get("reference", ""))):
                item["reference"] = ""
            if item.get("kind") == "issue_status":
                related = issue_proposals.get(source_issue_id)
                if related is not None:
                    item["relatedProposalRequest"] = related
            elif item.get("kind") == "linear_issue_status":
                related = linear_issue_proposals.get(source_linear_issue_id)
                if related is not None:
                    item["relatedProposalRequest"] = related
        visible = items[:github_issue_queue.INBOX_MAX_ITEMS]
        if policy is not None:
            try:
                channel = load_mobile_intake_policy(path, policy)["channel"]
            except (OSError, ValueError):
                channel = None
            if channel is not None:
                store = mobile.ChannelTasks(db)
                for item in visible:
                    linked = active_goal_status(store, db, cfg.get("goals", []), channel,
                                                item.get("proposalRequest") or
                                                item.get("relatedProposalRequest"), cfg["dataDir"])
                    if linked is not None:
                        item["activeGoal"] = linked
        return {"enabled": True, "items": visible,
                "limit": github_issue_queue.INBOX_MAX_ITEMS}
    if action == "schedule_list":
        if schedule_registry_path is None:
            return {"enabled": False, "schedules": []}
        result = goal_schedule.list_schedules(schedule_registry_path)
        result["enabled"] = (policy is not None and
                             goal_schedule.policy_available(policy, path))
        return result
    if action == "schedule_workspace":
        if (schedule_registry_path is None or set(body) != {"action", "scheduleId", "operation"}
                or body["operation"] not in ("list", "create", "recover")):
            raise ValueError("invalid schedule workspace request")
        schedules = goal_schedule.list_schedules(schedule_registry_path)["schedules"]
        selected = next((item for item in schedules if item["id"] == body["scheduleId"]), None)
        if selected is None or not selected.get("repository"):
            raise ValueError("schedule with a repository scope is required")
        return repository_workspace.workspace_for_schedule(
            data, repository_workspace_source, repository, selected["id"],
            selected["repository"], body["operation"])
    if action == "schedule_create":
        if schedule_registry_path is None or policy is None:
            raise ValueError("schedule intake unavailable")
        required = {"action", "prompt", "startAt", "intervalSeconds", "count"}
        if set(body) not in (required, required | {"repository"}):
            raise ValueError("invalid schedule request")
        intake = goal_schedule.load_policy(policy, path)
        return goal_schedule.create(schedule_registry_path, intake, prompt=body["prompt"],
                                    start_at=body["startAt"], interval_seconds=body["intervalSeconds"],
                                    count=body["count"], repository=body.get("repository"))
    if action == "schedule_pause":
        if schedule_registry_path is None or set(body) != {"action", "scheduleId"}:
            raise ValueError("invalid schedule pause request")
        return goal_schedule.pause(schedule_registry_path, body["scheduleId"])
    if action == "schedule_resume":
        if (schedule_registry_path is None or policy is None
                or set(body) != {"action", "scheduleId"}):
            raise ValueError("schedule resume unavailable")
        intake = goal_schedule.load_policy(policy, path)
        return goal_schedule.resume(schedule_registry_path, body["scheduleId"], intake)
    if action == "schedule_disable":
        if schedule_registry_path is None or set(body) != {"action", "scheduleId"}:
            raise ValueError("invalid schedule disable request")
        return goal_schedule.disable(schedule_registry_path, body["scheduleId"])
    if action in ("memory_read", "memory_save"):
        fields = {"action", "id", "seat"} if action == "memory_read" else {
            "action", "id", "seat", "content", "expectedDigest", "expectedScope"}
        if set(body) not in (fields, fields | {"document"}):
            raise ValueError("invalid memory request")
        intake = load_mobile_intake_policy(path, policy)
        if not isinstance(body["seat"], str) or body["seat"] not in mr.org.SEATS:
            raise ValueError("unknown memory seat")
        import seat_files
        document = body.get("document", "MEMORY.md")
        if action == "memory_read":
            return seat_files.read_curated_memory(cfg, intake["channel"], body["seat"], document)
        return seat_files.save_curated_memory(cfg, intake["channel"], body["seat"],
                                               body["content"], body["expectedDigest"], body["expectedScope"],
                                               document)
    if action == "list":
        store = mobile.ChannelTasks(db)
        goals = []
        for row in cfg["goals"]:
            try:
                root = store.get_task(row["id"])
                if mobile.wake.authorization_digest(db, root) != row["authorizationDigest"]:
                    raise ValueError
                goals.append(dict(id=row["id"], title=root["goalContract"]["contract"]["objective"]))
            except Exception:
                goals.append(dict(id=row["id"], title="登记已变化，请核对", disabled=True))
        intake = None
        if policy:
            p = load_mobile_intake_policy(path, policy)
            import seat_files
            memory_list = seat_files.list_memories(cfg, p["channel"], p.get("memories", {}))
            soul_list = seat_files.list_curated(cfg, p["channel"], p.get("souls", {}), "SOUL.md")
            intake = dict(adviceOnly=p.get("decision", {}).get("mode") in ("discuss", "suggest"), slots=p.get("mobileFiles"), imagesEnabled=p.get("mobileImages") is True, objective=p["authorization"]["objective"],
                          bounds=p["authorization"]["boundaries"], limit=p["authorization"]["maxDispatches"],
                          subscription=p["authorization"].get("allowSubscription", False),
                          memoryChoices=memory_list["items"], memoriesTruncated=memory_list["truncated"],
                          soulChoices=soul_list["items"], soulsTruncated=soul_list["truncated"],
                          memorySeats=sorted(mr.org.SEATS),
                          memoryScopes={seat: seat_files.curated_scope(cfg, p["channel"], seat)
                                        for seat in mr.org.SEATS},
                          soulScopes={seat: seat_files.curated_scope(cfg, p["channel"], seat, "SOUL.md")
                                      for seat in mr.org.SEATS},
                          selectedMemories=p.get("memories", {}), selectedSouls=p.get("souls", {}))
        return dict(goals=goals, intake=intake)
    if action == "route_refresh_evidence":
        import public_model_data
        return public_model_data.refresh(data)
    if action == "route_probe":
        import seat_selection
        return seat_selection.probe(data, body["seat"], body["index"],
                                    expected_revision=body["revision"], allow_subscription=body.get("subscription") is True)
    if action == "route_assess":
        import seat_selection
        _, registry, _, revision = resource_config.snapshot(data,mr)
        if revision != body["revision"]:
            raise ValueError("resource snapshot changed")
        binding=registry["seats"][body["seat"]]["bindings"][body["index"]]
        seat_selection.assess(data,body["seat"],binding,body["invocation"],
                              body["quality"],body["cost"])
        return {"saved":True}
    if action in ("route_recommend", "route_order"):
        import seat_selection
        if action == "route_recommend":
            import public_model_data
            try:
                cache = json.loads((data / "public-model-data.json").read_text())
                refreshed = cache.get("fetchedAt", 0)
                if type(refreshed) not in (int, float) or not 0 <= mobile.time.time()-refreshed <= public_model_data.MAX_AGE:
                    public_model_data.refresh(data)
            except (OSError, ValueError, TypeError):
                try:
                    public_model_data.refresh(data)
                except Exception:
                    _warn_refresh()
        proposal = seat_selection.recommend(data, body["seat"], body["minimum"])
        if action == "route_order":
            if proposal["revision"] != body["revision"]:
                raise ValueError("resource snapshot changed")
            seat_selection.apply(data, body["seat"], body["minimum"], body["revision"], body["evidenceRevision"])
            return {"saved":True}
        return proposal
    if action in ("capacity", "promote", "workspace"):
        _, registry, _, revision = resource_config.snapshot(data, mr)
        if revision != body["revision"]:
            raise ValueError("resource snapshot changed")
        if action == "capacity":
            pool = dict(registry["agentPool"], maxConcurrent=body["limit"])
            resource_config.change(data,mr,revision,agent_pool=pool)
        elif action == "promote":
            seat = body["seat"]
            bindings = list(registry["seats"][seat]["bindings"])
            bindings.insert(0,bindings.pop(body["index"]))
            resource_config.change(data,mr,revision,seat=seat,bindings=bindings)
        else:
            import bot_continuity
            bot_continuity.workspace(data,body["seat"])
        return {"saved": True}
    if action == "proposal_source":
        if set(body) != {"action", "request"}:
            raise ValueError("invalid proposal source request")
        request_id = body["request"]
        if not isinstance(request_id, str) or not request_id or len(request_id) > 128:
            raise ValueError("invalid proposal request id")
        store = mobile.ChannelTasks(db)
        record = store._data.get("goalPlanning", {}).get(request_id)
        now = mobile.time.time()
        if (not _manual_proposal(record)
                or record.get("scope") != goal_planner.tt.scope_of(data)
                or goal_planner.existing_goal(store, request_id)
                or not goal_planner.current(store, record)
                or record.get("reviewDisposition", "pending") not in ("pending", "dismissed")
                or not isinstance(record.get("envelope"), dict)
                or type(record["envelope"].get("expiresAt")) not in (int, float)
                or record["envelope"]["expiresAt"] <= now):
            raise ValueError("proposal source is unavailable")
        if goal_planner.proposal(data, record).get("state") != "proposal_ready":
            raise ValueError("proposal source is unavailable")
        original = record["envelope"].get("originalInput")
        if not isinstance(original, str):
            raise ValueError("proposal source is unavailable")
        try:
            raw = original.encode("utf-8")
        except UnicodeEncodeError as exc:
            raise ValueError("proposal source is not valid Unicode") from exc
        limit = 16384
        return {"text": raw[:limit].decode("utf-8", "ignore"),
                "bytes": len(raw), "truncated": len(raw) > limit}
    if action in ("proposal_dismiss", "proposal_restore"):
        if set(body) != {"action", "request", "digest"}:
            raise ValueError("invalid proposal review request")
        request_id, expected_digest = body["request"], body["digest"]
        if (not isinstance(request_id, str) or not request_id or len(request_id) > 128
                or not isinstance(expected_digest, str) or not re.fullmatch(r"[0-9a-f]{64}", expected_digest)):
            raise ValueError("invalid proposal review identity")
        with goal_planner.mr.lock(goal_planner.tt.task_lock(db, "planning:" + request_id)):
            store = mobile.ChannelTasks(db)
            record = store._data.get("goalPlanning", {}).get(request_id)
            now = mobile.time.time()
            if (not _manual_proposal(record)
                    or record.get("scope") != goal_planner.tt.scope_of(data)
                    or goal_planner.existing_goal(store, request_id)
                    or not goal_planner.current(store, record)
                    or not isinstance(record.get("envelope"), dict)
                    or type(record["envelope"].get("expiresAt")) not in (int, float)
                    or record["envelope"]["expiresAt"] <= now):
                raise ValueError("proposal is unavailable for review")
            result = goal_planner.proposal(data, record)
            if result.get("state") != "proposal_ready" or result.get("proposalDigest") != expected_digest:
                raise ValueError("proposal changed; refresh before review")
            disposition = record.get("reviewDisposition", "pending")
            expected_state, next_state = (("pending", "dismissed") if action == "proposal_dismiss"
                                          else ("dismissed", "pending"))
            if disposition != expected_state:
                raise ValueError("proposal review state changed")
            record["reviewDisposition"] = next_state
            store.save()
        return {"state": next_state}
    if action == "proposals":
        store = mobile.ChannelTasks(db)
        items = []
        dismissed = []
        for rid, record in store._data.get("goalPlanning", {}).items():
            if (not _manual_proposal(record) or record["scope"] != goal_planner.tt.scope_of(data)
                    or goal_planner.existing_goal(store, rid)
                    or not goal_planner.current(store, record)
                    or record["envelope"]["expiresAt"] <= mobile.time.time()):
                continue
            disposition = record.get("reviewDisposition", "pending")
            if disposition not in ("pending", "dismissed"):
                continue
            proposal = goal_planner.proposal(data,record)
            if proposal["state"] == "proposal_ready":
                contract = proposal["contract"]
                item = dict(**plan_view(proposal),request=rid,reviewDisposition=disposition,
                            subscription=contract.get("allowSubscription",False),
                            limit=contract["maxDispatches"],bounds=contract["boundaries"],acceptance=contract["acceptance"])
                (items if disposition == "pending" else dismissed).append(item)
        return {"items":items,"dismissed":dismissed}
    if action == "enroll":
        if not any(p["request"]==body["request"] and p["digest"]==body["digest"]
                   for p in dispatch(path,policy,{"action":"proposals"})["items"]):
            raise ValueError("stale proposal")
        return mobile.wake.activate_plan(path,body["request"],body["digest"],auto_review=False)
    if action == "resources":
        import muse_space
        status = resource_config.status(data, mr)
        status["supervisor"] = muse_space.overview(db, data)
        for seat in status["seats"]:
            seat["workspace"] = (data / "bot-workspaces" / seat["id"]).is_dir()
        return status
    if action in ("plan", "activate", "advice") and policy:
        p = owner_session.read_policy(policy)
        if (p["config"] != str(path) or p["source"] != "mobile"
                or action == "advice" and p.get("decision", {}).get("mode") not in ("discuss", "suggest")):
            raise ValueError("mobile intake scope changed")
        command = "plan" if action != "activate" else "activate " + body["digest"]
        memories = body.get("memories", {})
        if not isinstance(memories, dict):
            raise ValueError("invalid mobile memory selection")
        result = goal_intake.process(policy, command, body["text"], memories=memories,
                                     souls=body.get("souls"))
        return plan_view(result) if action != "activate" else result
    row = next(r for r in cfg["goals"] if r["id"] == body["id"])
    gid = row["id"]
    if action in ("decision-choice", "decision-feedback", "decision-reveal", "decision-recover"):
        from decision_host import respond
        return respond(path, cfg, row, body)
    if action in ("memory-correct", "memory-withdraw", "memory-list"):
        from owner_controls import manage
        return manage(path, cfg, row, body)
    if action in ("apply", "revise", "handoff_step", "request_repair", "review_step", "review_artifact"):
        current, _, _, _ = mobile._access(path, gid, row["authorizationDigest"], readonly=True)
        if "delegation" in row or not mobile.wake.enrollment_matches(current, cfg, row):
            raise ValueError("delegated or changed plan requires new authorization")
    if action == "request_repair":
        required = {"action", "id", "step", "revision", "digest"}
        if (set(body) != required or not isinstance(body["step"], str)
                or not 1 <= len(body["step"]) <= 64 or type(body["revision"]) is not int
                or not isinstance(body["digest"], str)
                or not re.fullmatch(r"[0-9a-f]{64}", body["digest"])):
            raise ValueError("invalid manual repair request")
        store = mobile.ChannelTasks(db)
        root, goal, children = mobile.runner.load_goal(store, gid)
        if mobile.wake.authorization_digest(db, root) != row["authorizationDigest"]:
            raise ValueError("goal authorization changed")
        task = next((t for t in children if t["goalStep"]["key"] == body["step"]), None)
        if (task is None or task["revision"] != body["revision"] or task["state"] != "paused"
                or (task.get("textExecution") or {}).get("status") != "review_rejected"
                or (task.get("textExecution") or {}).get("outputDigest") != body["digest"]):
            raise ValueError("rejected step or artifact is stale or unavailable")

        def repair_guard():
            current_config = mobile.wake.read_config(path)
            if not mobile.wake.enrollment_matches(current_config, cfg, row):
                return False
            current_root = mobile.ChannelTasks(db).get_task(gid)
            return mobile.wake.authorization_digest(db, current_root) == row["authorizationDigest"]

        import goal_review
        repaired = goal_review.request_manual_repair(db, data, task["id"],
            expected_revision=body["revision"], output_digest=body["digest"],
            limit=row["repairLimit"], authorization_guard=repair_guard)
        return {"state": repaired["state"], "revision": repaired["revision"],
                "repairCount": len(repaired.get("textAttemptHistory", []))}
    if action in ("review_artifact", "review_step"):
        required = {"action", "id", "step", "revision", "digest"}
        expected = required if action == "review_artifact" else required | {"reviewer", "decision", "evidence"}
        if (set(body) != expected or not isinstance(body["step"], str)
                or not 1 <= len(body["step"]) <= 64 or type(body["revision"]) is not int
                or not isinstance(body["digest"], str)
                or not re.fullmatch(r"[0-9a-f]{64}", body["digest"])):
            raise ValueError("invalid step review request")
        store = mobile.ChannelTasks(db)
        root, goal, children = mobile.runner.load_goal(store, gid)
        if mobile.wake.authorization_digest(db, root) != row["authorizationDigest"]:
            raise ValueError("goal authorization changed")
        task = next((t for t in children if t["goalStep"]["key"] == body["step"]), None)
        if task is None:
            raise ValueError("unknown goal step")
        run = task.get("textExecution") or {}
        if (task["revision"] != body["revision"] or task["state"] not in ("queued", "waiting")
                or run.get("status") != "review_required" or run.get("outputDigest") != body["digest"]):
            raise ValueError("step review is stale or unavailable")

        def review_guard():
            current_config, live_row, _, _ = mobile._access(path, gid, row["authorizationDigest"], readonly=True)
            return "delegation" not in live_row and mobile.wake.enrollment_matches(current_config, cfg, row)

        import task_text
        if action == "review_artifact":
            with mr.lock(task_text.task_lock(db, task["id"])):
                if not review_guard():
                    raise ValueError("goal authorization changed")
                live = mobile.ChannelTasks(db)
                current = live.get_task(task["id"])
                if (current["revision"] != body["revision"]
                        or current.get("textExecution", {}).get("status") != "review_required"
                        or current["textExecution"].get("outputDigest") != body["digest"]):
                    raise ValueError("step review is stale or unavailable")
                output = task_text.read_output(data, current, live)
                if not review_guard():
                    raise ValueError("goal authorization changed")
            return {"goalId": gid, "step": body["step"], "revision": body["revision"],
                    "digest": body["digest"], "output": output,
                    "reviewers": review_candidates(current["owner"])}
        evidence = body["evidence"]
        if (body["decision"] not in ("approve", "reject") or not isinstance(body["reviewer"], str)
                or not isinstance(evidence, str)
                or not evidence.strip() or len(evidence.encode("utf-8")) > 16384
                or body["reviewer"] not in {candidate["id"] for candidate in review_candidates(task["owner"])}):
            raise ValueError("invalid manual review decision")
        reviewed = task_text.review_task(db, data, task["id"], reviewer=body["reviewer"],
            output_digest=body["digest"], approved=body["decision"] == "approve",
            evidence=evidence, expected_revision=body["revision"], authorization_guard=review_guard)
        return {"state": reviewed["textExecution"]["status"], "revision": reviewed["revision"]}
    if action == "handoff_step":
        required = {"action", "id", "step", "targetSeat", "planRevision", "taskRevision",
                    "expectedSnapshot", "evidence"}
        if (set(body) != required or not isinstance(body["step"], str)
                or not 1 <= len(body["step"]) <= 64
                or not isinstance(body["targetSeat"], str) or body["targetSeat"] not in mr.org.SEATS
                or type(body["planRevision"]) is not int or type(body["taskRevision"]) is not int
                or not isinstance(body["expectedSnapshot"], str)
                or not re.fullmatch(r"[0-9a-f]{64}", body["expectedSnapshot"])
                or not isinstance(body["evidence"], str)):
            raise ValueError("invalid goal step handoff request")

        def handoff_guard():
            current_config = mobile.wake.read_config(path)
            return mobile.wake.enrollment_matches(current_config, cfg, row)

        with goal_planner.mr.lock(goal_planner.tt.task_lock(db, gid)):
            if not handoff_guard():
                raise ValueError("goal authorization changed")
            store = mobile.ChannelTasks(db)
            root, goal, _ = mobile.runner.load_goal(store, gid)
            if mobile.wake.authorization_digest(db, root) != row["authorizationDigest"]:
                raise ValueError("goal authorization changed")
            updated = store.handoff_goal_step(gid, step_key=body["step"],
                target_seat=body["targetSeat"], expected_snapshot=body["expectedSnapshot"],
                expected_plan_revision=body["planRevision"],
                expected_step_revision=body["taskRevision"], evidence=body["evidence"])
        return {"step": body["step"], "seat": body["targetSeat"],
                "planRevision": updated["goalContract"].get("planRevision", 1)}
    if action in ("bundle", "draft") or (action == "worktree" and body.get("operation") == "create"):
        mobile.require_delivery(path, cfg, row, body.get("delivery"))
    if action == "worktree":
        if set(body) != {"action", "id", "delivery", "operation"}:
            raise ValueError("invalid worktree request")
        import engineering_worktree
        return engineering_worktree.manage(path, gid, body["delivery"], body["operation"])
    def invoke(command):
        return mobile.execute(path, gid, row["authorizationDigest"], command, owner=True)
    if action == "command":
        return invoke(body["command"])
    if action == "detail":
        sync, store, loaded, report, proof = mobile.owner_sync(path, gid, row["authorizationDigest"])
    else:
        sync = invoke("sync")
    if action == "advance":
        if sync["status"]["revision"] != body["revision"] or sync["planRevision"] != body["plan"]:
            raise ValueError("stale goal")
        report = mobile.wake.advance_goal(cfg,row,config_path=path,manual_repair_dispatch=True)
        return {"states":[a["state"] for a in report.get("actions",[])]}
    if action == "detail":
        root, goal, children = loaded
        if not mobile.wake.enrollment_matches(mobile.wake.read_config(path), cfg, row):
            raise ValueError
        contract = goal["contract"]
        plan_by_key = {step["key"]: step for step in contract["steps"]}
        channel = store.get_channel(root["channel_id"])
        handoff_active = ("intentOwner" not in goal and root["state"] in ("queued", "waiting")
                          and contract["expiresAt"] > mobile.time.time()
                          and goal.get("digest") == goal_planner.gc.digest(contract)
                          and goal.get("channelBriefDigest") == goal_planner.gc.digest(channel["instructions"]))
        states = {s["id"]: s["state"] for s in report["steps"]}
        positions = {t["id"]: i for i, t in enumerate(children, 1)}
        steps = []
        for t in children:
            execution = t.get("textExecution") or {}
            manual_repair_eligible = t["state"] == "paused" and mobile.runner.gc.manual_repair_blocker(store, t, row["repairLimit"]) is None
            step_plan = plan_by_key.get(t["goalStep"]["key"])
            handoff_seats = []
            if (handoff_active and step_plan is not None and t["state"] == "queued"
                    and not goal_planner.gc.frozen_step(store, t)):
                department = t["owner"].split(".", 1)[0]
                handoff_seats = [dict(id=seat, label=f"{mr.org.SEATS[seat][0]} · {seat}")
                    for seat in mr.org.SEATS
                    if seat != t["owner"] and seat.split(".", 1)[0] == department
                    and seat in channel["members"] and mr.org.permits(seat, step_plan["action"])]
            steps.append(goal_response.detail_step(
                t, mr.org.SEATS[t["owner"]][0], states[t["id"]], handoff_seats,
                manual_repair_eligible, review_receipt_view(execution), positions))
        if "delegation" in row:
            for item in steps:
                item.update(reviewPending=False, handoffEligible=False, manualRepairEligible=False)
        from owner_brief import project
        brief = project(cfg, row, loaded, sync)
        mobile.confirm_read(path, cfg, row, store, loaded, proof, phase=report["phase"])
        return dict(**sync, brain=brief, delegated="delegation" in row, steps=steps, handoffSnapshot=report["planSnapshot"],
                    title=contract["objective"], bounds=contract["boundaries"],
                    acceptance=contract["acceptance"], autoReview=row["autoReview"], repairLimit=row["repairLimit"],
                    replanLimit=row.get("replanLimit",0), lanes=cfg.get("stepParallelism",1),
                    repository=repository, engineering="engineering" in row, subscription=contract.get("allowSubscription", False))
    if action == "revision":
        return plan_view(goal_planner.replan_status(db,data,gid))
    if action == "revise" and "engineering" not in row:
        def guard(*_):
            return mobile.wake.enrollment_matches(mobile.wake.read_config(path), cfg, row)
        return plan_view(goal_planner.replan(db,data,gid,body["reason"],automatic_guard=guard))
    if action == "apply" and "engineering" not in row:
        return goal_planner.apply_replan(db,data,gid,body["revision"],body["digest"])
    if action == "pair":
        import mobile_pair
        return {"entry":mobile_pair.entry(str(path),gid,body["publicKey"],owner=body.get("owner") is True)}
    if action == "draft" and repository and repository == body["repository"]:
        import reviewed_git
        result = reviewed_git.export(path,gid,body["delivery"],repository=repository,expected_commit=body["commit"])
        return {"url":result["draft"]}
    if action == "bundle":
        import reviewed_git
        result = reviewed_git.export(path,gid,body["delivery"])
        return {"commit": result["commit"], "base": result["base"]}
    raise ValueError("unsupported action")


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def reply(self, code, data, mime="application/json"):
        self.send_response(code)
        self.send_header("Content-Type", mime)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control","no-store")
        self.send_header("X-Content-Type-Options","nosniff")
        self.send_header("Content-Security-Policy","default-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' blob: data:; frame-ancestors 'none'; object-src 'none'; base-uri 'none'")
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        if stage_e_mount.handle_get(self): return
        name = urlsplit(self.path).path
        root = self.server.dist
        file = (root / ("index.html" if name == "/" else name.lstrip("/"))).resolve()
        if (not file.is_file() or not (file == root/"index.html" or file.is_relative_to(root/"assets"))):
            return self.reply(404,b"{}")
        self.reply(200,file.read_bytes(),mimetypes.guess_type(file)[0] or "application/octet-stream")

    def github_event(self, kind):
        if kind == "issue":
            policy = getattr(self.server, "github_issue_policy", None)
            queue_path = getattr(self.server, "github_issue_queue", None)
            event_headers, route = ("issues", "issue_comment"), "/hooks/github/issues"
        elif kind == "check_run":
            policy = getattr(self.server, "github_check_run_policy", None)
            queue_path = getattr(self.server, "github_check_run_queue", None)
            event_header, route = "check_run", "/hooks/github/check-runs"
        else:
            policy = getattr(self.server, "github_review_policy", None)
            queue_path = getattr(self.server, "github_review_queue", None)
            event_headers, route = ("pull_request_review", "pull_request_review_comment"), "/hooks/github/reviews"
        if kind == "issue":
            event_headers = ("issues", "issue_comment") if policy and policy.get("acceptIssueComments") is True else ("issues",)
        elif kind == "check_run":
            event_headers = ("check_run",)
        if policy is None:
            return self.reply(404, b'{"error":"not_found"}')
        if self.path != route or queue_path is None:
            return self.reply(404, b'{"error":"not_found"}')
        if self.headers.get_content_type() != "application/json":
            return self.reply(415, b'{"error":"event_not_accepted"}')
        try:
            n = int(self.headers.get("Content-Length", "0"))
        except ValueError:
            return self.reply(400, b'{"error":"event_not_accepted"}')
        if not 0 < n <= 65536:
            return self.reply(413, b'{"error":"event_not_accepted"}')
        try:
            self.connection.settimeout(12)
            raw = self.rfile.read(n)
            if len(raw) != n:
                raise ValueError
            from issue_event import verify
            received_at = time.time()
            secret = self.server.github_event_secret
            signature = self.headers.get("X-Hub-Signature-256", "")
            event_name = self.headers.get("X-GitHub-Event", "")
            if event_name not in event_headers:
                raise ValueError
            verified = verify(policy, raw, secret=secret, signature=signature, event_name=event_name,
                              now=received_at,
                              allow_ignored=(event_name == "issue_comment"
                                             or event_name == "issues"
                                             and policy.get("acceptIssueUpdates") is not True))
            if event_name == "issue_comment":
                event = json.loads(verified)
                issue = event.get("issue")
                comment = event.get("comment")
                user = comment.get("user") if isinstance(comment, dict) else None
                commenter_ids = policy.get("issueCommenterIds", [])
                if (event.get("action") != "created" or not isinstance(issue, dict)
                        or "pull_request" in issue or not isinstance(user, dict)
                        or type(user.get("id")) is not int or user["id"] not in commenter_ids):
                    return self.reply(200, b'{"accepted":false,"ignored":true}')
            elif event_name == "issues":
                event = json.loads(verified)
                if event.get("action") == "edited" and policy.get("acceptIssueUpdates") is not True:
                    return self.reply(200, b'{"accepted":false,"ignored":true}')
        except Exception:
            return self.reply(403, b'{"error":"event_not_accepted"}')
        try:
            state = github_issue_queue.enqueue(queue_path, policy, raw,
                                               signature, secret, event_name, now=received_at)
        except OverflowError:
            return self.reply(503, b'{"error":"event_queue_full"}')
        except ValueError:
            return self.reply(409, b'{"error":"event_conflict"}')
        except Exception:
            return self.reply(503, b'{"error":"event_unavailable"}')
        if state == "failed":
            return self.reply(503, b'{"error":"proposal_failed"}')
        self.reply(202, b'{"accepted":true}')

    def linear_event(self):
        policy = getattr(self.server, "linear_issue_policy", None)
        queue_path = getattr(self.server, "linear_issue_queue", None)
        route = "/hooks/linear/issues"
        if policy is None or queue_path is None or self.path != route:
            return self.reply(404, b'{"error":"not_found"}')
        if self.headers.get_content_type() != "application/json":
            return self.reply(415, b'{"error":"event_not_accepted"}')
        try:
            n = int(self.headers.get("Content-Length", "0"))
        except ValueError:
            return self.reply(400, b'{"error":"event_not_accepted"}')
        if not 0 < n <= 65536:
            return self.reply(413, b'{"error":"event_not_accepted"}')
        try:
            self.connection.settimeout(4)
            raw = self.rfile.read(n)
            if len(raw) != n:
                raise ValueError
            signature = self.headers.get("Linear-Signature", "")
            import issue_event
            verify = issue_event.verify
            verified = verify(policy, raw, secret=self.server.linear_event_secret,
                              signature=signature, check_timestamp=False, allow_ignored=True)
            event = json.loads(verified)
            if self.headers.get("Linear-Event", "") != event.get("type"):
                raise ValueError("Linear event header mismatch")
            import issue_event
            is_create = event.get("type") == "Issue" and event.get("action") == "create"
            issue_update = event.get("type") == "Issue" and event.get("action") == "update"
            # linear 三件合批一次 spawn（加速Rust12 真实面）：
            # content/status 按 policy 开关条件入批、comment
            # 恒判，顺序同原逐条（content→status→comment，
            # status 语义错抛出后条不处理，外层 except 收敛
            # 403 同原口径）；仅一件时走原单判定不硬批。
            batch_calls = []
            if issue_update and policy.get("acceptIssueUpdates") is True:
                batch_calls.append(
                    ("linear_update_changes_content", event))
            if issue_update and policy.get("acceptIssueStatusUpdates") is True:
                batch_calls.append(
                    ("linear_issue_status_change", event))
            batch_calls.append(
                ("linear_comment_author_allowed", policy, event))
            if len(batch_calls) >= 2:
                batch_values = issue_event.judge_batch(batch_calls)
                value_by_kind = {
                    call[0]: value
                    for call, value in zip(batch_calls, batch_values)}
                is_content_update = bool(value_by_kind.get(
                    "linear_update_changes_content", False))
                is_status_update = value_by_kind.get(
                    "linear_issue_status_change") is not None
                is_comment = value_by_kind[
                    "linear_comment_author_allowed"]
            else:
                is_content_update = False
                is_status_update = False
                is_comment = issue_event.linear_comment_author_allowed(policy, event)
            is_update = is_content_update or is_status_update
            if not (is_create or is_update or is_comment):
                return self.reply(200, b'{"accepted":false,"ignored":true}')
        except Exception:
            return self.reply(403, b'{"error":"event_not_accepted"}')
        try:
            state = github_issue_queue.enqueue(queue_path, policy, raw, signature,
                                               self.server.linear_event_secret, None)
        except OverflowError:
            return self.reply(503, b'{"error":"event_queue_full"}')
        except github_issue_queue.EventRejected:
            return self.reply(403, b'{"error":"event_not_accepted"}')
        except github_issue_queue.EventConflict:
            return self.reply(409, b'{"error":"event_conflict"}')
        except ValueError:
            return self.reply(409, b'{"error":"event_conflict"}')
        except Exception:
            return self.reply(503, b'{"error":"event_unavailable"}')
        if state == "failed":
            return self.reply(503, b'{"error":"proposal_failed"}')
        self.reply(200, b'{"accepted":true}')

    @owner_session.bound
    def do_POST(self):
        if stage_e_mount.handle_post(self): return
        if self.path == "/hooks/github/issues":
            return self.github_event("issue")
        if self.path == "/hooks/github/check-runs":
            return self.github_event("check_run")
        if self.path == "/hooks/github/reviews":
            return self.github_event("review")
        if self.path == "/hooks/linear/issues":
            return self.linear_event()
        if urlsplit(self.path).path == "/api/goal-image":
            host = self.headers.get("Host", "")
            if (self.path != "/api/goal-image" or host.split(":")[0] not in ("localhost", "127.0.0.1")
                    or self.headers.get("Origin") != "http://" + host
                    or self.headers.get_content_type() not in ("image/png", "image/jpeg")
                    or not hmac.compare_digest(self.headers.get("Authorization", "").encode(), self.server.auth)):
                return self.reply(403, b"{}")
            try:
                n = int(self.headers.get("Content-Length", ""))
                if not 0 < n <= 4 * 1024 * 1024: return self.reply(413, b'{"error":"image_rejected"}')
                if self.server.policy is None: raise ValueError
                p = load_mobile_intake_policy(self.server.config, self.server.policy)
                if p.get("mobileImages") is not True: raise ValueError
                goal_intake.request(p, "mobile", "image upload", mobile.time.time())
                self.connection.settimeout(12)
                raw = self.rfile.read(n)
                if len(raw) != n: raise ValueError
                import mobile_images
                cfg_now = mobile.wake.read_config(self.server.config)
                data_dir = cfg_now["dataDir"]
                meta = mobile_images.upload(data_dir, mobile_images.authorization_scope(p["authorization"]), raw,
                                            self.headers.get_content_type(),
                                            expires_at=p["authorization"]["expiresAt"])
                return self.reply(200, json.dumps({"attachment":meta},separators=(",",":")).encode())
            except owner_session.Changed:
                return self.reply(412, b'{"error":"workspace_changed"}')
            except Exception:
                return self.reply(409, b'{"error":"image_rejected"}')
        host = self.headers.get("Host","")
        if (self.path != "/api/goal-control" or host.split(":")[0] not in ("localhost","127.0.0.1")
                or self.headers.get("Origin") != "http://" + host
                or self.headers.get_content_type() != "application/json"
                or not hmac.compare_digest(self.headers.get("Authorization","").encode(), self.server.auth)):
            return self.reply(403,b"{}")
        # 错误分类（外审修复2）：请求体格式错 400、业务校验/冲突 409、
        # 服务端故障 500+日志，不再全伪装成 refresh_required。
        try:
            n = int(self.headers["Content-Length"])
            if not 0 < n <= 300000:
                raise ValueError("bad content length")
            self.connection.settimeout(12)
            request = json.loads(self.rfile.read(n))
        except (ValueError, KeyError, TypeError, OSError):
            # 含 Content-Length 缺失 int(None) 的 TypeError，不崩断连。
            return self.reply(400, b'{"error":"invalid_request"}')
        try:
            github_queue_path = (getattr(self.server, "github_issue_queue", None)
                                 if getattr(self.server, "github_issue_policy", None) is not None else None)
            check_run_queue_path = (getattr(self.server, "github_check_run_queue", None)
                                    if getattr(self.server, "github_check_run_policy", None) is not None else None)
            review_queue_path = (getattr(self.server, "github_review_queue", None)
                                 if getattr(self.server, "github_review_policy", None) is not None else None)
            linear_queue_path = (getattr(self.server, "linear_issue_queue", None)
                                 if getattr(self.server, "linear_issue_policy", None) is not None else None)
            schedule_path = getattr(self.server, "schedule_registry", None)
            result = owner_session.invoke(self, dispatch, self.server.config, self.server.policy, request,
                              self.server.repository, github_issue_queue_path=github_queue_path,
                              github_check_run_queue_path=check_run_queue_path,
                              github_review_queue_path=review_queue_path,
                              linear_issue_queue_path=linear_queue_path,
                              linear_issue_policy=getattr(self.server, "linear_issue_policy", None),
                              schedule_registry_path=schedule_path,
                              repository_workspace_source=getattr(self.server, "repository_workspace_source", None))
        except owner_session.Changed:
            return self.reply(412, b'{"error":"workspace_changed"}')
        except Exception as exc:
            import seat_files
            if isinstance(exc, seat_files.MemoryConflict):
                log.warning("goal-control memory conflict: %s", exc)
                return self.reply(409,b'{"error":"memory_conflict"}')
            if isinstance(exc, (ValueError, KeyError, TypeError, StopIteration)):
                # dispatch 的业务校验/未知 id/版本冲突（既有前端契约 refresh_required）；
                # 裸内建异常也可能掩盖内部故障，409 必须留日志不静默（刑部条件2）。
                log.warning("goal-control business rejection %s: %s",
                            type(exc).__name__, exc)
                return self.reply(409,b'{"error":"refresh_required"}')
            try:
                import channel_tasks
                business = (channel_tasks.NotFoundError,
                            channel_tasks.ValidationError,
                            channel_tasks.InvalidTransitionError,
                            channel_tasks.BlockedError,
                            channel_tasks.PartialApprovalError,
                            channel_tasks.RevisionConflictError)
            except Exception:
                business = ()
            if business and isinstance(exc, business):
                log.warning("goal-control business rejection %s: %s",
                            type(exc).__name__, exc)
                return self.reply(409,b'{"error":"refresh_required"}')
            log.exception("goal-control dispatch failed")
            return self.reply(500,b'{"error":"internal_error"}')
        try:
            payload = json.dumps(result, ensure_ascii=False).encode()
        except (TypeError, ValueError):
            log.exception("goal-control result not serializable")
            return self.reply(500,b'{"error":"internal_error"}')
        self.reply(200,payload)


def configured_repository_workspace_source(source_path, repository):
    if source_path is None:
        return None
    if not repository:
        raise ValueError("--repository-workspace-source requires --repository OWNER/REPO")
    return repository_workspace.inspect_source(source_path, repository)["root"]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("config", type=Path)
    parser.add_argument("--intake",type=Path)
    parser.add_argument("--github-issues",type=Path,help="private policy for signed issues.opened proposals")
    parser.add_argument("--github-check-runs",type=Path,help="private policy for failures on one reviewed delivery")
    parser.add_argument("--github-reviews",type=Path,help="private policy for reviews on one reviewed delivery")
    parser.add_argument("--linear-issues",type=Path,help="private policy for signed Linear Issue create, optional title/description and status updates, and allowlisted comments")
    parser.add_argument("--repository",help="explicit draft PR destination owner/repo")
    parser.add_argument("--repository-workspace-source", type=Path,
                        help="local checkout for explicit schedule workspaces; its GitHub origin must match --repository")
    parser.add_argument("--port",type=int,default=8741)
    args = parser.parse_args()
    cfg = mobile.wake.read_config(args.config)
    workspace_source = configured_repository_workspace_source(args.repository_workspace_source, args.repository)
    event_secret = os.environ.get("CONSOLE_EVENT_SECRET", "")
    linear_event_secret = os.environ.get("LINEAR_EVENT_SECRET", "")
    if (args.github_issues is not None or args.github_check_runs is not None or args.github_reviews is not None) and len(event_secret) < 32:
        raise ValueError("CONSOLE_EVENT_SECRET must contain at least 32 characters")
    if args.linear_issues is not None and len(linear_event_secret) < 32:
        raise ValueError("LINEAR_EVENT_SECRET must contain at least 32 characters")
    github_policy = load_github_issue_policy(args.github_issues, args.config.resolve()) if args.github_issues else None
    check_policy = (load_github_check_policy(args.github_check_runs, args.config.resolve(), args.repository)
                    if args.github_check_runs else None)
    review_policy = (load_github_review_policy(args.github_reviews, args.config.resolve(), args.repository)
                     if args.github_reviews else None)
    linear_policy = load_linear_issue_policy(args.linear_issues, args.config.resolve()) if args.linear_issues else None
    key = Path(cfg["dataDir"]) / ".goal-web-key"
    if not key.exists():
        with os.fdopen(os.open(key,os.O_CREAT|os.O_EXCL|os.O_WRONLY,0o600),"w") as f:
            f.write(secrets.token_urlsafe(32))
    if key.is_symlink() or not key.is_file() or key.stat().st_mode & 0o077 or len(key.read_text().strip()) < 40:
        raise ValueError("private owner key required")
    with ThreadingHTTPServer(("127.0.0.1",args.port),Handler) as server:
        server.auth = ("Bearer "+key.read_text().strip()).encode()
        server.repository = args.repository
        server.repository_workspace_source = workspace_source
        server.config = args.config.resolve()
        server.owner_session = owner_session.Session(cfg)
        server.policy = args.intake.resolve() if args.intake else None
        server.github_issue_policy = github_policy
        server.github_check_run_policy = check_policy
        server.github_review_policy = review_policy
        server.github_event_secret = event_secret
        server.linear_issue_policy = linear_policy
        server.linear_event_secret = linear_event_secret
        server.github_issue_queue = Path(cfg["dataDir"]) / ".github-issue-inbox"
        server.github_check_run_queue = Path(cfg["dataDir"]) / ".github-check-run-inbox"
        server.github_review_queue = Path(cfg["dataDir"]) / ".github-review-inbox"
        server.linear_issue_queue = Path(cfg["dataDir"]) / ".linear-issue-inbox"
        server.schedule_registry = goal_schedule.registry_path(Path(cfg["dataDir"]))
        server.dist = Path(__file__).resolve().parents[2]/"dist"
        worker_stop = threading.Event()
        import mobile_images
        threading.Thread(target=mobile_images.serve_cleanup,
                         args=(cfg["dataDir"], worker_stop), daemon=True).start()
        if server.policy is not None:
            threading.Thread(target=server.owner_session.worker(goal_schedule.serve),
                args=(server.schedule_registry, server.policy, server.config, worker_stop), daemon=True).start()
        if github_policy is not None:
            server.github_issue_queue = github_issue_queue.initialize(server.github_issue_queue)
            threading.Thread(target=server.owner_session.worker(github_issue_queue.serve),
                args=(server.github_issue_queue, github_policy, event_secret, worker_stop), daemon=True).start()
        if check_policy is not None:
            server.github_check_run_queue = github_issue_queue.initialize(server.github_check_run_queue)
            threading.Thread(target=server.owner_session.worker(github_issue_queue.serve),
                args=(server.github_check_run_queue, check_policy, event_secret, worker_stop), daemon=True).start()
        if review_policy is not None:
            server.github_review_queue = github_issue_queue.initialize(server.github_review_queue)
            threading.Thread(target=server.owner_session.worker(github_issue_queue.serve),
                args=(server.github_review_queue, review_policy, event_secret, worker_stop), daemon=True).start()
        if linear_policy is not None:
            server.linear_issue_queue = github_issue_queue.initialize(server.linear_issue_queue)
            threading.Thread(target=server.owner_session.worker(github_issue_queue.serve),
                args=(server.linear_issue_queue, linear_policy, linear_event_secret, worker_stop), daemon=True).start()
        print(f"http://127.0.0.1:{server.server_port}  控制密钥文件 {key}",flush=True)
        try:
            server.serve_forever()
        finally:
            worker_stop.set()


if __name__ == "__main__":
    main()
