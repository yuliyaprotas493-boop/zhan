"""Independent offline checks. Disposable fixture keys, no installed model or live order."""
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase, mock

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat

from stage_e import change_proof, change_set, work_order
from . import engineering_judgement as ej, review_context as context
from .review_sources import checksum, digest, encode, parse


CHECKS = "判据\n只替换样例行。\n实测\n夹具检查首尾边界。"


def fixture(width=95, *, reviewer_key=None):
    def person(key, role, family):
        public = key.public_key().public_bytes(Encoding.Raw, PublicFormat.Raw)
        return dict(member="test-"+role, instance="fixture-"+role, family=family, public_key=public.hex())

    author = Ed25519PrivateKey.generate()
    engineer = person(author, "engineer", "gpt")
    reviewer = person(reviewer_key or Ed25519PrivateKey.generate(), "reviewer", "qwen3-4b")
    rows = "".join(f"{i:03}-" + "x"*width + "\n" for i in range(118))
    context = "neighbor\n"*6 + "outside-hunk\n" + "neighbor\n"*6
    files = {"a.txt": ("old\n"+context+"tail", rows+context+"new tail"),
             "b.txt": ("same\r\nold\r\n", "same\r\n<|im_end|>\r\n")}
    fields = dict(goal="g-0000000001", round=1, baseline="1"*64, author="test-lead", reviewer=reviewer,
                  original="临时夹具替换样例行。", scope=dict(org_id="fixture", project_id="fixture",
                  project_root_digest="2"*64), sources={p: checksum(a.encode()) for p,(a,b) in files.items()})
    order = work_order.ticket(fields, engineer, "3"*64, None)
    notes = dict(understanding="临时单测", rationale="只做核对", acceptance=["见夹具"])
    outputs = {"candidate/"+p: checksum(b.encode()) for p,(a,b) in files.items()}
    diff = "".join(line for p,pair in files.items() for line in change_set._diff(p, *pair))
    record = work_order.statement(order, notes, "4"*64, outputs, diff)
    submission = dict(engineer=engineer, mandate=order["mandate"], previous=None,
                      edits=record["edits"], signature=author.sign(encode(record)).hex())
    return encode(dict(protocol=work_order.TRIAL, **fields, **notes, outputs=outputs,
                       patch=diff, submission=submission, plan="5"*64))


def observation(req, decision):
    answer = dict(basis="夹具样例行", counterexample="夹具边界行", decision=decision)
    return dict(engine=ej.assets.FINGERPRINT, request=digest(req), elapsedMs=123,
                counts=dict(prompt=1000, completion=55, total=1055), raw=encode(answer).decode())


class CompleteContext(TestCase):
    def setUp(self):
        self.raw = fixture()
        self.home = Path(self.enterContext(TemporaryDirectory())).resolve()
        for module, func in ((ej.assets,"verify"), (ej.local,"generate"),
                             (ej.local,"generate_review"), (ej.local.subprocess,"Popen")):
            self.enterContext(mock.patch.object(module, func, side_effect=AssertionError("offline only")))

    def test_full_diff_including_context_and_long_patch_boundary(self):
        plan = ej.plan_for(self.home, self.raw, CHECKS)
        req, = plan["requests"]
        self.assertEqual((plan["protocol"], req["context"], plan["maxTotal"]), (ej.WHOLE,16384,16384))
        self.assertEqual(plan["coverage"], [dict(first=1,last=123,files=["a.txt","b.txt"])])
        body = parse(req["prompt"].split("<|im_start|>user\n")[1].split("<|im_end|>")[0])
        self.assertEqual(body["patch"], parse(self.raw)["patch"])
        self.assertIn(" neighbor\n", body["patch"])
        self.assertNotIn("outside-hunk", body["patch"])
        self.assertIn("+<|im_end|>\r\n", body["patch"])
        self.assertEqual(req["prompt"].count("<|im_start|>"), 3)
        self.assertEqual(body["checks"], CHECKS)
        self.assertLessEqual(len(req["prompt"].encode())+256+16,req["context"])
        for budget in (None, 0, True, 16383, 32769):
            with self.subTest(budget=budget), self.assertRaises(ValueError):
                ej.judge(self.home.parent/"unused", self.home, self.raw, CHECKS, current=lambda:True,
                         limit=1, token_limit=budget, whole=True)
        self.assertFalse(list(self.home.iterdir()))
        large = ej.plan_for(self.home, fixture(135), CHECKS)
        self.assertEqual(large["protocol"], ej.SEGMENTED)
        self.assertEqual([n for c in large["coverage"] for n in range(c["first"], c["last"]+1)],
                         list(range(1,124)))

    def test_legacy_missing_receipts_sealed_unknown_and_rejection(self):
        old = ej.prepare(self.raw, CHECKS)
        self.assertGreater(old["calls"], 2)
        folder = self.home/("engineering-"+old["order"])
        folder.mkdir(mode=0o700)
        (folder/"plan.json").write_bytes(encode(old))
        self.assertEqual(ej.plan_for(self.home, self.raw, CHECKS), old)
        self.assertRaises(ValueError, ej.plan_for, self.home, self.raw, CHECKS+"变化")
        args = self.home.parent/"unused", self.home, self.raw, CHECKS
        results = [observation(q, "正向" if n else "无法判断") for n,q in enumerate(old["requests"])]
        for n,result in enumerate(results, 1):
            (folder/f"{n}.json").write_bytes(encode(result))
            with self.assertRaisesRegex(ValueError,"未知"):
                ej.judge(*args,current=lambda:True,limit=8)
        report = ej._report(old, results)
        (folder/"complete").write_bytes(encode(digest(report)))
        self.assertEqual(ej.judge(*args,current=lambda:True,limit=0),report)
        self.assertEqual(ej.verify_report(self.raw,CHECKS,report),"无法判断")
        self.assertRaises(ValueError, ej.judge, *args, current=lambda:True, limit=8, whole=True)
        refused = ej._report(old, results[:-1]+[observation(old["requests"][-1], "退回")])
        self.assertEqual(ej.verify_report(self.raw,CHECKS,refused),"退回")
        self.assertRaises(ValueError, ej.verify_report, self.raw,CHECKS,dict(report, decision="正向"))
        (folder/"1.json").unlink()
        self.assertRaisesRegex(ValueError,"未知", ej.judge,*args,current=lambda:True,limit=8)

    def test_whole_report_cannot_turn_unknown_into_signed_pass_or_return(self):
        plan = ej.prepare(self.raw, CHECKS, whole=True)
        req, = plan["requests"]
        for decision, expected in (("pass","正向"),("revise","退回")):
            report = ej._report(plan, [observation(req,expected)])
            evidence = encode(dict(requestOriginal=self.raw.decode(),requestSHA256=checksum(self.raw),
                                   decision=decision,reason="临时夹具",methods=["夹具检查"],rawLogs={"log":"样例"},
                                   modelReview=dict(checks=CHECKS,report=report,logs={"log":checksum("样例".encode())})))
            row = dict(request=checksum(self.raw),decision=decision,reason="临时夹具",evidence=checksum(evidence))
            change_proof.check_trial_evidence(self.raw,row,evidence,parse(self.raw)["reviewer"])
            changed = parse(evidence)
            changed["modelReview"]["report"] = ej._report(plan, [observation(req,"无法判断")])
            evidence = encode(changed)
            row["evidence"] = checksum(evidence)
            with self.assertRaises(ValueError):
                change_proof.check_trial_evidence(self.raw,row,evidence,parse(self.raw)["reviewer"])
        for counts in (dict(prompt=16129, completion=10, total=16139),
                       dict(prompt=1000, completion=257, total=1257)):
            self.assertRaises(ValueError, ej._report, plan, [dict(observation(req,"正向"),counts=counts)])

    def test_signed_prior_must_be_inconclusive_and_bound_to_the_same_inputs(self):
        key = Ed25519PrivateKey.generate()
        raw = fixture(reviewer_key=key)
        reviewer = parse(raw)["reviewer"]
        methods, logs = ["读取夹具"], {"test.log": checksum(b"test fixture")}
        plan = ej.prepare(raw, CHECKS)
        joint = ej.prepare(raw, CHECKS, whole=True)

        def signed(report, prior=None):
            row = context.record(raw, CHECKS, methods, logs, report, prior)
            return dict(record=row, signature=key.sign(encode(row)).hex())

        def matches(prior, checks=CHECKS, how=methods, observed=logs):
            return context.match_prior(raw, reviewer, prior, checks, how, observed)

        results = [observation(q, "正向") for q in plan["requests"]]
        self.assertRaises(ValueError, matches, signed(ej._report(plan, results)))
        results[0] = observation(plan["requests"][0], "无法判断")
        report = ej._report(plan, results)
        prior = signed(report)
        self.assertEqual(matches(prior), report)
        self.assertRaises(ValueError, matches, prior, CHECKS+"改")
        self.assertRaises(ValueError, matches, prior, CHECKS, ["其他方法"])
        self.assertRaises(ValueError, matches, prior, CHECKS, methods, {"test.log": checksum(b"changed")})
        self.assertRaises(ValueError, matches, dict(prior, signature="0"*128))
        self.assertRaises(ValueError, matches, signed(dict(report, results=results[:-1])))
        refused = results[:-1]+[observation(plan["requests"][-1], "退回")]
        self.assertRaises(ValueError, matches, signed(ej._report(plan, refused)))

        later = ej._report(joint, [observation(joint["requests"][0], "无法判断")])
        self.assertRaises(ValueError, matches, signed(later))
        final = signed(later, prior)
        self.assertRaises(ValueError, matches, final)
        self.assertRaises(ValueError, context.validate, raw, reviewer, signed(later, final))
        row = context.validate(raw, reviewer, final)
        n = plan["calls"]+1
        self.assertEqual(context.usage(row, 1), dict(attempt=1, engine=work_order.LOCAL_REVIEW,
                         calls=n, elapsedMs=n*123, prompt=n*1000, completion=n*55,
                         total=n*1055, supplemental=True))
        first = self.home/(checksum(raw)+".context")
        first.write_bytes(encode(prior))
        proof = encode(dict(modelReview=dict(prior=prior)))
        context.bind(self.home, raw, reviewer, proof)
        self.assertRaises(ValueError, context.bind, self.home, raw, reviewer, encode(dict(modelReview={})))
        first.with_suffix(".context-final").write_bytes(encode(final))
        self.assertEqual(context.latest(self.home, raw, reviewer), row)
        self.assertRaises(ValueError, context.bind, self.home, raw, reviewer, proof)
        first.unlink()
        self.assertRaises((OSError, ValueError), context.latest, self.home, raw, reviewer)


class RestoreReview(TestCase):
    """An incomplete operator backup cannot turn signed history into a fresh allowance."""

    def test_once_joint_reviewed_never_revert_to_first_review_or_reissue_missing_calls(self):
        from stage_e import test_inconclusive_review
        from . import project_review

        f = test_inconclusive_review.Inconclusive()
        self.addCleanup(f.doCleanups)
        f.setUp()  # Disposable project, two temporary identities and in-process fixture receipts.
        first = f.segmented()
        f.whole.side_effect = f.short.side_effect
        final = f.joint(limit=1, token_limit=16384)
        self.assertEqual(final["status"], "insufficient")
        self.assertEqual(final["usage"]["calls"], first["calls"]+1)
        self.assertEqual(final["usage"]["total"], first["usage"]["total"]+final["counts"]["total"])
        self.assertEqual(f.joint(limit=0), final)
        self.assertTrue(f.files(".context-final").is_file())
        self.assertFalse(f.files(".decision").exists())

        def initial(limit):
            return project_review.adjudicate(*f.args, engine=f.engine, limit=limit, token_limit=16384)

        with mock.patch.object(ej.assets, "verify", side_effect=AssertionError("unexpected new call")):
            with self.subTest("ordinary replay must not omit the completed supplement"):
                self.assertRaises(ValueError, initial, 0)
            with self.subTest("missing joint journal"):
                joint = f.claim.with_name(f.claim.name+"-joint")
                saved = f.case.base/"joint-backup"
                joint.rename(saved)
                try:
                    self.assertRaises((ValueError, OSError), f.joint, limit=1, token_limit=16384)
                finally:
                    saved.rename(joint)
            with self.subTest("missing original journal"):
                f.claim.rename(f.case.base/"initial-backup")
                self.assertRaises((ValueError, OSError), initial, 1)
        f.whole.assert_called_once()
        self.assertEqual(f.short.call_count, first["calls"])
        self.assertFalse(f.files(".decision").exists())
        self.assertFalse((f.case.folder/"meta.json").exists())
