"""把 Stage E 生成式工作台挂载进既有 D 阶段 goal_web 服务（同一进程、同一 owner key 鉴权边界）。

- 路由实现复用 backend/stage_e/routes.py（与 python3 -m stage_e.server 同一套），不另起分叉代码。
- 鉴权复用 goal_web 的 owner key（server.auth = b"Bearer <key>"）：POST 要求同源 Origin + JSON，
  GET 允许 Authorization 头或（仅 SSE EventSource 无法带头时）?token=；Host 必须是本机回环。
- 工作区落在 goal_web 配置的 dataDir/stage-e 下，不新建独立数据根。
- 既有 /api/goal-control 与静态资源行为不变：非 /api/stage-e/* 请求一律交回原处理器。
"""
from __future__ import annotations

import hmac
import logging
import json
import os
import sys
import threading
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

BACKEND = Path(__file__).resolve().parents[1]
if str(BACKEND) not in sys.path:
    sys.path.insert(0, str(BACKEND))

from stage_e import routes, session_reuse  # noqa: E402
from stage_e.event_stream import Hub, serve  # noqa: E402
from stage_e.orchestrator import Workbench  # noqa: E402

_LOCK = threading.Lock()


def workbench(server) -> Workbench:
    wb = getattr(server, "stage_e", None)
    if wb is not None:
        return wb
    with _LOCK:
        wb = getattr(server, "stage_e", None)
        if wb is None:
            # An already scoped project owns its workspace. Do not load unrelated
            # goal_web channels or adopt environment roots from an ambient account.
            project = getattr(server, "stage_e_project_host", None)
            if project is not None:
                wb = project.workbench
                if wb.project_host is not project:
                    raise ValueError("unbound project host")
                cfg = {}
            else:
                import mobile_goal as mobile
                cfg = mobile.wake.read_config(server.config)
                wb = Workbench(Path(cfg["dataDir"]) / "stage-e")
            if os.environ.get("ZHAN_BATCH2_PREFLIGHT") == "1":
                from stage_e.batch2_host import preflight
                wb.batch2_snapshot = preflight()
            from stage_e.reconcile import recover_after_restart
            recover_after_restart(wb)  # 上次进程执行中被杀的单元按 unknown 处理，不重放
            wb.host = "goal_web"
            wb.authority_config = str(server.config)  # D 权威目标登记所在的 goal_web 配置
            if not os.environ.get("STAGE_E_PROJECT_RO_DIR"):
                ro = cfg.get("project_ro_dir")
                if isinstance(ro, str) and ro.strip():
                    os.environ["STAGE_E_PROJECT_RO_DIR"] = ro.strip()
            hub = Hub()
            if getattr(project, "personal_space", False) is True:
                wb.dialogue_hub = hub
            wb.listeners.append(hub.publish)
            server.stage_e_hub = hub
            server.stage_e = wb
    return wb


def _loopback(handler) -> bool:
    return handler.headers.get("Host", "").split(":")[0] in ("localhost", "127.0.0.1")


def _token_ok(handler, query, allow_query: bool) -> bool:
    auth = getattr(handler.server, "auth", b"") or b""
    given = handler.headers.get("Authorization", "")
    if not given and allow_query:
        tok = query.get("token", [""])[0]
        given = ("Bearer " + tok) if tok else ""
    return bool(auth) and hmac.compare_digest(given.encode(), auth)


def _cookie_ok(handler, allow_query: bool, method: str) -> bool:
    if not _loopback(handler) or not session_reuse.session_valid(handler.headers):
        return False
    if handler.headers.get("Authorization") or (allow_query and "token" in parse_qs(urlsplit(handler.path).query)):
        return False  # an explicit credential is judged on its own, never rescued by a cookie
    host = handler.headers.get("Host", "")
    if method == "POST" and handler.headers.get("Origin") != "http://" + host:
        return False
    return session_reuse.same_origin_context(handler.headers, host, method)


def _reply(handler, code, payload, ctype="json", cookie=None):
    if ctype == "json":
        data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        mime = "application/json; charset=utf-8"
    else:
        data = payload if isinstance(payload, bytes) else str(payload).encode("utf-8")
        mime = ctype
    if cookie is None:
        return handler.reply(code, data, mime)
    handler.send_response(code)
    for k, v in (("Content-Type", mime), ("Content-Length", str(len(data))), ("Cache-Control", "no-store"),
                 ("X-Content-Type-Options", "nosniff"), ("Set-Cookie", cookie)):
        handler.send_header(k, v)
    handler.end_headers()
    handler.wfile.write(data)


def handle_get(handler) -> bool:
    u = urlsplit(handler.path)
    if u.path.startswith("/api/stage-g") and _stage_g().is_stage_g(u.path):
        return _stage_g_get(handler, u)
    if not routes.is_stage_e(u.path):
        return False
    q = parse_qs(u.query)
    wb = workbench(handler.server)
    dist = Path(__file__).resolve().parents[2] / "dist"
    built = (dist / "index.html").is_file() or getattr(handler.server, "stage_e_static_built", False)
    if u.path == routes.PREFIX + "/health":
        if not _loopback(handler):
            _reply(handler, 403, {"error": "forbidden"})
            return True
        _reply(handler, 200, routes.health(wb, built))
        return True
    ev = u.path == routes.PREFIX + "/events"
    if not _loopback(handler) or not (_token_ok(handler, q, allow_query=ev) or _cookie_ok(handler, ev, "GET")):
        _reply(handler, 403, {"error": "forbidden"})
        return True
    if not routes.current_view(handler.headers, wb):
        _reply(handler, 403, {"error": "discussion_changed"})
        return True
    if ev:
        turn = getattr(handler.server, "desktop_turn", None)
        serve(handler, wb, handler.server.stage_e_hub,
              lambda: _token_ok(handler, q, True) or _cookie_ok(handler, True, "GET"),
              retiring=(lambda: turn.retiring) if turn else None)
        return True
    if u.path == session_reuse.DRAFT_PATH:
        from batch2_protocol import Refusal
        host = getattr(wb, "project_host", None)
        key = None
        try:
            if (not u.query and _cookie_ok(handler, False, "GET") and hasattr(host, "deliberations")
                    and host.check_discussion_grant() is True):
                if hasattr(host, "changes"):
                    host.changes.check()
                key = session_reuse.draft_key(handler.headers, wb)
        except (OSError, ValueError, Refusal):
            pass
        if key is None:
            _reply(handler, 403, {"error": "draft unavailable"})
        else:
            data = {"key": key}
            if getattr(host, "personal_space", False) is True:
                data["box"] = session_reuse.delivery_box(handler.headers, wb)
            _reply(handler, 200, data)
        return True
    code, payload, ctype = routes.get(wb, u.path, built, q)
    if not routes.current_view(handler.headers, wb):
        _reply(handler, 403, {"error": "discussion_changed"})
        return True
    _reply(handler, code, payload, ctype)
    return True


def handle_post(handler) -> bool:
    u = urlsplit(handler.path)
    if u.path.startswith("/api/stage-g") and _stage_g().is_stage_g(u.path):
        return _stage_g_post(handler, u)
    if not routes.is_stage_e(u.path):
        return False
    host = handler.headers.get("Host", "")
    if (not _loopback(handler) or handler.headers.get("Origin") != "http://" + host
            or handler.headers.get_content_type() != "application/json"
            or not (_token_ok(handler, {}, allow_query=False) or _cookie_ok(handler, False, "POST"))):
        _reply(handler, 403, {"error": "forbidden"})
        return True
    if u.path == session_reuse.SESSION_PATH:
        return _session(handler)
    try:
        n = int(handler.headers.get("Content-Length") or 0)
        # The installed personal application accepts a single 4 MiB selection
        # in base64. Preserve the lower ceiling on every other request.
        turn=getattr(handler.server,"desktop_turn",None)
        importing=(getattr(turn,"personal",False) and not u.query and
                   (u.path in (routes.PREFIX+"/project-shelf/create",routes.PREFIX+"/dialogue/snapshots") or
                    (getattr(turn,"info",{}).get("commission") is True and
                     u.path in (routes.PREFIX+"/project-shelf/commissions/prepare",
                                routes.PREFIX+"/project-shelf/commissions/create")) or
                    (getattr(turn,"info",{}).get("delegate") is True and
                     u.path==routes.PREFIX+"/project-shelf/commissions/engineering/create")))
        limit = 6*1024*1024 if importing else 1_000_000
        if (getattr(turn,"personal",False) is True and not u.query and
                u.path in (routes.PREFIX+"/dialogue/evidence",routes.PREFIX+"/dialogue/lanes")):
            from stage_e.orca_evidence import REQUEST_LIMIT
            limit = REQUEST_LIMIT
        if not 0 < n <= limit:
            raise ValueError("bad content length")
        body = json.loads(handler.rfile.read(n).decode("utf-8"))
        if not isinstance(body, dict):
            raise ValueError("body must be object")
        large_copy=(u.path==routes.PREFIX+"/dialogue/lanes" and "selected" in body and
                    body.get("op") in ("queue","run","runAll","pause","resume"))
        if not importing and n > 1_000_000 and body.get("op") != "inspect" and not large_copy:
            raise ValueError("invalid evidence request")
    except (ValueError, TypeError, OSError, RecursionError):
        _reply(handler, 400, {"error": "invalid_request"})
        return True
    wb = workbench(handler.server)
    if not routes.current_view(handler.headers, wb):
        _reply(handler, 403, {"error": "discussion_changed"})
        return True
    code, payload, ctype = routes.post(wb, u.path, body)
    if (u.path in (routes.PREFIX+"/dialogue/evidence",routes.PREFIX+"/dialogue/lanes") and
            not routes.current_view(handler.headers, wb)):
        _reply(handler, 403, {"error": "discussion_changed"})
        return True
    _reply(handler, code, payload, ctype)
    return True


def install(handler_cls):
    if getattr(handler_cls, "_stage_e_installed", False):
        return
    orig_get, orig_post = handler_cls.do_GET, handler_cls.do_POST

    def do_GET(self):
        if handle_get(self):
            return None
        return orig_get(self)

    def do_POST(self):
        if handle_post(self):
            return None
        return orig_post(self)

    handler_cls.do_GET = do_GET
    handler_cls.do_POST = do_POST
    handler_cls._stage_e_installed = True


def _session(handler) -> bool:
    """POST /api/stage-e/session (already authenticated, same-origin JSON): issue a cookie only for a Bearer
    owner key; {"end": true} revokes the presented session cookie."""
    try:
        n = int(handler.headers.get("Content-Length") or 0)
        body = json.loads(handler.rfile.read(n).decode("utf-8")) if 0 < n <= 1_000_000 else {}
    except (ValueError, OSError):
        body = {}
    if isinstance(body, dict) and body.get("end") is True:
        session_reuse.revoke(session_reuse.cookie_session(handler.headers))
        _reply(handler, 200, {"ended": True}, cookie=session_reuse.clear_cookie_header())
        return True
    if not handler.headers.get("Authorization", "").startswith("Bearer ") or not _token_ok(handler, {}, False):
        _reply(handler, 403, {"error": "forbidden"})
        return True
    _reply(handler, 200, {"session": "issued", "cookie": session_reuse.COOKIE},
           cookie=session_reuse.set_cookie_header(session_reuse.issue()))
    return True


def _stage_g():
    from stage_g import api
    return api


def _stage_g_get(handler, u) -> bool:
    """GET /api/stage-g/*: same loopback + owner token/cookie rules as Stage E reads."""
    q = parse_qs(u.query)
    if not _loopback(handler) or not (_token_ok(handler, q, allow_query=False) or _cookie_ok(handler, False, "GET")):
        _reply(handler, 403, {"error": "forbidden"})
        return True
    code, payload, ctype = _stage_g().get(data_root_g(handler.server), u.path, q)
    _reply(handler, code, payload, ctype)
    return True


def _stage_g_post(handler, u) -> bool:
    """POST /api/stage-g/*: owner token/cookie AND same-origin Origin AND JSON, as Stage E writes."""
    host = handler.headers.get("Host", "")
    if (not _loopback(handler) or handler.headers.get("Origin") != "http://" + host
            or handler.headers.get_content_type() != "application/json"
            or not (_token_ok(handler, {}, allow_query=False) or _cookie_ok(handler, False, "POST"))):
        _reply(handler, 403, {"error": "forbidden"})
        return True
    try:
        n = int(handler.headers.get("Content-Length") or 0)
        if n > 1_000_000:
            # Reply before closing. A bounded discard lets local senders finish a
            # near-limit upload without a broken pipe. Never parse this body.
            handler.close_connection = True
            _reply(handler, 400, {"error": "invalid_request"})
            handler.connection.settimeout(0.25)
            remaining = min(n, 2_000_000)
            import time
            deadline = time.monotonic() + 0.25
            try:
                while remaining and time.monotonic() < deadline:
                    chunk = handler.rfile.read1(min(65536, remaining))
                    if not chunk:
                        break
                    remaining -= len(chunk)
            except OSError:
                logging.debug("Client stopped sending a rejected oversized request")
            return True
        if n <= 0:
            raise ValueError("bad content length")
        body = json.loads(handler.rfile.read(n).decode("utf-8"))
        if not isinstance(body, dict):
            raise ValueError("body must be object")
    except (ValueError, TypeError, OSError):
        _reply(handler, 400, {"error": "invalid_request"})
        return True
    code, payload, ctype = _stage_g().post(data_root_g(handler.server), u.path, body)
    _reply(handler, code, payload, ctype)
    return True


def data_root_g(server):
    return _stage_g().data_root(server)
