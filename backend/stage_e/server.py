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
import secrets
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

BACKEND = Path(__file__).resolve().parents[1]
if str(BACKEND) not in sys.path:
    sys.path.insert(0, str(BACKEND))

from stage_e import routes  # noqa: E402
from stage_e.event_stream import Hub, serve  # noqa: E402
from stage_e.orchestrator import Workbench  # noqa: E402
from stage_e.planner import REPO  # noqa: E402

STATIC = REPO / "dist-stage-e-genui"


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

        def _body(self) -> dict | None:
            try:
                n = int(self.headers.get("Content-Length") or 0)
                if n <= 0 or n > 1_000_000:
                    return None
                v = json.loads(self.rfile.read(n).decode("utf-8"))
                return v if isinstance(v, dict) else None
            except (ValueError, RecursionError):
                return None

        def _static(self, path):
            rel = path.lstrip("/") or "stage-e-genui.html"
            f = (STATIC / rel).resolve()
            if not f.is_relative_to(STATIC.resolve()) or not f.is_file():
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
            if not routes.current_view(self.headers, wb):
                return self._send(403, {"error": "discussion_changed"})
            if p == routes.PREFIX + "/events":
                return serve(self, wb, hub, lambda: self._authed(q))
            try:
                code, payload, ctype = routes.get(wb, p, (STATIC / "stage-e-genui.html").is_file())
            except KeyError:
                return self._send(404, {"error": "workspace not found"})
            if not routes.current_view(self.headers, wb):
                return self._send(403, {"error": "discussion_changed"})
            return self._send(code, payload, "application/json; charset=utf-8" if ctype == "json" else ctype)

        def do_POST(self):
            u = urlparse(self.path)
            q = parse_qs(u.query)
            p = u.path
            if not self._authed(q):
                return self._send(403, {"error": "forbidden"})
            body = self._body()
            if body is None:
                return self._send(400, {"error": "invalid_request"})
            if not routes.current_view(self.headers, wb):
                return self._send(403, {"error": "discussion_changed"})
            code, payload, _ = routes.post(wb, p, body)
            return self._send(code, payload)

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
