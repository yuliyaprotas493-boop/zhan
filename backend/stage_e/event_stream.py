"""Stage E 的两个 HTTP 入口共用同一事件协议。事件仅用于触发重新读取。"""
import json
import logging
import queue
import secrets
import threading
import time

HEARTBEAT = 15


class _DialogueHint:
    def __init__(self, number):
        self.number = number


class Hub:
    def __init__(self):
        self.subs = []
        self.lock = threading.Lock()
        self._epoch = secrets.token_hex(8)
        self._dialogue = 0

    def publish(self, rec):
        with self.lock:
            self._send(rec)

    def _send(self, rec):
        for q in self.subs:
            if q.closed:
                continue
            try:
                q.put_nowait(rec)
            except queue.Full:
                # 慢订阅者自行断开重连，不让事件积压影响工作台提交。
                q.closed = True

    def dialogue_changed(self):
        # A cursor means "reread through the owner API". No private data is buffered.
        with self.lock:
            self._dialogue += 1
            self._send(_DialogueHint(self._dialogue))

    def dialogue_frame(self, number, kind="dialogue"):
        return f"id: {self._epoch}.{number}\nevent: {kind}\ndata: {{}}\n\n".encode()

    def resume(self, last):
        with self.lock:
            at = self._dialogue
        token, _, value = (last or "").partition(".")
        if (token == self._epoch and 0 < len(value) < 17 and value.isascii() and value.isdigit()
                and 0 <= at - int(value) <= 32):
            # All hints are identical apart from their cursor. Regenerate them without
            # storing copies of messages, including events missed during a short outage.
            return at, b"".join(self.dialogue_frame(n, "dialogue-resume")
                                for n in range(int(value)+1, at+1))
        # New process, new subscriber or a long gap. Reconcile with the latest snapshot.
        return at, self.dialogue_frame(at, "dialogue-sync")

    def add(self):
        q = queue.Queue(maxsize=256)
        q.closed = False
        with self.lock:
            self.subs.append(q)
        return q

    def remove(self, q):
        with self.lock:
            self.subs.remove(q)


def serve(handler, wb, hub, authenticated, *, retiring=None):
    project = getattr(wb, "project_host", None)
    personal = getattr(project, "personal_space", False) is True
    changes = getattr(project, "changes", None)
    discussion = getattr(project, "check_discussion_grant", None)
    book = getattr(project, "deliberations", None)
    revision = getattr(book, "revision_hint", None)
    allowed = True
    interval = min(HEARTBEAT, 2) if changes or discussion else HEARTBEAT
    q = hub.add()
    try:
        handler.close_connection = True
        handler.connection.settimeout(15)
        handler.send_response(200)
        handler.send_header("Content-Type", "text/event-stream; charset=utf-8")
        handler.send_header("Cache-Control", "no-store")
        handler.send_header("X-Content-Type-Options", "nosniff")
        handler.end_headers()
        handler.wfile.write(b"event: hello\ndata: {}\n\n")
        cursor = -1
        if personal:
            if not authenticated() or book.authorize() is not True:
                return
            cursor, missed = hub.resume(handler.headers.get("Last-Event-ID"))
            handler.wfile.write(missed)
        handler.wfile.flush()
        deadline = time.monotonic() + interval
        while not q.closed:
            frame = b"event: pulse\ndata: {}\n\n" if personal else b": keepalive\n\n"
            remaining = 0 if retiring and retiring() else deadline - time.monotonic()
            if remaining > 0:
                try:
                    rec = q.get(timeout=remaining)
                except queue.Empty:
                    rec = None
                if isinstance(rec, _DialogueHint):
                    if not personal or rec.number <= cursor:
                        continue
                    cursor = rec.number
                    frame = hub.dialogue_frame(cursor)
                    rec = None
                if rec is not None and project is not None:
                    try:
                        gid = rec["goalId"]
                        if not isinstance(gid, str) or project._check_goal(gid) is not None:
                            continue
                    except Exception:
                        logging.debug("Suppressed an inaccessible project event")
                        continue
                    rec = {"goalId": gid}
                if rec is not None:
                    frame = ("event: change\ndata: " + json.dumps(rec, ensure_ascii=False) + "\n\n").encode()
            if retiring and retiring():
                # EventSource reconnects after an ordinary EOF. A retired
                # origin has no further authority, including in sibling tabs.
                handler.wfile.write(b"event: retired\ndata: {}\n\n")
                handler.wfile.flush()
                return
            if getattr(wb, "project_host", None) is not project or not authenticated():
                return
            if personal:
                try:
                    accessible = book.authorize() is True
                except Exception:
                    accessible = False
                if not accessible:
                    handler.wfile.write(b"event: authorization\ndata: {}\n\n")
                    handler.wfile.flush()
                    return
            if changes:
                try:
                    changes.check()
                except Exception:
                    # Flush the open UI without publishing an identifier or project content.
                    handler.wfile.write(b"event: authorization\ndata: {}\n\n")
                    handler.wfile.flush()
                    return
            if discussion:
                try:
                    accessible = discussion() is True
                except Exception:
                    accessible = False
                if accessible != allowed:
                    # Only signal that permissions changed. Re-read through the
                    # normal owner route, never send a topic or workspace id.
                    handler.wfile.write(b"event: discussions\ndata: {}\n\n")
                    allowed = accessible
                current = getattr(book, "revision_hint", None)
                if accessible and current is not revision:
                    handler.wfile.write(b"event: notes\ndata: {}\n\n")
                revision = current
            handler.wfile.write(frame)
            handler.wfile.flush()
            deadline = time.monotonic() + interval
    except OSError:
        logging.debug("Stage E event stream disconnected")
    finally:
        hub.remove(q)
