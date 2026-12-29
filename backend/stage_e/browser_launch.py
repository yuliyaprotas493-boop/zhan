"""Optional first-party handoff from the local rehearsal launcher to its browser.

The owner's long-term key stays on disk. A one-use code is kept out of the command
line, HTTP paths and logs. Both normal and launch sessions use the same cookie rules.
"""
from contextlib import contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory
from time import monotonic
import json
import logging
import secrets
import sys
import threading
import webbrowser

from batch2_protocol import Refusal
from . import session_reuse

PATH = "/api/stage-e/launch"


def _eligible(host):
    if host.rehearsal is True:
        return True
    if getattr(host, "personal_space", False) is True:
        from .personal_space import PersonalSpace
        try:
            return (type(host) is PersonalSpace and host.workbench.delegation is None
                    and host.check_discussion_grant() is True)
        except (KeyError, OSError, Refusal, ValueError):
            return False
    manager=getattr(host,"changes",None)
    if (host.rehearsal is not False or not getattr(manager,"commissioned",False)
            or manager.host is not host):
        return False
    try:
        return manager.check() is True
    except (KeyError, OSError, Refusal, ValueError):
        return False


class Launch:
    def __init__(self, port, host):
        self.origin = f"127.0.0.1:{port}"
        self.host = host
        self._code = secrets.token_urlsafe(32)
        self._until = monotonic() + 60
        self._lock = threading.Lock()
        self._done = threading.Event()

    def redeem(self, headers, body):
        if (headers.get("Host") != self.origin or headers.get("Origin") != "http://" + self.origin
                or headers.get("Sec-Fetch-Site") not in (None, "same-origin")
                or not isinstance(body, dict) or set(body) != {"code"} or not isinstance(body["code"], str)):
            return None
        with self._lock:
            if (self._done.is_set() or monotonic() >= self._until
                    or not secrets.compare_digest(body["code"].encode(), self._code.encode())):
                return None
            self._done.set()
            if not _eligible(self.host):
                return None
            try:
                self.host.plan(self.host.roster_ref)
            except (Refusal, OSError, ValueError, KeyError):
                return None
            return session_reuse.set_cookie_header(session_reuse.issue())

    def link(self):
        return f"http://{self.origin}/stage-e-genui.html#launch={self._code}"

    def offer_link(self):
        # Never put a one-time link in redirected output or renew its lifetime.
        with self._lock:
            if not sys.stdout.isatty() or self._done.is_set():
                return
            seconds = int(self._until - monotonic())
            if seconds > 0:
                print(f"请在本机打开下方链接。剩余 {seconds} 秒，仅限一次，请勿转发或录屏。", flush=True)
                print(self.link(), flush=True)

    def _fallback(self):
        if self.host.rehearsal is False and sys.stdout.isatty():
            self.offer_link()
            self._done.wait(max(0, self._until - monotonic()))

    def open(self):
        try:
            with TemporaryDirectory(prefix="zhan-launch-") as temp:
                target = self.link()
                page = Path(temp) / "open.html"
                page.write_text('<!doctype html><meta name="referrer" content="no-referrer">'
                                '<script>location.replace(' + json.dumps(target) + ')</script>', encoding="utf-8")
                if not webbrowser.open_new_tab(page.as_uri()):
                    logging.warning("未找到可用的默认浏览器，请使用本机连接方式。")
                    self._fallback()
                    return
                # Some browsers accept the handoff but cannot open a local page.
                # The terminal offers the same ticket, never a second grant.
                if self.host.rehearsal is False and not self._done.wait(8):
                    self._fallback()
                self._done.wait(max(0, self._until - monotonic()))
        except (OSError, webbrowser.Error):
            logging.warning("未能打开浏览器，请使用本机连接方式。")
            self._fallback()
        finally:
            self._done.set()


@contextmanager
def launch_browser(server, host, enabled, *, link=False, handoff=None):
    if not (enabled or link or handoff):
        yield
        return
    if not _eligible(host):
        raise ValueError("browser launch requires an active local workspace")
    if link and (enabled or not sys.stdout.isatty()):
        raise ValueError("one-use link requires a private terminal")
    ticket = server.local_launch = Launch(server.server_port, host)
    thread = None
    try:
        if handoff is not None:
            # An already authorized local switch navigates the current tab.
            # Reuse its same one-use link on the terminal if navigation was lost.
            def fallback():
                if not ticket._done.wait(8):
                    ticket.offer_link()
            thread=threading.Thread(target=fallback,name="zhan-switch",daemon=True)
            thread.start()
            handoff(ticket.link())
        elif link:
            ticket.offer_link()
        else:
            thread = threading.Thread(target=ticket.open, name="zhan-open", daemon=True)
            thread.start()
        yield
    finally:
        ticket._done.set()
        if thread is not None:
            thread.join(timeout=1)
        del server.local_launch
