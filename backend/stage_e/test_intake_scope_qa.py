"""Owner intake boundaries on disposable, commissioned hosts. No server, browser or model."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from itertools import count
import json
from threading import Barrier
from unittest import TestCase

from batch2_protocol import digest
from . import development_intake, engineering, personal_space, test_decision_costs
from . import test_engineering_acceptance, test_work_order
from .project_routes import dispatch
from .routes import PREFIX

PICK = PREFIX + "/personal-intake"
IDEAS = PREFIX + "/deliberations"
DESK = PREFIX + "/workspaces"
NEW = "新稿海棠：请给名册帮助页加上按姓名查找的说明。"
PRIVATE = ("旧稿蓝松", "另一条青竹", "隐藏黄鹂", "讨论紫藤", "理由石榴", "暂放水仙", "撤回木兰")


class IntakeScopeQA(TestCase):
    def setUp(self):
        # Two real order slots, so duplicate claims would have room to succeed.
        self.f = f = test_engineering_acceptance.EngineeringAcceptance()
        self.addCleanup(f.doCleanups)
        f.setUp()
        self.host = f.host
        self.root = f.home / "personal"
        self.root.mkdir(mode=0o700)
        self.personal = personal_space.open_space(self.root, create=True)
        self.sequence = count()

    def call(self, path, body=None, *, host=None):
        status, data, kind = dispatch(host or self.host, path, body)
        self.assertEqual((status, kind), (200, "json"), data)
        return data

    def deny(self, path, body=None, *, host=None):
        status, data, kind = dispatch(host or self.host, path, body)
        self.assertIn(status, (400, 403, 404, 409), data)
        self.assertEqual(kind, "json")
        self.absent(data, (*PRIVATE, NEW, str(self.root)))

    def absent(self, data, markers):
        raw = json.dumps(data, ensure_ascii=False)
        for marker in markers:
            self.assertNotIn(marker, raw)

    def idea(self, text=NEW, **fields):
        return self.call(IDEAS, dict(requestId=f"qa:{next(self.sequence)}", text=text, **fields),
                         host=self.personal)

    def change(self, item, kind, **fields):
        body = dict(kind=kind, expectedRevision=item["revision"],
                    requestId=f"qa:{next(self.sequence)}", **fields)
        return self.call(IDEAS + "/" + item["id"] + "/events", body, host=self.personal)

    def attach(self, host=None):
        from .personal_intake import attach
        host = host or self.host
        self.assertIsNone(attach(host, self.personal))
        landing = self.call(DESK, host=host)
        session = landing["personalIntake"]
        self.assertIsInstance(session, str)
        self.assertTrue(session.strip())
        return session

    def items(self, host=None):
        result = self.call(PICK, host=host)
        self.assertEqual(set(result), {"items"})
        for row in result["items"]:
            self.assertEqual(set(row) - {"goalId"}, {"ref", "title", "revised"})
        return result["items"]

    def selection(self, host=None):
        item, = self.items(host)
        path = PICK + "/" + item["ref"]
        preview = self.call(path, host=host)
        self.assertEqual(preview["ref"], item["ref"])
        self.assertTrue(preview["preview"])
        return path, preview

    def orders(self, host=None):
        with closing(development_intake._db((host or self.host).changes, read_only=True)) as db:
            return [row[0] for row in db.execute("SELECT goal FROM development_orders")]

    def test_explicit_scope_only_current_text_reaches_the_author(self):
        item = self.change(self.idea("旧稿蓝松"), "revise", text=NEW)
        item = self.change(item, "option", option="讨论紫藤")
        item = self.change(item, "choose", option="讨论紫藤", reason="理由石榴")
        self.idea("另一条青竹")
        self.idea("隐藏黄鹂", hidePreview=True)
        self.change(self.idea("暂放水仙"), "pause")
        self.change(self.idea("撤回木兰"), "withdraw")
        # The public personal route cannot create a cost snapshot. Seed an existing
        # private journal entry using the validated synthetic cost fixture.
        costs = test_decision_costs.Journal()
        costs.setUp()
        self.personal.deliberations._store("", 0, dict(kind="fromCosts", costSnapshot=costs.tie),
                                           digest(["qa", "private-costs"]))
        self.assertNotIn("personalIntake", self.call(DESK))
        self.deny(PICK)
        self.deny(PICK, host=self.personal)
        self.attach()
        self.absent(self.call(DESK), (*PRIVATE, NEW, item["id"]))
        choices = self.items()
        self.assertEqual(len(choices), 2)
        row, = [r for r in choices if "新稿海棠" in r["title"]]
        self.assertIs(row["revised"], True)
        self.absent(choices, (PRIVATE[0], *PRIVATE[2:]))
        path = PICK + "/" + row["ref"]
        preview = self.call(path)
        self.assertEqual(preview["text"], NEW)
        self.assertIs(preview["revised"], True)
        self.assertTrue(preview["project"])
        self.assertEqual((preview["engineer"], preview["reviewer"]),
                         (self.f.author.person["member"], self.f.reviewer.person["member"]))
        self.assertEqual([preview[k] for k in ("sources", "files", "limit", "remaining")], [2, 2, 2, 2])
        self.absent(preview, (*PRIVATE, str(self.root)))
        other, = [r for r in choices if r != row]
        post = dict(preview=preview["preview"])
        self.deny(PICK + "/" + other["ref"], post)
        self.deny(path, post, host=self.personal)
        for bad in ({}, dict(preview=True), dict(preview="x"), dict(post, text="代写"),
                    dict(post, reviewer="改派"), dict(post, engineer="改派"), dict(post, limit=3),
                    dict(post, requestId="custom")):
            with self.subTest(fields=list(bad)):
                self.deny(path, bad)
        self.assertEqual(self.orders(), [])
        result = self.call(path, post)
        self.assertEqual(set(result), {"id"})
        goal = result["id"]
        self.assertEqual(self.orders(), [goal])
        self.f.host.changes.queue._step(goal)
        order = engineering.checkout(self.f.data, goal, self.f.author, self.f.home / "checkout")
        self.assertEqual(order["original"], NEW)
        self.absent(order, PRIVATE)
        for file in self.f.data.rglob("*"):
            if file.is_file():
                raw = file.read_bytes()
                for marker in PRIVATE:
                    for token in (marker.encode(), json.dumps(marker)[1:-1].encode()):
                        self.assertNotIn(token, raw, f"personal content in {file.name}")
        self.assertEqual(self.call(IDEAS + "/" + item["id"], host=self.personal), item)
        self.assertEqual(self.call(DESK, host=self.personal)["workspaces"], [])

    def test_stale_visibility_and_both_live_grants(self):
        item = self.idea()
        self.attach()
        path, before = self.selection()
        changed = self.change(item, "revise", text="请更新筛选框的帮助。")
        self.deny(path, dict(preview=before["preview"]))
        path, current = self.selection()
        self.assertEqual(current["text"], changed["text"])
        self.assertNotEqual(current["preview"], before["preview"])
        post = dict(preview=current["preview"])
        for root, name in ((self.root / "desk", "DELIBERATIONS_REVOKED"), (self.root / "desk", "REVOKED"),
                           (self.f.work, "DEVELOPMENT_REVOKED"), (self.f.work, "GOVERNANCE_REVOKED")):
            with self.subTest(name=name):
                marker = root / name
                marker.touch()
                try:
                    self.deny(PICK)
                    self.deny(path)
                    self.deny(path, post)
                finally:
                    marker.unlink()
        for kind, args, restore in (("visibility", {"hidePreview": True}, ("visibility", {"hidePreview": False})),
                                    ("pause", {}, ("resume", {})), ("withdraw", {}, None)):
            path, current = self.selection()
            changed = self.change(changed, kind, **args)
            self.assertEqual(self.items(), [])
            self.deny(path)
            self.deny(path, dict(preview=current["preview"]))
            if restore:
                changed = self.change(changed, restore[0], **restore[1])
        self.assertEqual(self.orders(), [])

    def test_unsent_preview_expires_with_the_session(self):
        self.idea()
        first = self.attach()
        path, previous = self.selection()
        self.host.close()
        self.host = self.f.open_host(self.f.work)
        self.deny(PICK)
        self.assertNotEqual(self.attach(), first)
        current_path, fresh = self.selection()
        self.deny(path, dict(preview=previous["preview"]))
        self.deny(current_path, dict(preview=previous["preview"]))
        self.assertEqual(self.orders(), [])
        self.assertEqual(fresh["remaining"], 2)

    def test_cross_project_preview_and_quota_are_not_transferable(self):
        self.idea()
        self.attach()
        path, first = self.selection()
        other = test_work_order.Issued()
        self.addCleanup(other.doCleanups)
        other.initialize({})
        self.attach(other.host)
        second_path, second = self.selection(other.host)
        self.assertEqual(second["remaining"], 1)
        self.deny(second_path, dict(preview=first["preview"]), host=other.host)
        self.deny(path, dict(preview=second["preview"]))
        self.assertEqual(self.orders(other.host), [])
        status, view, _ = other.send()
        self.assertEqual(status, 200)
        self.deny(second_path, dict(preview=second["preview"]), host=other.host)
        self.assertEqual(self.orders(other.host), [view["id"]])
        self.assertEqual(self.orders(), [])

    def test_concurrent_submit_lost_reply_cold_reopen_then_rewrite(self):
        item = self.idea()
        initial_session = self.attach()
        path, preview = self.selection()
        post = dict(preview=preview["preview"])
        gate = Barrier(2)

        def submit():
            gate.wait(timeout=15)
            return dispatch(self.host, path, post.copy())

        with ThreadPoolExecutor(max_workers=2) as pool:
            futures = [pool.submit(submit) for _ in range(2)]
            attempts = [future.result(timeout=60) for future in futures]
        self.assertTrue(any(code == 200 for code, _, _ in attempts), attempts)
        # Recover without using either HTTP reply as a source of the goal ID.
        self.host.close()
        self.host = self.f.open_host(self.f.work)
        self.assertNotIn("personalIntake", self.call(DESK))
        self.deny(path, post)
        self.personal = personal_space.open_space(self.root)
        self.assertNotEqual(self.attach(), initial_session)
        path, recovered = self.selection()
        goal = recovered["goalId"]
        self.assertEqual(self.orders(), [goal])
        self.assertEqual(recovered["remaining"], 1)
        for code, data, _ in attempts:
            self.assertIn(code, (200, 409), data)
            if code == 200:
                self.assertEqual(data, {"id": goal})
        self.change(item, "revise", text="后续想法不得替换旧单。")
        path, revised = self.selection()
        self.assertTrue(revised["changedSinceOrder"])
        self.assertEqual(revised["goalId"], goal)
        code, data, _ = dispatch(self.host, path, dict(preview=revised["preview"]))
        self.assertIn(code, (200, 403, 409), data)
        if code == 200:
            self.assertEqual(data, {"id": goal})
        self.assertEqual(self.orders(), [goal])
        view = self.call(DESK + "/" + goal)
        self.assertEqual(view["development"]["original"], NEW)
        self.assertFalse(view["projectDelivery"]["accepted"])
        self.assertEqual(view["development"]["calls"], [])

    def test_personal_revoke_before_registration_never_stores_the_text(self):
        from unittest.mock import patch
        self.idea()
        self.attach()
        path, preview = self.selection()
        original = development_intake._register
        revoked = self.root / "desk/DELIBERATIONS_REVOKED"

        def revoke_before_register(*args, **kwargs):
            revoked.touch()
            return original(*args, **kwargs)

        with patch.object(development_intake, "_register", side_effect=revoke_before_register) as register:
            self.deny(path, dict(preview=preview["preview"]))
            register.assert_called_once()
        self.assertEqual(self.orders(), [])
        for file in self.f.data.rglob("*"):
            if file.is_file():
                raw = file.read_bytes()
                self.assertFalse(NEW.encode() in raw or json.dumps(NEW)[1:-1].encode() in raw,
                                 "A denied transfer left personal text in " + file.parent.name)

    def test_crash_after_commit_before_projection_preserves_one_order(self):
        from unittest.mock import patch
        self.idea()
        self.attach()
        path, preview = self.selection()
        with patch.object(development_intake, "_project", side_effect=OSError("fixture interruption")):
            code, _, _ = dispatch(self.host, path, dict(preview=preview["preview"]))
        self.assertEqual(code, 503)
        goal, = self.orders()
        self.host.close()
        self.host = self.f.open_host(self.f.work)
        self.assertNotIn("personalIntake", self.call(DESK))
        self.personal = personal_space.open_space(self.root)
        self.attach()
        path, recovered = self.selection()
        self.assertEqual((recovered["goalId"], recovered["remaining"]), (goal, 1))
        self.assertEqual(self.call(path, dict(preview=recovered["preview"])), {"id": goal})
        self.assertEqual(self.orders(), [goal])

    def test_last_grant_check_rolls_back_pending_payload_and_quota(self):
        from unittest.mock import patch
        self.idea()
        self.attach()
        path, preview = self.selection()
        original = development_intake._register

        def revoke_after_register(manager, db, *args, **kwargs):
            ref = original(manager, db, *args, **kwargs)
            self.assertTrue(db.in_transaction)
            pending, = db.execute("SELECT record FROM development_pending WHERE mandate=?", (ref,)).fetchone()
            self.assertEqual(json.loads(pending)["body"]["text"], NEW)
            (self.root / "desk/DELIBERATIONS_REVOKED").touch()
            return ref

        with patch.object(development_intake, "_register", side_effect=revoke_after_register) as register:
            self.deny(path, dict(preview=preview["preview"]))
            register.assert_called_once()
        with closing(development_intake._db(self.host.changes, read_only=True)) as db:
            for table in ("development_pending", "development_orders", "development_retries", "requests"):
                self.assertEqual(db.execute(f"SELECT COUNT(*) FROM {table}").fetchone(), (0,), table)
        for file in self.f.data.rglob("*"):
            if file.is_file():
                raw = file.read_bytes()
                self.assertFalse(NEW.encode() in raw or json.dumps(NEW)[1:-1].encode() in raw,
                                 "Personal text survived rollback in " + file.name)

    def test_pending_payload_check_and_retirement_on_publication(self):
        from unittest.mock import patch
        from batch2_protocol import Refusal
        from .request_identity import request_digest
        item = self.change(self.idea("旧稿蓝松"), "revise", text=NEW)
        self.change(item, "option", option="讨论紫藤")
        self.attach()
        path, preview = self.selection()
        manager = self.host.changes
        with patch.object(development_intake, "_project", side_effect=OSError("fixture interruption")):
            self.assertEqual(dispatch(self.host, path, dict(preview=preview["preview"]))[0], 503)
        with closing(development_intake._db(manager)) as db, db:
            row, = db.execute("SELECT mandate, record FROM development_pending").fetchall()
            ref, payload = row
            mandate = json.loads(payload)
            goal = mandate["goal"]
            self.assertEqual(mandate["body"]["text"], NEW)
            self.assertEqual(digest(["mandate", mandate]), ref)
            self.assertEqual(db.execute("SELECT goal,mandate FROM development_orders").fetchall(), [(goal,ref)])
            self.assertEqual(db.execute("SELECT goal,digest FROM requests").fetchall(),
                             [(goal, request_digest(mandate["body"]))])
            self.absent(mandate, (*PRIVATE, item["id"]))
            changed = dict(mandate, body=dict(mandate["body"], text="不应发布的交接内容"))
            db.execute("UPDATE development_pending SET record=?", (json.dumps(changed),))
        pointer = manager.wb.gdir(goal) / "mandate.json"
        with self.assertRaises(Refusal):
            development_intake._project(manager, goal, ref)
        self.assertFalse(pointer.exists())
        with closing(development_intake._db(manager)) as db, db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM development_pending").fetchone(), (1,))
            db.execute("UPDATE development_pending SET record=?", (payload,))
        self.host.close()
        self.host = self.f.open_host(self.f.work)
        self.assertEqual(self.host.changes.mandate(goal), mandate)
        self.assertEqual(json.loads(pointer.read_bytes()), ref)
        self.assertEqual(self.orders(), [goal])
        with closing(development_intake._db(self.host.changes, read_only=True)) as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM development_pending").fetchone(), (0,))
        for dbfile in self.host.workbench.root.glob(".requests.sqlite3*"):
            self.assertNotIn(NEW.encode(), dbfile.read_bytes(), dbfile.name)
