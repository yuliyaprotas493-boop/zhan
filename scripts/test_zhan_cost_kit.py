"""Exercise quote preflight, sealed scope and cold restart from the extracted private ZIP."""
import argparse
from hashlib import sha256
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from zipfile import ZipFile

import test_zhan_trial_inputs as trial
from zhan_local_kit import build


COSTS = "--compare-costs"
BUDGET = {"最短月数": 1, "最长月数": 120, "总预算元": "999999999.99"}
OFFER = {"方案": "标准", "一次性元": "1.20", "每月元": "0.01", "退出元": "0", "依据": "练习单"}


def encode(value):
    return json.dumps(value, ensure_ascii=False).encode()


class CostKit(unittest.TestCase):
    # Reuse the existing temporary HOME and isolated no-site-packages loopback harness.
    setUp = trial.TrialInputs.setUp
    start = trial.TrialInputs.start
    reject = trial.TrialInputs.reject
    flags = trial.TrialInputs.flags

    def write_quotes(self, n=2):
        (self.source / "预算.json").write_bytes(b"\xef\xbb\xbf" + encode(BUDGET))
        for i in range(n):
            (self.source / f"报价{i}.json").write_bytes(encode(dict(OFFER, 方案=f"样本{i}")))

    def plan(self):
        root = self.data / "work"
        ref = json.loads((root / "order.json").read_bytes())
        raw = (root / "records" / ref).read_bytes()
        self.assertEqual(sha256(raw).hexdigest(), ref)
        kind, plan = json.loads(raw)
        self.assertEqual(kind, "plan")
        self.assertEqual(plan["objective"], "按预算比较方案总成本")
        self.assertEqual(plan["report"], "costs")
        self.assertTrue({"duplicates_ref", "handover_ref"}.isdisjoint(plan))
        self.assertEqual(sorted(p["path"] for p in plan["inventory"]),
                         sorted(p.name for p in (self.data / "samples").iterdir()))
        return plan

    def sealed(self):
        return [(self.data / p).read_bytes() for p in (
            "work/authority.json", "work/order.json", "trial-samples.sha256", "trial-reviewer.json")]

    def test_default_quotes_and_restart(self):
        log = self.start(COSTS, "--data", self.data)
        self.assertIn("不购买、不外联", log)
        self.assertIn("没有可用签署人", log)
        copies = self.data / "samples"
        self.assertEqual(json.loads((copies / "预算.json").read_bytes()),
                         {"最短月数": 3, "最长月数": 12, "总预算元": "5000.00"})
        for name, once, month, fee, ref in (("租用", "0", "500", "100", "演练报价甲"),
                                            ("购入", "2400", "100", "100", "演练报价乙"),
                                            ("定制", "5300", "60", "0", "演练报价丙")):
            self.assertEqual(json.loads((copies / (name + ".json")).read_bytes()),
                             {"方案": name, "一次性元": once, "每月元": month, "退出元": fee, "依据": ref})
        self.assertEqual(len(list(copies.iterdir())), 4)
        params = self.flags(self.data)
        self.assertTrue({COSTS, "--trial-no-signer", "--deliberations"} <= params)
        self.assertTrue({"--duplicates", "--handover-check"}.isdisjoint(params))
        sealed = self.sealed()
        plan = self.plan()
        self.assertEqual(plan["costBasis"]["budgetFen"], 500000)
        self.assertEqual(len(plan["costBasis"]["options"]), 3)
        for extra in ((), (COSTS,)):
            self.start("--data", self.data, *extra)
            self.assertEqual(sealed, self.sealed())
            self.assertEqual(plan, self.plan())
        (self.data / "trial-samples.sha256").unlink()
        self.reject("--data", self.data, reason="封存")

    def test_custom_bom_and_disconnected_originals(self):
        self.write_quotes()
        before = {path.name: path.read_bytes() for path in self.source.iterdir()}
        self.start(COSTS, "--data", self.data, "--sample-dir", self.source)
        basis = self.plan()["costBasis"]
        self.assertEqual(basis["budgetFen"], 99999999999)
        self.assertEqual([o["monthlyFen"] for o in basis["options"]], [1, 1])
        sealed = self.sealed()
        for path in self.source.iterdir():
            self.assertEqual(path.read_bytes(), before[path.name])
            copy = self.data / "samples" / path.name
            self.assertEqual(copy.read_bytes(), before[path.name])
            self.assertFalse(copy.samefile(path))
            self.assertFalse(copy.stat().st_mode & 0o077)
        self.source.rename(self.home / "moved")
        self.start("--data", self.data)
        self.assertEqual(self.sealed(), sealed)
        self.reject("--data", self.data, "--sample-dir", self.source, reason="首次")
        (self.data / "samples/报价0.json").write_bytes(encode(OFFER))
        self.reject(COSTS, "--data", self.data, reason="变化")

    def test_maximum_ordinary_quotes(self):
        self.write_quotes(32)
        last = self.source / "报价31.json"
        last.write_bytes(last.read_bytes().ljust(8192))
        self.start(COSTS, "--data", self.data, "--sample-dir", self.source)
        self.assertEqual(len(self.plan()["costBasis"]["options"]), 32)
        self.start("--data", self.data)

    def test_file_mode_never_gains_cost_authority(self):
        self.reject(COSTS, reason="显式")
        for extra in (["--compare"], [COSTS, "--duplicates"], [COSTS, "--handover-check"]):
            self.reject("--data", self.data, *extra)
        self.assertFalse(self.data.exists())
        self.write_quotes()
        self.start("--data", self.data, "--sample-dir", self.source)
        before = self.sealed()
        self.reject("--data", self.data, COSTS, reason="不能增加")
        self.start("--data", self.data)
        self.assertEqual(before, self.sealed())
        self.assertTrue({"--duplicates", "--handover-check"} <= self.flags(self.data))
        self.assertNotIn(COSTS, self.flags(self.data))

    def test_invalid_inputs_stop_before_writes(self):
        binaries = [self.kit / p for p in json.loads((self.kit / "manifest.json").read_bytes())["binaries"]]
        for binary in binaries:
            binary.chmod(0o600)

        def invalid(reason):
            self.reject(COSTS, "--data", self.data, "--sample-dir", self.source, reason=reason)
            self.assertFalse(self.data.exists())
            self.assertFalse((self.home / ".local/share/zhan-trial").exists())
            self.assertTrue(all(path.stat().st_mode & 0o777 == 0o600 for path in binaries))

        self.write_quotes(1)
        invalid("成本材料")
        path = self.source / "报价1.json"
        bad_inputs = [encode(dict(OFFER, 方案="样本0")), encode(dict(OFFER, 每月元=3)),
                      encode(dict(OFFER, 退出元="0.001")), encode(dict(OFFER, extra="never-show-name")),
                      b'{"x": 1,' + encode(OFFER)[1:], b'\xff',
                      encode(OFFER)[:-1] + ',"方案":"副本"}'.encode()]
        for raw in bad_inputs:
            path.write_bytes(raw)
            invalid("成本材料")
        path.write_bytes(encode(OFFER).ljust(8193))
        invalid("8192")
        path.write_bytes(encode(OFFER))
        for field, value in (("最短月数", True), ("最长月数", 121), ("总预算元", "-12")):
            (self.source / "预算.json").write_bytes(encode(dict(BUDGET, **{field: value})))
            invalid("成本材料")
        child = self.source / "nested"
        child.mkdir()
        invalid("子目录")
        child.rmdir()
        self.write_quotes(33)
        invalid("33")

    def test_changed_plan_not_accepted_on_reopen(self):
        self.start("--data", self.data, COSTS)
        root = self.data / "work"
        plan = self.plan()
        for changed in (dict(plan, handover_ref="0" * 64), dict(plan, duplicates_ref="0" * 64),
                        dict(plan, costBasis={}), dict(plan, objective="其他")):
            raw = json.dumps(["plan", changed], sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()
            ref = sha256(raw).hexdigest()
            (root / "records" / ref).write_bytes(raw)
            (root / "order.json").write_bytes(encode(ref))
            self.reject("--data", self.data, reason="封存")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--python", default="/usr/bin/python3")
    args = parser.parse_args()
    with TemporaryDirectory() as directory:
        root = Path(directory)
        archive = root / "trial.zip"
        print("ZIP SHA-256", build(args.root, archive), flush=True)
        with ZipFile(archive) as z:
            z.extractall(root)
        CostKit.kit = root / "zhan-local"
        CostKit.python = args.python
        unittest.main(argv=["test_zhan_cost_kit"], verbosity=2)
