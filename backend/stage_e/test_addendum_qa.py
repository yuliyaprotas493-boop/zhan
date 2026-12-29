"""Frozen second-reading contract. Only disposable engineering orders and inference stubs."""
from unittest import TestCase, mock

from verification import engineering_judgement as audit, project_review as reviews
from verification.test_engineering_judgement import receipt
from . import test_review_meter_qa as meter


class AddendumQA(TestCase):
    def setUp(self):
        m = self.m = meter.ReviewMeterQA()
        self.addCleanup(m.doCleanups)
        m.setUp()
        m.interrupt()
        self.f = m.case
        self.observation = self.f.base / "additional.txt"
        self.observation.write_text("另行读取独立试用副本的样式文件。首行按钮使用块级显示，文件仅一行。\n")
        self.inputs = dict(citations=["view.css:1-1"], observation=self.observation)
        self.generate = mock.Mock(side_effect=receipt)
        for name in ("generate", "generate_review"):
            self.enterContext(mock.patch.object(audit.local, name, self.generate))

    def read(self, **options):
        return reviews.addendum(*self.m.args, **(self.inputs | options))

    def prepare(self):
        prior = self.m.account()
        with mock.patch.object(self.f.reviewer, "authorize", side_effect=AssertionError("preview signed")):
            plan = self.read()
            self.assertEqual(plan, self.read())
        self.generate.assert_not_called()
        self.assertRegex(plan["grant"], r"^[0-9a-f]{64}$")
        self.assertEqual((plan["calls"], plan["paidLimit"], plan["priorUsage"]), (1, 0, prior["usage"]))
        self.assertIn(plan["maxTotal"], (4096, 8192, 12288, 16384))
        self.auth = dict(engine=self.m.engine, grant=plan["grant"], limit=1, token_limit=plan["maxTotal"])
        self.replay = dict(engine=self.m.engine, grant=plan["grant"], limit=0)
        self.originals = {p: p.read_bytes() for p in (self.m.result, self.m.claim / "plan.json",
                          *self.m.paths(".assigned"), *self.m.copies, self.m.local / "review-input.json")}

    def blocked(self, **options):
        with self.assertRaises(meter.REFUSED):
            self.read(**(self.auth | options))

    def once(self):
        self.generate.assert_called_once()
        self.assertFalse((self.m.claim / "complete").exists())
        for p, original in self.originals.items():
            self.assertEqual(p.read_bytes(), original)
        for joint in (False, True):
            with self.assertRaises(meter.REFUSED):
                reviews.adjudicate(*self.m.args, engine=self.m.engine, joint=joint, limit=1, token_limit=4096)
        self.generate.assert_called_once()

    def test_new_evidence_exact_grant_and_unbiased_one_call(self):
        m = self.m
        with self.assertRaises(meter.REFUSED):
            self.read()
        self.prepare()
        for citations in ([], ["list.tsx:1-1"], ["view.css:1-2"], ["../view.css:1-1"]):
            with self.subTest(citations=citations), self.assertRaises(meter.REFUSED):
                self.read(citations=citations)
        for copied in (b" \n", self.f.log.read_bytes(), m.args[-1].read_bytes(), b"binary\x00log"):
            with meter.altered(self.observation, copied), self.assertRaises(meter.REFUSED):
                self.read()
        bound = self.auth["token_limit"]
        for option in (dict(limit=0), dict(limit=2), dict(grant="0"*64), dict(grant=None),
                       dict(token_limit=None), dict(token_limit=bound-1), dict(token_limit=bound+1)):
            with self.subTest(option=option):
                self.blocked(**option)
        self.generate.assert_not_called()
        row = self.read(**self.auth)
        self.assertEqual(row["decision"], "pass")
        request = self.generate.call_args.args[1]
        self.assertEqual((request["context"], request["tokens"]), (bound, 256))
        prompt = request["prompt"]
        for required in ("button {display:block}", self.observation.read_text().strip(),
                         "对照旧版与本版返回值", "return 'all'", "return 'filter'"):
            self.assertIn(required, prompt)
        for excluded in ("据"*20, "例"*20):
            self.assertNotIn(excluded, prompt)
        self.assertEqual((row["usage"]["calls"], row["usage"]["total"], row["usage"]["elapsedMs"]),
                         (2, 1000, 180))
        self.blocked()
        self.blocked(limit=0, grant="f"*64)
        replay = self.read(**self.replay)
        self.assertEqual((replay["decision"], replay["usage"]), ("pass", row["usage"]))
        self.once()

    def test_missing_record_and_material_drift_before_dispatch(self):
        self.prepare()
        for path in self.originals:
            with self.subTest(record=path.name), meter.altered(path, None):
                self.blocked()
        f = self.f
        for path in (self.observation, f.log, self.m.args[-1], f.tested / "view.css"):
            with self.subTest(file=path.name), meter.altered(path, path.read_bytes()+"另一次观察。".encode()):
                self.blocked()
        with meter.altered(f.reviewer.home / "STOP", b""):
            self.blocked()
        for path in self.m.paths(".decision"):
            with meter.altered(path, b"{}"):
                self.blocked()
        self.generate.assert_not_called()
        self.m.no_release()

    def test_new_rejection_is_not_overruled_by_the_operator(self):
        self.prepare()
        def reject(*args, **kwargs):
            return dict(receipt(*args, **kwargs), raw=meter.answer(decision="退回", basis="仍有一项缺陷需要修改"))
        self.generate.side_effect = reject
        row = self.read(**self.auth)
        self.assertEqual((row["decision"], row["usage"]["total"]), ("revise", 1000))
        self.f.queue._step(self.f.goal)
        view = self.f.host.view(self.f.goal)["development"]
        self.assertEqual(view["roundReviews"][0]["decision"], "revise")
        self.assertEqual(view["reviewUsage"], [row["usage"]])
        self.assertFalse((self.f.folder / "approved-plan.json").exists())
        self.once()

    def test_valid_unknown_sealed_once_never_creates_a_decision(self):
        from .work_site import Site
        self.prepare()
        def unsure(*args, **kwargs):
            return dict(receipt(*args, **kwargs), raw=meter.answer(basis="待排除的风险"*16))
        self.generate.side_effect = unsure
        row = self.read(**self.auth)
        self.assertEqual((row["decision"], row["usage"]["calls"]), ("unknown", 2))
        self.assertEqual(self.read(**self.replay)["usage"], row["usage"])
        self.blocked()
        self.f.queue._step(self.f.goal)
        view = self.f.host.view(self.f.goal)["development"]
        self.assertNotIn("roundReviews", view)
        self.assertEqual(view["reviewUsage"], [row["usage"]])
        self.assertEqual(Site(self.f.data,self.f.goal).pending_progress(),
                         dict(round=1,step="reviewHeld"))
        self.assertFalse(self.m.remote.with_suffix(".decision").exists())
        self.assertFalse((self.f.folder / "meta.json").exists())
        self.once()

    def test_overlong_positive_never_seals_or_retries(self):
        self.prepare()
        def malformed(*args, **kwargs):
            return dict(receipt(*args, **kwargs), raw=meter.answer(decision="正向", basis="据"*101))
        self.generate.side_effect = malformed
        self.blocked()
        self.blocked(limit=0)
        self.blocked()
        self.assertFalse(self.m.remote.with_suffix(".decision").exists())
        self.once()

    def test_interruption_survives_restart_and_changed_observation(self):
        self.prepare()
        self.generate.side_effect = TimeoutError("fixture interrupted")
        with self.assertRaises((*meter.REFUSED, RuntimeError)):
            self.read(**self.auth)
        self.f.close()
        self.f.open()
        self.blocked()
        self.blocked(limit=0)
        self.observation.write_text("再次读取样式文件，记录新的观察，不能借此绕过前一次中断。")
        self.blocked()
        self.f.queue._step(self.f.goal)
        view = self.f.host.view(self.f.goal)["development"]
        self.assertNotIn("roundReviews", view)
        self.assertFalse((self.f.folder / "meta.json").exists())
        self.once()
