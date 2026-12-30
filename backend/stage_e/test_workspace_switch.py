"""ZM-05 offline loopback tests. Use the checkout launcher, no operator or model."""
import base64
import fcntl
import io
import json
import os
import runpy
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing, contextmanager, redirect_stderr, redirect_stdout
from http.client import HTTPConnection
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event, Thread
from types import SimpleNamespace
from unittest import TestCase, mock
from urllib.parse import parse_qs, urlsplit

from stage_e import engineering, personal_space, project_server, session_reuse, workspace_switch
from stage_e.planner import REPO
from stage_e.project_routes import dispatch
from stage_e.routes import PREFIX
from verification.review_sources import checksum


SHELF = "/project-shelf"
INTAKE = "/personal-intake"
DESK = "/workspaces"


class _Terminal(io.StringIO):
    def isatty(self):
        return True


class WorkspaceSwitch(TestCase):
    installed = None

    def setUp(self):
        self.home = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.profile = self.home / "personal"
        self.output = self.enterContext(redirect_stdout(_Terminal()))
        self.enterContext(redirect_stderr(io.StringIO()))
        self.enterContext(mock.patch.object(sys, "argv", ["start.py"]))
        self.enterContext(mock.patch.dict(os.environ, STAGE_E_MODEL_ALLOW_PAID="0",
                                          STAGE_E_MODEL_ROUTE_FILE="", GIT_OPTIONAL_LOCKS="0",
                                          GENAI_SPANS_DB=str(self.home / "spans.sqlite3")))
        self.launcher = self.installed[0] if self.installed else runpy.run_path(str(REPO / "scripts/zhan_project.py"))
        raw = b"export const title = 'list';\n"
        people = {r: engineering.create(self.home / r, r, "qa-" + r, r + "-fixture")
                  for r in ("engineer", "reviewer")}
        self.form = dict(title="名册", orders=2, **people,
                         files=[dict(path="src/title.ts", size=len(raw), sha256=checksum(raw))])
        self.contents = [base64.b64encode(raw).decode("ascii")]
        if not (project_server.STATIC / "stage-e-genui.html").is_file():
            # No static routes are exercised. The checkout also ships the HTML entry.
            self.enterContext(mock.patch.object(project_server, "STATIC", REPO))
        self.servers = []
        self.thread = None
        serve = project_server.QuietServer.serve_forever

        def observe(server):
            self.servers.append(server)
            self.ready.set()
            return serve(server, poll_interval=0.03)

        self.enterContext(mock.patch.object(project_server.QuietServer, "serve_forever", observe))
        self.addCleanup(self.stop)

    def test_private_connections_are_unmounted_only_during_the_project(self):
        values=dict(crew_local=("a","b","c"),crew_calls=2,quota_provider=["minimax"],chat_alternate="alternate",
                    local_approvals=True,feishu_state="private",feishu_target="private",issue_policy="private",issue_target="private")
        args=SimpleNamespace(data=self.profile,from_personal=None,chat_engine="primary",**values)
        desk=workspace_switch.Desktop(self.profile)
        visits=[]
        def inspect(opts,seal,app):
            visits.append(opts)
            app.pending={1:SimpleNamespace(data=self.home/"project"),2:SimpleNamespace(data=None)}.get(len(visits))
        with mock.patch.object(desk,"check_owner",return_value=True):
            desk.run(args,None,inspect)
        first,inside,last=visits
        for name,original in values.items():
            self.assertEqual(getattr(first,name),original)
            self.assertFalse(getattr(inside,name))
            self.assertEqual(getattr(last,name),original)
        self.assertEqual(inside.chat_engine,"primary")
        self.assertEqual(inside.from_personal,self.profile)
        self.assertEqual(last.data,self.profile)

    def start(self):
        self.ready = Event()
        self.output.seek(0)
        self.output.truncate()
        self.failure = None
        args = SimpleNamespace(data=self.profile, from_personal=None, source=None,
                               orders=None, engineer=None, reviewer=None, port=0, link=True, browser=False)

        def run():
            try:
                # Exercise the installed controller with the real checkout server.
                # The source launcher uses its own read-only Git preflight in place of a package seal.
                seal = self.installed[1] if self.installed else None
                workspace_switch.Desktop(self.profile).run(args, seal, self.launcher["serve"])
            except BaseException as exc:
                self.failure = exc
                self.ready.set()

        self.thread = Thread(target=run, daemon=True)
        self.thread.start()
        self.assertTrue(self.ready.wait(30))
        if self.failure:
            raise self.failure
        link, = (s for s in self.output.getvalue().splitlines() if "#launch=" in s)
        self.connect(link)

    def stop(self):
        if self.thread is None:
            return
        if self.thread.is_alive() and self.servers:
            self.servers[-1].shutdown()
        self.thread.join(15)
        self.assertFalse(self.thread.is_alive())
        self.thread = None
        if self.failure:
            raise self.failure
        self.locked(self.profile, False)
        self.assert_stopped(self.servers[-1])

    def assert_stopped(self, server):
        self.assertEqual(server.fileno(), -1)
        self.assertFalse(hasattr(server.stage_e, "project_shelf"))
        self.assertFalse(session_reuse.session_valid({"Cookie": self.cookie}))
        host = server.stage_e_project_host
        self.assertFalse(hasattr(host, "auto_flow"))
        if hasattr(host, "changes"):
            self.assertTrue(host.changes.queue.stopping.is_set())

    def locked(self, data, held=True):
        with (data / ".running").open("rb") as fd:
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                self.assertTrue(held)
            else:
                self.assertFalse(held)

    def call(self, path, body=None, *, status=200, authenticated=True):
        headers = {"Origin": f"http://127.0.0.1:{self.port}", "Content-Type": "application/json"}
        if authenticated:
            headers["Cookie"] = self.cookie
        with closing(HTTPConnection("127.0.0.1", self.port, timeout=40)) as conn:
            conn.request("GET" if body is None else "POST", PREFIX + path,
                         None if body is None else json.dumps(body), headers)
            with conn.getresponse() as response:
                self.assertEqual(response.status, status, path)
                self.assertEqual(response.getheader("Cache-Control"), "no-store")
                if path == "/launch" and status == 200:
                    self.cookie = response.getheader("Set-Cookie").split(";", 1)[0]
                result = json.loads(response.read())
                if status != 200:
                    self.assertNotIn("launch", result)
                return result

    def connect(self, link):
        parts = urlsplit(link)
        self.assertEqual((parts.scheme, parts.hostname, parts.path, parts.query),
                         ("http", "127.0.0.1", "/stage-e-genui.html", ""))
        self.port = parts.port
        code, = parse_qs(parts.fragment)["launch"]
        self.call("/launch", dict(code=code), authenticated=False)
        self.call("/launch", dict(code=code), authenticated=False, status=403)
        self.assertEqual(self.servers[-1].server_port, self.port)
        self.locked(self.profile)

    def switch(self, action, body, mode):
        old = self.servers[-1]
        destination = self.call(SHELF + "/" + action, body)
        self.assertEqual(set(destination), {"launch"})
        self.assert_stopped(old)
        self.connect(destination["launch"])
        self.assertNotEqual(self.port, old.server_port)
        desk = self.call(DESK)
        self.assertEqual(desk["projectShelf"]["mode"], mode)
        return desk

    def preview(self):
        view = self.call(SHELF + "/preview", dict(form=self.form))
        return view["id"], dict(form=self.form, contents=self.contents, preview=view["preview"])

    def inspect(self, key):
        view = self.call(SHELF + "/" + key)
        return view["remaining"], dict(id=key, preview=view["preview"])

    def test_only_explicit_order_spends_quota_and_survives_cold_restart(self):
        self.start()
        self.assertEqual(self.call(SHELF), dict(items=[], blocked=0))
        text = "把名册页标题改为成员列表。"
        note = self.call("/deliberations", dict(text=text, requestId="qa:idea"))
        key, create = self.preview()
        # A browser with an open event stream must not block release of the first desk.
        with closing(HTTPConnection("127.0.0.1", self.port, timeout=10)) as stream:
            stream.request("GET", PREFIX + "/events", headers={
                "Origin": f"http://127.0.0.1:{self.port}", "Cookie": self.cookie})
            with stream.getresponse() as events:
                self.assertEqual(events.status, 200)
                self.assertEqual(events.readline(), b"event: hello\n")
                desk = self.switch("create", create, "project")
                ending=events.read()
                self.assertNotIn(b"event: change", ending)
                self.assertIn(b"event: retired\ndata: {}\n\n", ending)
        self.assertEqual(desk["workspaces"], [])
        self.assertTrue(desk["development"]["commissioned"])
        self.assertEqual(desk["projectShelf"]["title"], self.form["title"])
        project = self.servers[-1].stage_e.personal_intake.data
        self.locked(project)
        self.assertEqual(self.launcher["orders"](project)["goals"], [])
        self.call(SHELF, status=403)
        item, = self.call(INTAKE)["items"]
        path = INTAKE + "/" + item["ref"]
        offer = self.call(path)
        self.assertEqual((offer["text"], offer["remaining"]), (text, 2))
        goal = self.call(path, dict(preview=offer["preview"]))["id"]
        go_back = dict(session=desk["projectShelf"]["session"])
        self.switch("return", go_back, "personal")
        self.locked(project, False)
        self.assertEqual(self.call("/deliberations/" + note["id"]), note)
        left, reopen = self.inspect(key)
        self.assertEqual(left, 1)
        self.stop()
        self.start()
        self.call(SHELF + "/reopen", reopen, status=409)
        left, fresh = self.inspect(key)
        self.assertEqual(left, 1)
        desk = self.switch("reopen", fresh, "project")
        self.assertEqual([w["id"] for w in desk["workspaces"]], [goal])
        self.call(SHELF + "/return", go_back, status=409)
        item, = self.call(INTAKE)["items"]
        self.assertEqual(item["goalId"], goal)
        self.stop()
        self.locked(project, False)
        self.assertEqual([g["goal"] for g in self.launcher["orders"](project)["goals"]], [goal])

    def test_personal_grant_cannot_be_restored_by_returning(self):
        # Exercise the launcher's larger import allowance with a real UTF-8 source.
        raw = b"// component\n" * 65000
        self.form["files"][0].update(size=len(raw), sha256=checksum(raw))
        self.contents = [base64.b64encode(raw).decode("ascii")]
        self.assertGreater(len(self.contents[0]), 1_000_000)
        self.start()
        _, create = self.preview()
        project = self.switch("create", create, "project")
        marker = self.profile / "desk" / "DELIBERATIONS_REVOKED"
        marker.touch()
        self.call(INTAKE, status=403)
        self.call(SHELF + "/return", dict(session=project["projectShelf"]["session"]), status=403)
        self.assertEqual(self.call(DESK)["projectShelf"]["mode"], "project")

    def test_local_shelf_requires_active_launcher_and_current_personal_grant(self):
        self.profile.mkdir(mode=0o700)
        plain = personal_space.open_space(self.profile, create=True)
        self.assertNotIn("projectShelf", dispatch(plain, PREFIX + DESK)[1])
        self.assertEqual(dispatch(plain, PREFIX + SHELF)[0], 403)
        self.start()
        self.call(SHELF, authenticated=False, status=403)
        self.call(SHELF + "/preview", dict(form=self.form), authenticated=False, status=403)
        _, create = self.preview()
        self.call(SHELF + "/create", create, authenticated=False, status=403)
        self.stop()
        self.start()
        self.call(SHELF + "/create", create, status=409)
        _, fresh = self.preview()
        self.call(SHELF + "/create", dict(fresh, form=dict(self.form, orders=3)), status=409)
        self.assertEqual(self.call(SHELF), dict(items=[], blocked=0))
        (self.profile / "desk/DELIBERATIONS_REVOKED").touch()
        self.assertNotIn("projectShelf", self.call(DESK))
        self.call(SHELF, status=403)
        self.call(SHELF + "/create", fresh, status=403)
        self.assertFalse(self.servers[-1].desktop_turn.shelf.root.exists())

    def test_contended_registered_project_returns_to_personal_with_no_new_order(self):
        self.start()
        key, create = self.preview()
        shelf = self.servers[-1].desktop_turn.shelf
        # Registration completed, then the launcher stopped before it could take the project lock.
        project = shelf.create(**create)
        self.stop()
        self.start()
        self.assertEqual(self.call(SHELF)["items"][0]["id"], key)
        _, reopen = self.inspect(key)
        with (project / ".running").open("ab") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            desk = self.switch("reopen", reopen, "personal")
            self.assertTrue(desk["projectShelf"]["unavailable"])
            self.assertFalse((project / "work").exists())
        self.call(SHELF + "/reopen", reopen, status=409)
        remaining, fresh = self.inspect(key)
        self.assertEqual(remaining, 2)
        desk = self.switch("reopen", fresh, "project")
        self.assertEqual(desk["workspaces"], [])
        self.locked(project)
        (project / "work/DEVELOPMENT_REVOKED").touch()
        self.call(SHELF + "/return", dict(session=desk["projectShelf"]["session"]), status=403)
        self.stop()
        self.locked(project, False)
        self.start()
        self.assertEqual(self.call(SHELF), dict(items=[], blocked=1))
        self.call(SHELF + "/reopen", fresh, status=409)

    def wait_until(self, condition):
        deadline = time.monotonic() + 10
        while not condition():
            self.assertLess(time.monotonic(), deadline)
            time.sleep(0.01)

    @contextmanager
    def pending_read(self, pool, status=200):
        # Keep one real GET inside the shelf until the test releases the directory lock.
        turn = self.servers[-1].desktop_turn
        self.wait_until(lambda: turn.busy == 0)
        fd = os.open(self.profile, os.O_DIRECTORY | os.O_RDONLY)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX)
            with mock.patch.object(turn.shelf, "list", wraps=turn.shelf.list) as listing:
                reader = pool.submit(self.call, SHELF, status=status)
                self.wait_until(lambda: listing.called)
                yield reader
        finally:
            os.close(fd)

    def test_switch_cannot_retire_a_scope_with_accepted_chat_work(self):
        from . import dialogue, dialogue_store
        from .roster import bot_id
        from uuid import uuid4
        self.start()
        _, create = self.preview()
        turn = self.servers[-1].desktop_turn
        host = turn.host
        self.call("/dialogue")
        service = host.dialogue
        mid = bot_id("muse")
        note = dict(requestId=str(uuid4()), room=str(uuid4()), kind="direct", title="", people=[mid],
                    revision=0, mode="ask", text="先比较两种方案", to=mid, quote=None, connection=service.revision)
        with host.deliberations._db(write=True) as db:
            scope = dict(model="reservation-only",remaining=1,revision=service.revision)
            dialogue_store.append(db,note,service.profiles(),scope,dialogue.describe)
        for phase in ("queued","running"):
            with self.subTest(phase=phase):
                self.assertIs(self.call(SHELF+"/create",create,status=409).get("pendingReplies"),True)
                self.assertFalse(turn.closing or turn.shelf.root.exists() or turn.desktop.pending)
                if phase=="queued":
                    self.assertIsNotNone(service._take())
        self.call("/dialogue/stop",dict(requestId=note["requestId"]))
        self.assertEqual(self.switch("create",create,"project")["workspaces"],[])

    def test_switch_drains_readers_and_rejects_second_confirmation(self):
        self.start()
        _, create = self.preview()
        turn = self.servers[-1].desktop_turn
        with ThreadPoolExecutor(max_workers=2) as pool:
            with self.pending_read(pool) as reader:
                moving = pool.submit(self.switch, "create", create, "project")
                self.wait_until(lambda: turn.closing)
                reply = self.call(SHELF + "/create", create, status=409)
                self.assertIs(reply.get("switchBusy"), True)
                self.assertFalse(moving.done())
                self.assertFalse(turn.shelf.root.exists())
            self.assertEqual(reader.result(), dict(items=[], blocked=0))
            self.assertEqual(moving.result()["workspaces"], [])
        self.assertEqual(len(self.servers), 2)
        self.wait_until(lambda: turn.busy == 0)

    def test_two_admitted_confirmations_report_one_conflict(self):
        """Both pass request admission before either begins a workspace switch."""
        self.start()
        key, create = self.preview()
        turn = self.servers[-1].desktop_turn
        entered = Event()
        switch = turn._switch

        def competing(action, body):
            if not entered.is_set():
                entered.set()
                self.wait_until(lambda: turn.closing)
            return switch(action, body)

        with mock.patch.object(turn, "_switch", competing), ThreadPoolExecutor(max_workers=1) as pool:
            other = pool.submit(self.call, SHELF + "/create", create, status=409)
            self.assertTrue(entered.wait(20))
            opened = self.switch("create", create, "project")
            self.assertIs(other.result().get("switchBusy"), True)
        self.assertEqual(opened["workspaces"], [])
        self.assertEqual(len(self.servers), 2)
        self.assertTrue((turn.shelf.root / key / "project").is_dir())

    def test_pending_shelf_access_cannot_outlive_shutdown(self):
        self.start()
        with ThreadPoolExecutor(max_workers=1) as pool:
            with self.pending_read(pool, status=403) as reader:
                self.stop()
            reader.result()
