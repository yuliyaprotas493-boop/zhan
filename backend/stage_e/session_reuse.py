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
from http.cookies import CookieError, SimpleCookie

COOKIE = "stage_e_session"
TTL_SEC = 12 * 3600
SESSION_PATH = "/api/stage-e/session"
_SESSIONS: dict[str, float] = {}
_LOCK = threading.Lock()


def issue() -> str:
    sid = secrets.token_urlsafe(32)
    with _LOCK:
        now = time.time()
        for k in [k for k, exp in _SESSIONS.items() if exp < now]:
            _SESSIONS.pop(k, None)
        _SESSIONS[sid] = now + TTL_SEC
    return sid


def revoke(sid: str | None) -> None:
    if sid:
        with _LOCK:
            _SESSIONS.pop(sid, None)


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
        exp = _SESSIONS.get(sid)
    return bool(exp and exp >= time.time())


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
