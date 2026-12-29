"""Independent loopback exercise. All ideas, projects and authorizations are disposable."""
from base64 import b64decode
from hashlib import sha256
from itertools import count
from unittest import TestCase
from urllib.parse import parse_qs, urlsplit

from . import test_workspace_switch as loop

SHELF, DESK, PICK = loop.SHELF, loop.DESK, loop.INTAKE
FOLLOW = SHELF + "/follow-ups"
IDEAS = "/deliberations"
ASK = "把名册页标题改为成员列表。"
OTHER = "给成员列表添加姓名筛选。"
FIELDS = {"id", "title", "topicId", "revision", "changed", "phase", "link"}


class FollowUps(TestCase):
    def setUp(self):
        # Reuse only the existing temporary desktop and HTTP client. Obtain a
        # fresh one-use link from the real launcher for every workspace.
        self.w = w = loop.WorkspaceSwitch()
        self.addCleanup(w.doCleanups)
        w.setUp()
        self.call = w.call
        self.ids = count()
        self.projects = {}
        def connect(link):
            parts = urlsplit(link)
            self.assertEqual((parts.scheme, parts.hostname), ("http", "127.0.0.1"))
            w.port = parts.port
            code, = parse_qs(parts.fragment)["launch"]
            self.call("/launch", dict(code=code), authenticated=False)
            w.locked(w.profile)
        w.connect = connect
        w.start()

    def idea(self, text=ASK):
        return self.call(IDEAS, dict(requestId=f"idea-{next(self.ids)}", text=text))

    def change(self, note, kind, **extra):
        return self.call(IDEAS+"/"+note["id"]+"/events", dict(
            expectedRevision=note["revision"], requestId=f"edit-{next(self.ids)}",
            kind=kind, **extra))

    def create(self, title="甲工程"):
        self.w.form["title"] = title
        key, body = self.w.preview()
        project = self.w.switch("create", body, "project")
        self.assertNotIn("focusGoal", project["projectShelf"])
        data = self.w.servers[-1].stage_e.personal_intake.data
        self.projects[key] = (title, data)
        return key

    def order(self, text=ASK):
        row, = [r for r in self.call(PICK)["items"] if r["title"] == text]
        path = PICK+"/"+row["ref"]
        preview = self.call(path)
        self.assertEqual(preview["text"], text)
        return self.call(path, dict(preview=preview["preview"]))["id"]

    def back(self):
        desk = self.call(DESK)["projectShelf"]
        self.w.switch("return", dict(session=desk["session"]), "personal")

    def inspect(self, key, remaining):
        left, body = self.w.inspect(key)
        self.assertEqual(left, remaining)
        return body

    def check_goal(self, gid, original):
        goal = self.call(DESK+"/"+gid)
        self.assertEqual(goal["development"]["original"], original)
        self.assertEqual(goal["development"]["calls"], [])
        self.assertFalse(goal["projectDelivery"]["accepted"])

    def snapshot(self, key):
        # Read only when this desk has returned to personal mode. Include all
        # project files, not only the marker for the expected work order.
        _, data = self.projects[key]
        self.w.locked(data, False)
        self.assertEqual((data/"samples/src/title.ts").read_bytes(), b64decode(self.w.contents[0]))
        self.assertFalse(list(data.rglob("acceptance.json")))
        return {p.relative_to(data): (sha256(p.read_bytes()).hexdigest(), p.stat().st_mtime_ns)
                for p in data.rglob("*") if p.is_file()}

    def test_ordinary_reopen_no_implicit_order(self):
        note = self.idea()
        key = self.create()
        gid = self.order()
        self.assertEqual(self.order(), gid)
        self.back()
        body = self.inspect(key, 1)
        desk = self.w.switch("reopen", body, "project")
        self.assertNotIn("focusGoal", desk["projectShelf"])
        self.assertEqual([w["id"] for w in desk["workspaces"]], [gid])
        self.check_goal(gid, ASK)
        self.back()
        self.inspect(key, 1)
        self.assertEqual(self.call(IDEAS+"/"+note["id"]), note)
        self.snapshot(key)

    def follow(self, *expected, blocked=0):
        self.assertIs(self.call(DESK)["projectShelf"].get("followUps"), True)
        result = self.call(FOLLOW)
        self.assertEqual(set(result), {"items", "blocked"})
        self.assertIs(type(result["blocked"]), int)
        self.assertEqual(result["blocked"], blocked)
        actual = {}
        for row in result["items"]:
            self.assertEqual(set(row), FIELDS)
            self.assertRegex(row["link"], r"^[0-9a-f]{64}\Z")
            self.assertIs(type(row["changed"]), bool)
            self.assertIs(type(row["revision"]), int)
            pair = row["id"], row["topicId"]
            self.assertNotIn(pair, actual)
            actual[pair] = row
        self.assertEqual(set(actual), {(key, note["id"]) for key, note, _, _ in expected})
        self.assertEqual(len({i["link"] for i in actual.values()}), len(actual))
        links = []
        for key, note, changed, phase in expected:
            item = actual[key, note["id"]]
            self.assertEqual((item["title"], item["revision"], item["changed"], item["phase"]),
                             (self.projects[key][0], note["revision"], changed, phase))
            links.append(item["link"])
        return links

    def denied(self, body):
        from contextlib import closing
        from http.client import HTTPConnection
        import json
        with closing(HTTPConnection("127.0.0.1", self.w.port, timeout=40)) as connection:
            connection.request("POST", loop.PREFIX+SHELF+"/reopen", json.dumps(body), {
                "Origin": f"http://127.0.0.1:{self.w.port}", "Content-Type": "application/json",
                "Cookie": self.w.cookie})
            with connection.getresponse() as response:
                status = response.status
                self.assertNotIn("launch", json.loads(response.read()))
        self.assertEqual(self.call(DESK)["projectShelf"]["mode"], "personal")
        self.assertIn(status, (403, 409))

    def focused(self, body, gid, original, goals):
        desk = self.w.switch("reopen", body, "project")
        self.assertEqual(desk["projectShelf"]["focusGoal"], gid)
        self.assertEqual({w["id"] for w in desk["workspaces"]}, set(goals))
        self.check_goal(gid, original)

    def test_same_words_do_not_create_a_link(self):
        note = self.idea()
        key = self.create()
        direct = self.call("/goals", dict(text=ASK, requestId="plain-one"))["id"]
        self.back()
        self.follow()
        self.w.switch("reopen", self.inspect(key, 1), "project")
        alias = self.order()
        self.assertEqual(alias, direct)
        self.back()
        other = self.idea()
        self.assertNotEqual(note["id"], other["id"])
        before = self.snapshot(key)
        for _ in range(3):
            link, = self.follow((key, note, False, "recorded"))
        self.assertEqual(self.snapshot(key), before)
        self.assertEqual(self.call(IDEAS+"/"+other["id"]), other)
        self.focused(dict(self.inspect(key, 1), link=link), direct, ASK, [direct])
        self.back()
        self.inspect(key, 1)

    def test_two_orders_focus_and_revised_or_hidden_note(self):
        note, other = self.idea(), self.idea(OTHER)
        key = self.create()
        one, two = self.order(), self.order(OTHER)
        self.assertNotEqual(one, two)
        self.back()
        second = (key, other, False, "recorded")
        first, _ = self.follow((key, note, False, "recorded"), second)
        body = self.inspect(key, 0)
        prior = dict(body, link=first)
        latest = self.change(note, "revise", text="改写后只讨论，不应自动派工。")
        self.denied(prior)
        changed, _ = self.follow((key, latest, True, "recorded"), second)
        self.assertNotEqual(first, changed)
        self.focused(dict(body, link=changed), one, ASK, [one, two])
        self.check_goal(two, OTHER)
        self.back()
        for kind, attrs, restore in (
                ("visibility", {"hidePreview": True}, ("visibility", {"hidePreview": False})),
                ("pause", {}, ("resume", {})), ("withdraw", {}, None)):
            link, _ = self.follow((key, latest, True, "recorded"), second)
            body = dict(self.inspect(key, 0), link=link)
            latest = self.change(latest, kind, **attrs)
            self.denied(body)
            self.follow(second)
            if restore:
                latest = self.change(latest, restore[0], **restore[1])
        link, = self.follow(second)
        self.focused(dict(self.inspect(key, 0), link=link), two, OTHER, [one, two])
        self.check_goal(one, ASK)
        self.back()
        self.inspect(key, 0)
        self.assertEqual(self.call(IDEAS+"/"+note["id"]), latest)
        self.assertEqual(self.call(IDEAS+"/"+other["id"]), other)

    def test_one_note_two_projects_and_isolated_read_failures(self):
        note = self.idea()
        a = self.create("甲工程")
        one = self.order()
        self.back()
        b = self.create("乙工程")
        two = self.order()
        self.assertNotEqual(one, two)
        self.back()
        left, right = (a, note, False, "recorded"), (b, note, False, "recorded")
        links = self.follow(left, right)
        self.denied(dict(self.inspect(b, 1), link=links[0]))
        self.denied(dict(self.inspect(a, 1), link=links[1]))
        self.w.stop()
        self.w.start()
        # Only the link is stale. Use a freshly confirmed project preview.
        self.denied(dict(self.inspect(a, 1), link=links[0]))
        self.denied(dict(self.inspect(b, 1), link=links[1]))
        data = self.projects[a][1]
        good = self.snapshot(b)
        for missing in ("samples/src/title.ts", "work/goals/"+one+"/mandate.json"):
            old = self.follow(left, right)
            body = dict(self.inspect(a, 1), link=old[0])
            original = data/missing
            backup = original.rename(self.w.home/"withheld")
            try:
                with self.subTest(withheld=original.name):
                    self.follow(right, blocked=1)
                    self.denied(body)
                    self.assertFalse(original.exists())
            finally:
                backup.rename(original)
        for name in ("DEVELOPMENT_REVOKED", "GOVERNANCE_REVOKED"):
            old = self.follow(left, right)
            body = dict(self.inspect(a, 1), link=old[0])
            marker = data/"work"/name
            marker.touch()
            try:
                with self.subTest(marker=name):
                    self.follow(right, blocked=1)
                    self.denied(body)
            finally:
                marker.unlink()
        self.assertEqual(self.snapshot(b), good)
        for key, gid, index in ((a, one, 0), (b, two, 1)):
            link = self.follow(left, right)[index]
            self.focused(dict(self.inspect(key, 1), link=link), gid, ASK, [gid])
            self.back()
            self.inspect(key, 1)
        self.assertEqual(self.call(IDEAS+"/"+note["id"]), note)

    def test_paused_goal_and_personal_withdrawal(self):
        first, second = self.idea(), self.idea(OTHER)
        key = self.create()
        one, two = self.order(), self.order(OTHER)
        self.call(DESK+"/"+one+"/action", dict(action="pause"))
        self.back()
        data = self.projects[key][1]
        self.assertTrue((data/"work/goals"/one/"development-paused").is_file())
        state = self.snapshot(key)
        link, _ = self.follow((key, first, False, "attention"), (key, second, False, "recorded"))
        self.assertEqual(self.snapshot(key), state)
        self.focused(dict(self.inspect(key, 0), link=link), one, ASK, [one, two])
        self.assertTrue(self.call(DESK+"/"+one)["paused"])
        self.back()
        self.inspect(key, 0)
        link, _ = self.follow((key, first, False, "attention"), (key, second, False, "recorded"))
        body = dict(self.inspect(key, 0), link=link)
        state = self.snapshot(key)
        (self.w.profile/"desk/DELIBERATIONS_REVOKED").touch()
        self.assertNotIn("projectShelf", self.call(DESK))
        self.call(FOLLOW, status=403)
        self.call(SHELF+"/reopen", body, status=403)
        self.assertEqual(self.snapshot(key), state)

    def test_two_explicit_sources_one_order_and_revision_without_text_change(self):
        first = self.idea()
        key = self.create()
        gid = self.order()
        self.back()
        second = self.idea()
        self.follow((key, first, False, "recorded"))
        self.w.switch("reopen", self.inspect(key, 1), "project")
        items = self.call(PICK)["items"]
        self.assertEqual(len(items), 2)
        selected, = [item for item in items if "goalId" not in item]
        path = PICK+"/"+selected["ref"]
        offer = self.call(path)
        self.assertEqual(offer["text"], ASK)
        self.assertEqual(gid, self.call(path, dict(preview=offer["preview"]))["id"])
        self.back()
        before = self.snapshot(key)
        first_link, _ = self.follow((key, first, False, "recorded"), (key, second, False, "recorded"))
        body = self.inspect(key, 1)
        # The current version changes even though the original wording is untouched.
        first = self.change(first, "option", option="先观察已有行为")
        self.denied(dict(body, link=first_link))
        self.follow((key, first, False, "recorded"), (key, second, False, "recorded"))
        second = self.change(second, "revise", text=OTHER)
        _, link = self.follow((key, first, False, "recorded"), (key, second, True, "recorded"))
        self.assertEqual(self.snapshot(key), before)
        self.focused(dict(body, link=link), gid, ASK, [gid])
        self.back()
        self.inspect(key, 1)
        self.assertEqual(self.call(IDEAS+"/"+first["id"]), first)
        self.assertEqual(self.call(IDEAS+"/"+second["id"]), second)
