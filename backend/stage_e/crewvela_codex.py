"""Native CrewVela Codex lane. Only inside a private bwrap namespace.

The pinned llama.cpp server handles Responses itself. The one-use HTTPS
boundary checks the CLI request and model response without converting either.
The key pair, trust file, local bearer values and empty Git repo die with /tmp.
"""
from contextlib import contextmanager
from hashlib import file_digest, sha256
from hmac import compare_digest
from http.client import HTTPConnection
from http.server import BaseHTTPRequestHandler, HTTPServer
import json
import os
from pathlib import Path
from secrets import token_hex
import shutil
import socket
import ssl
import subprocess
import tarfile
from threading import Thread
from time import monotonic, sleep

from .acp_local_provider import assets, engine, require

# npm @openai/codex@0.180.0-linux-x64, Apache-2.0, vendor/*/bin/codex.
# Official llama.cpp b13721 Ubuntu x64 archive from round22-engine/prepare.py.
CODEX = Path("/bin/codex")
ARCHIVE = Path("/runtime.tgz")
PIN = "046cfe6da4cb02263537141873d63f8a7b457062aabc4a47d99a08c37ccec51b"
RUNTIME = "c88b424a2f51751706c078811b5927c11c2d7d22b720678470d06caf86cad8ac"
MODEL = assets.MODEL_NAMES[assets.CODER_FINGERPRINT]
ROOT = Path("/coder")
SYSTEM = "你是简明助手。请只回复简短的中文结果。严禁调用工具。"
_VERSION = "0.180.0"


def check_file(stream, size, digest):
    require(os.fstat(stream.fileno()).st_size == size and file_digest(stream, "sha256").hexdigest() == digest)
    stream.seek(0)


def _server_binary():
    home = Path("/tmp/engine")
    home.mkdir(mode=0o700)
    with ARCHIVE.open("rb") as stream:
        check_file(stream, 24831642, RUNTIME)
        with tarfile.open(fileobj=stream, mode="r:gz") as tar:
            for filename in ("libllama-server-impl.so", "libmtmd.so.1.2.0", "llama-server"):
                member = tar.getmember("llama-b13721/" + filename)
                require(member.isfile())
                path = home / filename.replace("libmtmd.so.1.2.0", "libmtmd.so.1")
                with tar.extractfile(member) as source, path.open("xb") as dest:
                    shutil.copyfileobj(source, dest)
                path.chmod(0o500)
    for path in (ROOT/"bin").glob("*.so*"):
        (home/path.name).symlink_to(path)
    return home/"llama-server"


@contextmanager
def _model(threads):
    require(assets.verify(ROOT)["fingerprint"] == assets.CODER_FINGERPRINT)
    binary = _server_binary()
    key = token_hex(32)
    # This namespace belongs exclusively to the pair, before any agent is started.
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    env = dict(PATH="/usr/bin", HOME="/tmp", LLAMA_API_KEY=key, LD_LIBRARY_PATH=str(binary.parent))
    cmd = [str(binary), "--offline", "-m", str(ROOT/"offline.gguf"), "--alias", MODEL,
           "--host", "127.0.0.1", "--port", str(port), "-np", "1", "-t", str(threads), "-tb", str(threads),
           "-c", "4096", "-ngl", "0", "-n", "64", "--no-context-shift", "--no-webui", "--no-slots",
           "--no-warmup", "--temp", "0", "--seed", "41", "--poll", "0", "--poll-batch", "0", "--cache-ram", "0"]
    with subprocess.Popen(cmd, env=env, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                          stderr=subprocess.DEVNULL) as process:
        try:
            deadline = monotonic() + 180
            while process.poll() is None and monotonic() < deadline:
                conn = HTTPConnection("127.0.0.1", port, timeout=2)
                try:
                    conn.request("GET", "/health")
                    if conn.getresponse().status == 200:
                        break
                except OSError:
                    pass
                finally:
                    conn.close()
                sleep(0.2)
            else:
                raise ValueError("local model unavailable")
            yield port, key
            require(process.poll() is None and assets.verify(ROOT)["fingerprint"] == assets.CODER_FINGERPRINT)
        finally:
            process.terminate()
            try:
                process.wait(timeout=4)
            except subprocess.TimeoutExpired:
                process.kill()


def _config(url):
    # The API only accepts an empty tool list. No rule, trust or approval bypass.
    return f"""
model_provider = "zhan"
model_instructions_file = "/tmp/instructions"
web_search = "disabled"
sandbox_mode = "read-only"
approval_policy = "on-request"
check_for_update_on_startup = false
include_environment_context = false
[skills]
include_instructions = false
[tools.experimental_request_user_input]
enabled = false
[tools.update_plan]
enabled = false
[analytics]
enabled = false
[features]
multi_agent = false
multi_agent_v2 = false
shell_tool = false
unified_exec = false
apply_patch_freeform = false
view_image = false
image_generation = false
memories = false
plugins = false
skill_search = false
goals = false
send_message_to_user_async = false
default_mode_request_user_input = false
request_permissions = false
[model_providers.zhan]
name = "Zhan"
base_url = "{url}"
env_key = "ZHAN_LOCAL_CREDENTIAL"
wire_api = "responses"
supports_websockets = false
requires_openai_auth = false
request_max_retries = 0
stream_max_retries = 0
"""


def _configure(server, sandbox):
    require(Path.cwd() == Path("/home/work") and os.environ.get("HOME") == "/home/work"
            and [name for _, name in socket.if_nameindex()] == ["lo"])
    with CODEX.open("rb") as stream:
        check_file(stream, 317412152, PIN)
    sandbox.mkdir(parents=True, exist_ok=True)
    subprocess.run(["/usr/bin/git", "init", "--quiet", "--template="], cwd=sandbox, check=True, timeout=8)
    Path("/tmp/conf").write_text("[req]\ndistinguished_name=dn\n[dn]\n")
    subprocess.run(["/usr/bin/openssl", "req", "-x509", "-newkey", "ec", "-pkeyopt", "ec_paramgen_curve:P-256",
                    "-nodes", "-days", "1", "-config", "/tmp/conf", "-keyout", "/tmp/pri", "-out", "/tmp/pub",
                    "-subj", "/CN=127.0.0.1", "-addext", "subjectAltName=IP:127.0.0.1",
                    "-addext", "basicConstraints=critical,CA:FALSE"], check=True, timeout=8,
                   stdin=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    ctx.load_cert_chain("/tmp/pub", "/tmp/pri")
    server.socket = ctx.wrap_socket(server.socket, server_side=True)
    url = f"https://127.0.0.1:{server.server_port}/v1"
    agent = Path("/home/work/.codex")
    agent.mkdir()
    Path("/tmp/instructions").write_text(SYSTEM)
    (agent/"config.toml").write_text(_config(url))
    return dict(CODEX_HOME=str(agent), CODEX_MODEL=MODEL, CONSOLE_CODEX_GATEWAY=url,
                CODEX_CA_CERTIFICATE="/tmp/pub", SSL_CERT_FILE="/tmp/pub", ZHAN_LOCAL_CREDENTIAL=server.nonce)


def request(raw, question):
    data = json.loads(raw.decode(), object_pairs_hook=engine._unique)
    require(type(data) is dict and set(data) == {"model", "stream", "input", "tools", "tool_choice",
            "parallel_tool_calls", "reasoning", "store", "include", "prompt_cache_key", "client_metadata"}
            and data["model"] == MODEL and data["stream"] is True and data["store"] is False and data["tools"] == [])
    first, policy, user = data["input"]
    identifiers = [row.pop("id") for row in data["input"]]
    require(all(type(uid) is str and len(uid) == 40 for uid in identifiers) and len(set(identifiers)) == 3)
    for row, role, value in ((first, "developer", SYSTEM), (user, "user", question)):
        require(row == dict(type="message", role=role, content=[dict(type="input_text", text=value)]))
    part, = policy["content"]
    text = part["text"]
    require(policy == dict(type="message", role="developer", content=[dict(type="input_text", text=text)])
            and type(text) is str and text.startswith("<permissions instructions>") and len(text.encode()) <= 12000)


def response(raw):
    """Validate the complete, unmodified stream before any event reaches the CLI."""
    events = []
    for frame in raw.decode().split("\n\n"):
        if frame in ("", ":"):
            continue
        name, data = frame.split("\n")
        require(data.startswith("data: "))
        event = json.loads(data[6:], object_pairs_hook=engine._unique)
        require(name == "event: " + event["type"])
        events.append(event)
    names = [e["type"] for e in events]
    require(names[:4] == ["response.created", "response.in_progress", "response.output_item.added",
                          "response.content_part.added"]
            and names[-4:] == ["response.output_text.done", "response.content_part.done",
                               "response.output_item.done", "response.completed"]
            and len(names) > 8 and set(names[4:-4]) == {"response.output_text.delta"})
    final = events[-1]["response"]
    require(final["model"] == MODEL and final["status"] == "completed" and final["incomplete_details"] is None
            and final["id"] == events[0]["response"]["id"] == events[1]["response"]["id"])
    item, = final["output"]
    part, = item["content"]
    answer = part["text"]
    require(item == events[-2]["item"] and item["type"] == "message" and item["role"] == "assistant"
            and item["status"] == "completed" and item["id"] == events[2]["item"]["id"]
            and events[2]["item"]["type"] == "message" and events[3]["part"]["type"] == "output_text"
            and part == events[-3]["part"] and part["type"] == "output_text" and answer.strip()
            and answer == events[-4]["text"] == "".join(e["delta"] for e in events[4:-4]))
    usage = final["usage"]
    counts = dict(prompt=usage["input_tokens"], completion=usage["output_tokens"], total=usage["total_tokens"])
    require(all(type(n) is int for n in counts.values()) and 0 < counts["prompt"] <= 4096-64
            and 0 < counts["completion"] <= 64 and counts["total"] == counts["prompt"] + counts["completion"])
    return answer.strip(), counts


class _Meter(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_POST(self):
        server = self.server
        server.requests += 1
        self.close_connection = True
        try:
            require(server.requests == 1 and self.path == "/v1/responses" and not server.error
                    and self.client_address[0] == "127.0.0.1" and not self.headers.get_all("Transfer-Encoding")
                    and self.headers.get_all("Host") == [f"127.0.0.1:{server.server_port}"]
                    and len(self.headers.get_all("Authorization", [])) == 1
                    and compare_digest(self.headers["Authorization"], "Bearer " + server.nonce)
                    and self.headers.get_content_type() == "application/json"
                    and len(self.headers.get_all("Content-Length", [])) == 1)
            length = int(self.headers["Content-Length"])
            require(0 < length <= 32768)
            raw = self.rfile.read(length)
            require(len(raw) == length and server.nonce.encode() not in raw)
            request(raw, server.question)
            server.evidence.update(bodyDigest=sha256(raw).hexdigest(), bodyBytes=length)
            if not server.endpoint:
                server.error = "budget_denied"
                self.send_error(403)
                return
            port, key = server.endpoint
            conn = HTTPConnection("127.0.0.1", port, timeout=167)
            server.calls += 1
            started = monotonic()
            try:
                conn.request("POST", self.path, raw, {"Authorization":"Bearer "+key, "Content-Type":"application/json"})
                reply = conn.getresponse()
                require(reply.status == 200 and reply.headers.get_content_type() == "text/event-stream")
                stream = reply.read(65537)
                require(0 < len(stream) <= 65536 and key.encode() not in stream and server.nonce.encode() not in stream)
                response(stream)
            finally:
                conn.close()
            server.evidence.update(stream=stream.decode(), inferenceMs=round((monotonic()-started)*1000))
        except Exception:
            server.error = "request_or_response_refused"
            self.send_error(400)
            return
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Content-Length", str(len(stream)))
        self.send_header("Connection", "close")
        self.end_headers()
        self.wfile.write(stream)


@contextmanager
def endpoint(question, enabled, sandbox, threads):
    with HTTPServer(("127.0.0.1", 0), _Meter) as server:
        server.nonce, server.question = token_hex(32), question
        server.requests = server.calls = 0
        server.error, server.evidence = None, {}
        env = _configure(server, sandbox)
        from contextlib import nullcontext
        with (_model(threads) if enabled else nullcontext()) as server.endpoint:
            worker = Thread(target=server.serve_forever, kwargs=dict(poll_interval=0.05), daemon=True)
            worker.start()
            try:
                yield server, env
            finally:
                server.shutdown()
                worker.join()
