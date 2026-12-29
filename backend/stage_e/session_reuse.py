"""Same-origin session reuse for Stage E APIs (no second key entry), without weakening the 403 boundary.

An already authenticated same-origin request (Bearer token/owner key) may POST /api/stage-e/session to receive
an HttpOnly, SameSite=Strict cookie holding a random server-side session id. Later requests from the same origin
may authenticate with that cookie. Sessions live in host memory only and expire. Cross-origin, missing-Origin
mutations, bad Host, and unknown/expired sessions are still rejected with 403.
"""
from __future__ import annotations

import secrets
import threading
import time
from dataclasses import dataclass
from http.cookies import CookieError, SimpleCookie
from weakref import ref

COOKIE = "stage_e_session"
TTL_SEC = 12 * 3600
SESSION_PATH = "/api/stage-e/session"
DRAFT_PATH = SESSION_PATH + "/draft-key"


@dataclass
class _Session:
    expires: float
    workspace: ref | None = None
    draft: str | None = None
    delivery_box: str | None = None


_SESSIONS: dict[str, _Session] = {}
_LOCK = threading.Lock()


def issue() -> str:
    sid = secrets.token_urlsafe(32)
    with _LOCK:
        now = time.time()
        for k in [k for k, session in _SESSIONS.items() if session.expires < now]:
            _SESSIONS.pop(k, None)
        _SESSIONS[sid] = _Session(now + TTL_SEC)
    return sid


def revoke(sid: str | None) -> None:
    if sid:
        with _LOCK:
            _SESSIONS.pop(sid, None)


def end_local_workspace() -> None:
    """The single-workspace desktop has stopped its server and all admissions."""
    with _LOCK:
        _SESSIONS.clear()


def cookie_session(headers) -> str | None:
    raw = headers.get("Cookie")
    if not raw:
        return None
    try:
        c = SimpleCookie()
        c.load(raw)
    except CookieError:
        return None
    return c[COOKIE].value if COOKIE in c else None


def session_valid(headers) -> bool:
    sid = cookie_session(headers)
    if not sid:
        return False
    with _LOCK:
        session = _SESSIONS.get(sid)
        return bool(session and session.expires >= time.time())


def forget_drafts(workspace) -> None:
    """Keep each cookie bound to its workspace, discard the old draft generation."""
    with _LOCK:
        for session in _SESSIONS.values():
            if session.workspace is not None and session.workspace() is workspace:
                session.draft = session.delivery_box = None


def draft_key(headers, workspace) -> str | None:
    """A separate ephemeral key for one authorized page reload. Never a login credential."""
    sid = cookie_session(headers)
    with _LOCK:
        session = _SESSIONS.get(sid)
        if not session or session.expires < time.time():
            return None
        if session.workspace is None:
            session.workspace = ref(workspace)
        if session.workspace() is workspace and session.draft is None:
            session.draft = secrets.token_hex(32)
            session.delivery_box = secrets.token_hex(16)
        return session.draft if session.workspace() is workspace else None


def delivery_box(headers, workspace):
    """Public partition label for encrypted pending sends. Never accepts a login."""
    sid = cookie_session(headers)
    with _LOCK:
        session = _SESSIONS.get(sid)
        if (session and session.expires >= time.time() and session.workspace
                and session.workspace() is workspace):
            return session.delivery_box
        return None


def same_origin_context(headers, host: str, method: str) -> bool:
    """Cookie auth requires same-origin evidence: Origin must match when present; otherwise Sec-Fetch-Site
    must be same-origin/none. Mutations (POST) always require an exact same-origin Origin."""
    origin = headers.get("Origin")
    if origin is not None:
        return origin == "http://" + host
    if method == "POST":
        return False
    return headers.get("Sec-Fetch-Site", "") in ("same-origin", "none")


def set_cookie_header(sid: str) -> str:
    return f"{COOKIE}={sid}; Path=/api; HttpOnly; SameSite=Strict; Max-Age={TTL_SEC}"


def clear_cookie_header() -> str:
    return f"{COOKIE}=; Path=/api; HttpOnly; SameSite=Strict; Max-Age=0"
