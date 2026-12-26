"""Stage E 统一工作台 HTTP + SSE 服务。

启动：PYTHONPATH=backend python3 -m stage_e.server --port 8790 --workspace backend/data/stage-e-workbench
绑定 127.0.0.1；托管 dist-stage-e-genui/ 静态页面与 /api/stage-e/* JSON API 和 SSE。
认证：--token 或自动生成（写入 <workspace>/.stage-e-token，0600）；错误或缺失 token 返回 403。
"""
from __future__ import annotations

import argparse
import json
import mimetypes
import os
import queue
import secrets
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

BACKEND = Path(__file__).resolve().parents[1]
if str(BACKEND) not in sys.path:
    sys.path.insert(0, str(BACKEND))

from stage_e import routes  # noqa: E402
from stage_e.orchestrator import Workbench  # noqa: E402
from stage_e.planner import REPO  # noqa: E402

STATIC = REPO / "dist-stage-e-genui"


class Hub:
    def __init__(self):
        self.subs: list[queue.Queue] = []
        self.lock = threading.Lock()

    def publish(self, rec):
        with self.lock:
            for q in self.subs:
                q.put(rec)

    def add(self):
        q = queue.Queue()
        with self.lock:
            self.subs.append(q)
        return q

    def remove(self, q):
        with self.lock:
            if q in self.subs:
                self.subs.remove(q)


def make_handler(wb: Workbench, token: str, hub: Hub):
    class H(BaseHTTPRequestHandler):
        server_version = "stage-e-workbench/1"

        def log_message(self, fmt, *args):
            pass

        def _send(self, code, body, ctype="application/json; charset=utf-8"):
            data = body if isinstance(body, bytes) else json.dumps(body, ensure_ascii=False).encode("utf-8")
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.end_headers()
            self.wfile.write(data)

        def _authed(self, query) -> bool:
            auth = self.headers.get("Authorization", "")
            given = auth[7:] if auth.startswith("Bearer ") else (query.get("token", [""])[0])
            origin = self.headers.get("Origin")
            host = self.headers.get("Host", "")
            if origin and urlparse(origin).netloc != host:
                return False
            return secrets.compare_digest(given, token)

        def _body(self) -> dict:
            n = int(self.headers.get("Content-Length") or 0)
            if n <= 0 or n > 1_000_000:
                return {}
            try:
                v = json.loads(self.rfile.read(n).decode("utf-8"))
                return v if isinstance(v, dict) else {}
            except json.JSONDecodeError:
                return {}

        def _static(self, path):
            rel = path.lstrip("/") or "stage-e-genui.html"
            f = (STATIC / rel).resolve()
            if not str(f).startswith(str(STATIC.resolve())) or not f.is_file():
                return self._send(404, {"error": "not found"})
            ctype = mimetypes.guess_type(str(f))[0] or "application/octet-stream"
            self._send(200, f.read_bytes(), ctype + ("; charset=utf-8" if ctype.startswith("text/") else ""))

        def do_GET(self):
            u = urlparse(self.path)
            q = parse_qs(u.query)
            p = u.path
            if p == "/health" or p == "/api/stage-e/health":
                return self._send(200, routes.health(wb, (STATIC / "stage-e-genui.html").is_file()))
            if not p.startswith("/api/"):
                return self._static(p)
            if not self._authed(q):
                return self._send(403, {"error": "forbidden"})
            if p == "/api/stage-e/events":
                return self._sse()
            try:
                code, payload, ctype = routes.get(wb, p, (STATIC / "stage-e-genui.html").is_file())
            except KeyError:
                return self._send(404, {"error": "workspace not found"})
            return self._send(code, payload, "application/json; charset=utf-8" if ctype == "json" else ctype)

        def do_POST(self):
            u = urlparse(self.path)
            q = parse_qs(u.query)
            p = u.path
            if not self._authed(q):
                return self._send(403, {"error": "forbidden"})
            body = self._body()
            code, payload, _ = routes.post(wb, p, body)
            return self._send(code, payload)

        def _sse(self):
            q = hub.add()
            try:
                self.send_response(200)
                self.send_header("Content-Type", "text/event-stream; charset=utf-8")
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                self.wfile.write(b"event: hello\ndata: {}\n\n")
                self.wfile.flush()
                while True:
                    try:
                        rec = q.get(timeout=15)
                        self.wfile.write(("event: change\ndata: " + json.dumps(rec, ensure_ascii=False) + "\n\n").encode("utf-8"))
                    except queue.Empty:
                        self.wfile.write(b": keepalive\n\n")
                    self.wfile.flush()
            except (BrokenPipeError, ConnectionResetError):
                pass
            finally:
                hub.remove(q)

    return H


class QuietServer(ThreadingHTTPServer):
    daemon_threads = True

    def handle_error(self, request, client_address):
        import sys as _s
        if isinstance(_s.exc_info()[1], (BrokenPipeError, ConnectionResetError)):
            return  # 浏览器刷新或关闭 SSE 连接属正常断开
        super().handle_error(request, client_address)


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=8790)
    ap.add_argument("--workspace", default=str(REPO / "backend" / "data" / "stage-e-workbench"))
    ap.add_argument("--token", default=os.environ.get("STAGE_E_TOKEN"))
    ap.add_argument("--batch2-preflight", action="store_true", help="inspect isolated port construction only")
    a = ap.parse_args(argv)
    root = Path(a.workspace)
    root.mkdir(parents=True, exist_ok=True)
    token = a.token
    if not token:
        tf = root / ".stage-e-token"
        if tf.is_file():
            token = tf.read_text().strip()
        else:
            token = secrets.token_urlsafe(18)
            tf.write_text(token)
            os.chmod(tf, 0o600)
    wb = Workbench(root)
    if a.batch2_preflight:
        from stage_e.batch2_host import preflight
        wb.batch2_snapshot = preflight()
    from stage_e.reconcile import recover_after_restart
    recover_after_restart(wb)  # 上次进程执行中被杀的单元按 unknown 处理，不重放
    hub = Hub()
    wb.listeners.append(hub.publish)
    srv = QuietServer(("127.0.0.1", a.port), make_handler(wb, token, hub))
    print(json.dumps({"listening": f"http://127.0.0.1:{a.port}/stage-e-genui.html", "workspace": str(root),
                      "tokenFile": str(root / ".stage-e-token") if not a.token else None}, ensure_ascii=False), flush=True)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
