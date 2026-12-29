"""Private, disposable fixtures for the installed launcher's storage contract."""
import base64
from concurrent.futures import ThreadPoolExecutor
import fcntl
import json
import os
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
from unittest import TestCase, mock

from batch2_protocol import Refusal
from verification.review_sources import checksum
from . import engineering, personal_space, test_work_order
from .local_project import _publish
from .project_shelf import Shelf


def _row(name, raw):
    return dict(path=name, size=len(raw), sha256=checksum(raw))


def _snapshot(root):
    return {p.relative_to(root): p.lstat().st_ctime_ns for p in root.rglob("*")}


class ProjectShelf(TestCase):
    def setUp(self):
        self.home = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.enterContext(mock.patch.dict(os.environ, STAGE_E_MODEL_ALLOW_PAID="0",
                                          GENAI_SPANS_DB=str(self.home / "spans.sqlite3")))
        self.enterContext(mock.patch("stage_e.proposal_call.generate", side_effect=AssertionError("no model")))
        self.profile = self.home / "personal"
        self.shelf = self.start(self.profile)
        self.raw = ["button {color:red}\r\n".encode(), "测试\n".encode()]
        self.contents = [base64.b64encode(raw).decode() for raw in self.raw]
        self.public = {r: engineering.create(self.home / r, r, "test-" + r, r + "-fixture")
                       for r in ("engineer", "reviewer")}
        self.form = dict(title="项目 A", orders=1, **self.public,
                         files=[_row("src/view.css", self.raw[0]), _row("a.txt", self.raw[1])])

    def start(self, path):
        path.mkdir(mode=0o700, parents=True)
        personal_space.open_space(path, create=True)
        return Shelf(path, "a" * 32, lambda: True)

    def create(self):
        view = self.shelf.preview(self.form)
        data = self.shelf.create(self.form, view["preview"], self.contents)
        return data, view["id"]

    def test_preview_registration_and_restart_are_read_only_until_confirmed(self):
        before = _snapshot(self.home)
        s = self.shelf
        self.assertEqual(s.list(), dict(items=[], blocked=0))
        view = s.preview(self.form)
        self.assertEqual(view, dict(self.form, id=view["id"], preview=view["preview"], remaining=1))
        with self.assertRaises(ValueError):
            s.inspect(view["id"])
        self.assertEqual(before, _snapshot(self.home))
        data, key = self.create()
        self.assertEqual(key, view["id"])
        self.assertEqual(data.parent.parent.parent, self.profile.parent)
        self.assertFalse((data / "work").exists())
        self.assertFalse((data / "organization").exists())
        self.assertEqual(s.list(), dict(items=[dict(id=key, title="项目 A", orders=1, sources=2)], blocked=0))
        with self.assertRaisesRegex(ValueError, "重开"):
            s.preview(dict(self.form, title="项目 Ａ"))
        with self.assertRaises(ValueError):
            s.reopen(key, view["preview"])
        p = s.inspect(key)
        fresh = Shelf(self.profile, "b" * 32, lambda: True)
        with (data / ".running").open("xb") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            before = _snapshot(self.home)
            self.assertEqual(data, fresh.location(key))
            with self.assertRaises(ValueError):
                fresh.reopen(key, p["preview"])
            q = fresh.inspect(key)
            self.assertEqual(q, dict(view, preview=q["preview"]))
            self.assertEqual(data, fresh.reopen(key, q["preview"]))
            self.assertEqual(before, _snapshot(self.home))

    def test_default_xdg_hidden_parent_keeps_original_name_limits(self):
        self.shelf = self.start(self.home / ".local/share/zhan/personal")
        data, key = self.create()
        self.assertEqual(self.shelf.location(key), data)
        with self.assertRaises(ValueError):
            self.shelf.preview(dict(self.form, title="另一个", files=[_row(".secret", b"")]))

    def test_metadata_only_validates_limits_path_tree_and_independent_grants(self):
        s = self.shelf
        before = _snapshot(self.home)
        bad = [dict(title=t) for t in ("", " ", "..", "a/b", "a\\b", "x" * 41, "ab\u202e")]
        bad += [dict(orders=n) for n in (True, 0, 65, 1.0)]
        bad += [dict(files=[_row(p, b"") for p in paths]) for paths in
                ([], ["/absolute"], ["src/../a"], ["a", "a"], ["a", "A/b"], ["a/b", "a"], ["A/a", "a/b"])]
        f = self.form["files"][0]
        bad += [dict(files=[dict(f, size=n)]) for n in (True, 2097153, -1)]
        bad += [dict(files=[dict(f, path=str(i), size=2097152) for i in range(3)]),
                dict(files=[dict(f, path=str(i)) for i in range(100)]),
                dict(extra=None), dict(reviewer=dict(self.public["reviewer"], private="PRIVATE")),
                dict(engineer=dict(self.public["engineer"], family="gpt"),
                     reviewer=dict(self.public["reviewer"], family="codex"))]
        for k, v in self.public["engineer"].items():
            bad.append(dict(reviewer=dict(self.public["reviewer"], **{k: v})))
        for change in bad:
            with self.subTest(change=list(change)), self.assertRaises(ValueError):
                s.preview(dict(self.form, **change))
        self.assertEqual(before, _snapshot(self.home))

    def test_no_writes_on_stale_expired_or_mismatched_confirmation(self):
        s = self.shelf
        token = s.preview(self.form)["preview"]
        before = _snapshot(self.home)
        for new in (dict(title="另一个"), dict(orders=2), dict(files=self.form["files"][::-1]),
                    dict(engineer=dict(self.public["engineer"], member="other"))):
            with self.assertRaises(ValueError):
                s.create(dict(self.form, **new), token, self.contents)
        with self.assertRaises(ValueError):
            Shelf(self.profile, "c" * 32, lambda: True).create(self.form, token, self.contents)
        for payload in ([], self.contents[::-1], ["", ""], ["????", ""], self.contents + [""]):
            with self.assertRaises(ValueError):
                s.create(self.form, token, payload)
        self.assertEqual(before, _snapshot(self.home))
        for raw in (b"\xff", b"\0", b"a\rb"):
            form = dict(self.form, files=[_row("a", raw)])
            with self.assertRaises(ValueError):
                s.create(form, s.preview(form)["preview"], [base64.b64encode(raw).decode()])
        self.assertFalse(s.root.exists())
        form = dict(self.form, files=[_row("a", b"a")])
        with self.assertRaises(ValueError):
            s.create(form, s.preview(form)["preview"], ["YR=="])

    def test_revocation_and_interruption_before_publication(self):
        s = self.shelf
        token = s.preview(self.form)["preview"]
        denied = Shelf(self.profile, s.session, lambda: False)
        for fn, args in ((denied.list, ()), (denied.preview, (self.form,)), (denied.inspect, ("0"*64,)),
                         (denied.location, ("0"*64,)), (denied.reopen, ("0"*64, token)),
                         (denied.create, (self.form, token, self.contents))):
            with self.assertRaises(Refusal):
                fn(*args)
        original = engineering.settings
        for revoke in (False, True):
            def interrupt(*args):
                result = original(*args)
                if args[1] is not None:
                    if not revoke:
                        raise OSError("PRIVATE")
                    s.authorize = lambda: False
                return result
            with mock.patch.object(engineering, "settings", interrupt):
                with self.assertRaises(Refusal if revoke else ValueError) as caught:
                    s.create(self.form, token, self.contents)
            self.assertNotIn("PRIVATE", str(caught.exception))
            self.assertFalse(s.root.exists())
            self.assertFalse(list(self.home.glob("zhan-stage-*")))

    def test_parallel_confirmation_has_one_durable_registration(self):
        view = self.shelf.preview(self.form)
        def confirm(_):
            try:
                return Shelf(self.profile, self.shelf.session, lambda: True).create(
                    self.form, view["preview"], self.contents)
            except ValueError:
                return None
        with ThreadPoolExecutor(max_workers=4) as pool:
            paths = list(pool.map(confirm, range(4)))
        self.assertEqual(paths.count(None), 3)
        self.assertIn(self.shelf.location(view["id"]), paths)
        self.assertEqual(self.shelf.list()["blocked"], 0)

    def test_foreign_marker_links_drift_and_incomplete_data(self):
        data, key = self.create()
        s = self.shelf
        original = s.inspect(key)
        other = self.start(self.home / "another")
        other.root.symlink_to(s.root)
        for probe, args in ((other.inspect, (key,)), (other.list, ()), (s.inspect, ("../personal",))):
            with self.assertRaises(ValueError):
                probe(*args)
        (s.root / ("0"*64)).symlink_to(data.parent)
        self.assertEqual(s.list()["blocked"], 1)
        source = data / "samples/a.txt"
        source.write_text("changed")
        with self.assertRaises(ValueError):
            s.reopen(key, original["preview"])
        source.write_bytes(self.raw[1])
        config = data / "project.json"
        old = config.read_bytes()
        config.write_text(json.dumps(dict(json.loads(old), orders=64)))
        with self.assertRaises(ValueError):
            s.inspect(key)
        config.write_bytes(old)
        (data / "work").mkdir(mode=0o700)
        self.assertEqual(s.list(), dict(items=[], blocked=2))
        with self.assertRaises(ValueError):
            s.preview(self.form)
        (s.root / "shelf.json").unlink()
        with self.assertRaises(ValueError):
            s.preview(dict(self.form, title="新项目"))

    def test_exact_limits_and_second_publication_leave_first_unchanged(self):
        data, key = self.create()
        first = _snapshot(data)
        s = self.shelf
        raw = b"a" * 2097152
        full = base64.b64encode(raw).decode()
        files = [_row(str(i), raw if i < 2 else b"") for i in range(99)]
        form = dict(self.form, title="另一项", orders=64, files=files)
        view = s.preview(form)
        other = s.create(form, view["preview"], [full, full] + [""] * 97)
        self.assertEqual(other, s.location(view["id"]))
        self.assertEqual(s.inspect(view["id"])["remaining"], 64)
        self.assertEqual(len(s.list()["items"]), 2)
        self.assertEqual(s.location(key), data)
        self.assertEqual(first, _snapshot(data))

    def test_real_ledger_survives_reopen_and_cannot_reset_on_partial_loss(self):
        s = self.shelf
        data, key = self.create()
        with self.assertRaises(ValueError):
            s.mark_started(key)
        fixture = test_work_order.Issued()
        fixture.data, fixture.work, fixture.public = data, data / "work", self.public
        self.addCleanup(fixture.close)
        fixture.open()
        _publish(fixture.work / ".owner", "test" * 10)
        s.mark_started(key)
        before = _snapshot(data.parent)
        s.mark_started(key)
        self.assertEqual(before, _snapshot(data.parent))
        first = s.inspect(key)
        self.assertEqual(first["remaining"], 1)
        fixture.body = dict(text="修改测试按钮的颜色。", requestId="qa-order-one")
        self.assertEqual(fixture.send()[0], 200)
        fixture.close()
        with self.assertRaises(ValueError):
            s.reopen(key, first["preview"])
        before = _snapshot(self.home)
        fresh = s.inspect(key)
        self.assertEqual(fresh["remaining"], 0)
        self.assertEqual(s.reopen(key, fresh["preview"]), data)
        self.assertEqual(before, _snapshot(self.home))
        for name in ("REVOKED", "GOVERNANCE_REVOKED", "DEVELOPMENT_REVOKED", "DELIBERATIONS_REVOKED"):
            p = fixture.work / name
            p.touch()
            with self.assertRaises(ValueError):
                s.reopen(key, fresh["preview"])
            p.unlink()
        for name in ("authority.json", ".owner", "order.json", "goals/.requests.sqlite3"):
            p = fixture.work / name
            hidden = p.rename(self.home / "missing")
            with self.assertRaises(ValueError):
                s.inspect(key)
            self.assertFalse(p.exists())
            hidden.rename(p)
        lost_work = fixture.work.rename(self.home / "lost-work")
        lost_office = (data / "organization").rename(self.home / "lost-office")
        with self.assertRaises(ValueError):
            s.inspect(key)
        lost_work.rename(fixture.work)
        lost_office.rename(data / "organization")
        self.assertEqual(s.reopen(key, fresh["preview"]), data)
        db = sqlite3.connect(fixture.work / "goals/.requests.sqlite3")
        with db:
            db.execute("DELETE FROM development_orders")
        db.close()
        self.assertEqual(s.list(), dict(items=[], blocked=1))
