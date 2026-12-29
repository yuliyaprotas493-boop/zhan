"""Offline contract tests. All provider responses and the connector are simulated."""
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
import json
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from unittest import TestCase, main
from unittest.mock import Mock, patch

if __package__:
    from . import zhan_quota_snapshot as export
else:
    import zhan_quota_snapshot as export


class OfflineQuota(TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.file = self.root/"fresh"/"quota-live.json"
        self.proxy = self.root/"simulated-connector"
        self.enterContext(patch.object(export,"_PROXY",str(self.proxy)))
        self.enterContext(patch.dict(os.environ,CONNECTOR_PROXY_BIN=str(self.proxy)))
        self.enterContext(patch.dict(sys.modules))
        sys.modules.pop("dynamic_credentials",None)
        for target in ("urllib.request.build_opener","subprocess.run"):
            forbidden = self.enterContext(patch(target,side_effect=AssertionError("offline only")))
            self.addCleanup(forbidden.assert_not_called)

    def simulated(self, responses):
        # Load the shipped reader with a temporary empty connector. Intercept
        # before it can construct a request. No system connector is imported.
        self.proxy.mkdir()
        (self.proxy/"dynamic_credentials.py").write_text(
            "class DynamicCredentialError(Exception): pass\n"
            "add_surrogate_to_request = dynamic_credential_entry = read_json_response = None\n")
        module = export._reader()
        module.get_via_connector = Mock(side_effect=responses)
        module._qoder_exchange_and_read = Mock(side_effect=AssertionError("no token exchange"))
        self.addCleanup(module._qoder_exchange_and_read.assert_not_called)
        self.enterContext(patch.object(export,"_reader",return_value=module))
        return module

    def run_cli(self, args, code):
        out = StringIO()
        with redirect_stdout(out),redirect_stderr(out):
            self.assertEqual(export.main(args),code)
        self.assertNotIn("PRIVATE",out.getvalue())
        self.assertNotIn(str(self.root),out.getvalue())
        return out.getvalue()

    def snapshot(self, providers, code):
        args = ["--read-once","--output",str(self.file)]
        for name in providers:
            args.extend(["--provider",name])
        output = self.run_cli(args,code)
        self.assertEqual(self.file.parent.stat().st_mode & 0o077,0)
        self.assertEqual(self.file.stat().st_mode & 0o077,0)
        raw = self.file.read_text()
        for word in ("PRIVATE","http","endpoint","detail","Bearer","raw_keys"):
            self.assertNotIn(word,raw)
        doc = json.loads(raw)
        self.assertEqual([p["provider"] for p in doc["providers"]],list(providers))
        return doc,output

    def test_default_offline_and_rejected_arguments_never_load_reader(self):
        with patch.object(export,"_reader") as reader:
            self.assertIn("默认离线",self.run_cli([],0))
            args = ["--read-once","--provider","glm","--output",str(self.file)]
            for invalid in (args[1:],args[:-2],args+["--provider","glm"],args+["PRIVATE"],
                            args[:-1]+[str(self.root/"other.json")],["--read","--provider","glm"]):
                self.run_cli(invalid,2)
            self.assertFalse(self.file.parent.exists())
            self.file.parent.mkdir()
            self.file.write_text("original")
            self.run_cli(args,2)
            self.assertEqual(self.file.read_text(),"original")
            reader.assert_not_called()

    def test_missing_connector_and_external_program_are_explicit(self):
        doc,out = self.snapshot(["glm","antigravity"],1)
        self.assertEqual([p["status"] for p in doc["providers"]],["unavailable","skipped"])
        self.assertIn("已跳过",out)
        self.assertIn("连接器",out)
        self.assertTrue(all(not p["ok"] and p["lanes"]==[] for p in doc["providers"]))

    def test_import_failure_is_not_a_registration_verdict(self):
        with patch.object(export,"_reader",side_effect=ImportError("PRIVATE")):
            doc,_ = self.snapshot(["minimax","glm"],1)
        self.assertEqual([p["status"] for p in doc["providers"]],["unavailable"]*2)

    def test_simulated_direct_get_and_repository_shape(self):
        example = json.loads((Path(__file__).resolve().parents[1]/"backend/examples/quota-live.example.json").read_text())
        week = example["providers"][0]["lanes"][0]
        bodies = [
            {"model_remains":[dict(model_name="MiniMax-M2.5",current_interval_remaining_percent=0,
                                   current_weekly_remaining_percent=42),dict(model_name="PRIVATE",current_weekly_remaining_percent=7)]},
            {"data":{"limits":[dict(unit=6,percentage=75,type="PRIVATE",nextResetTime="PRIVATE")]}},
            {"usage":{"weekly":dict(percent=week["used_pct"],resetsAt=week["resets_at"])}},
            {"userQuota":dict(total=10,remaining=0,used=10)},
            {"userQuota":dict(total=12,remaining=2,used=10)},
            {"usages":{"limit_7d":{"used_ratio":.4}}},
            {"balances":[dict(name="PRIVATE",total=9,used=3,remaining_units=6)]}]
        module = self.simulated([(200,dict(b,extra="PRIVATE")) for b in bodies])
        doc,_ = self.snapshot(export._READERS,0)
        self.assertEqual(set(doc),{"fetched_at","providers","pending"})
        self.assertEqual(doc["pending"],{})
        self.assertEqual([c.args[1] for c in module.get_via_connector.call_args_list],
                         ["custom.minimax","custom.zai-glm","custom.opencode-go","custom.qoder","custom.qoder-cn","custom.kimi","custom.zcode"])
        lanes = [p["lanes"][0] for p in doc["providers"]]
        self.assertEqual(lanes[0]["remain_5h_pct"],0)
        self.assertEqual(lanes[1],dict(unit=6,percentage=75,next_reset_time="unknown"))
        self.assertEqual(lanes[2]["used_pct"],week["used_pct"])
        self.assertEqual([x["remaining"] for x in (lanes[3],lanes[4],lanes[6])],[0,2,6])
        self.assertEqual(lanes[5]["used_ratio"],.4)

    def test_simulated_partial_failure_stops_before_second_endpoint_or_exchange(self):
        module = self.simulated([(302,"PRIVATE"),(403,"PRIVATE"),(401,{}),(200,"PRIVATE"),
                                 (200,{"limits":[{"unit":6,"percentage":40}]}),RuntimeError("PRIVATE")])
        doc,_ = self.snapshot(["minimax","opencode-go","qoder","qoder-cn","glm","kimi"],1)
        self.assertEqual(module.get_via_connector.call_count,6)
        self.assertEqual([p["provider"] for p in doc["providers"] if p["ok"]],["glm"])
        self.assertEqual(len(doc["pending"]),5)

    def test_simulated_invalid_units_and_explicit_missing_registration(self):
        module = self.simulated([])
        module.get_via_connector.side_effect = [
            (200,{"model_remains":[{"current_weekly_remaining_percent":True}]}),
            (200,{"limits":[{"percentage":101}]}),
            (200,{"usage":{"weekly":{"percent":float("nan")}}}),
            (200,{"userQuota":dict(total=10,remaining=4,used=9)}),
            (200,{"usages":{"limit_7d":{"used_ratio":2}}}),
            module.DynamicCredentialError("PRIVATE")]
        doc,_ = self.snapshot(["minimax","glm","opencode-go","qoder","kimi","zcode"],1)
        self.assertEqual([p["status"] for p in doc["providers"]],["read_failed"]*5+["pending_registration"])
        self.assertTrue(all(not p["lanes"] for p in doc["providers"]))

    def test_simulated_http_success_with_provider_error_has_no_numbers(self):
        self.simulated([
            (200,{"base_resp":{"status_code":401},"model_remains":[{"current_weekly_remaining_percent":7}]}),
            (200,{"success":False,"limits":[{"percentage":8}]}),
            (200,{"error":"PRIVATE","userQuota":{"total":10}})])
        doc,_ = self.snapshot(["minimax","glm","qoder"],1)
        self.assertTrue(all(p["status"]=="read_failed" and not p["lanes"] for p in doc["providers"]))

    def test_simulated_provider_or_payload_failure_hides_even_plausible_values(self):
        cases = [
            ("glm",{"code":401,"data":{"limits":[{"percentage":15}]}}),
            ("glm",{"errorCode":200,"data":{"limits":[{"percentage":15}]}}),
            ("glm",{"data":{"status":"error","limits":[{"percentage":15}]}}),
            ("glm",{"data":{"limits":[{"ok":False,"percentage":15}]}}),
            ("qoder",{"result":{"success":False,"userQuota":{"remaining":8}}}),
            ("qoder-cn",{"data":{"user_quota":{"remaining":8,"code":"PRIVATE"}}}),
            ("minimax",{"data":{"base_resp":{"status_code":401},
                                 "model_remains":[{"current_weekly_remaining_percent":20}]}}),
            ("minimax",{"base_resp":{"status_code":False},"model_remains":[{"current_weekly_remaining_percent":20}]}),
            ("opencode-go",{"usage":{"ok":0,"weekly":{"percent":2}}}),
            ("kimi",{"usages":{"code":"UNKNOWN","limit_5h":{"used_ratio":.1}}}),
            ("kimi",{"usages":{"limit_5h":{"success":"false","used_ratio":.1}}}),
            ("zcode",{"data":{"code":500,"balances":[{"remaining_units":2}]}})]
        module = self.simulated([(200,body) for _,body in cases])
        for provider,body in cases:
            with self.subTest(provider=provider):
                self.assertEqual(export._one(module,provider),("read_failed",[]))

    def test_simulated_success_codes_and_zero_values(self):
        self.simulated([
            (200,{"data":{"base_resp":{"status_code":0},"model_remains":[{"current_weekly_remaining_percent":0}]}}),
            (200,{"code":200,"success":True,"data":{"limits":[{"percentage":0}]}}),
            (200,{"result":{"success":True,"userQuota":{"remaining":0}}}),
            (200,{"data":{"balances":[{"remaining_units":0},
                          {"total_units":0,"used_balance":0,"remaining_units":None,"available_units":0}]}})])
        doc,_ = self.snapshot(["minimax","glm","qoder","zcode"],0)
        self.assertEqual(doc["providers"][-1]["lanes"],[{"remaining":0},{"total":0,"used":0,"remaining":0}])

    def test_simulated_conflicting_aliases_are_not_silently_chosen(self):
        cases = [
            ("zcode",{"balances":[{"remaining_units":0,"available_units":3}]}),
            ("zcode",{"balances":[{"total_units":0,"total_balance":2}]}),
            ("zcode",{"balances":[{"used_units":0,"used":False}]}),
            ("qoder",{"userQuota":{"remaining":0},"user_quota":{"remaining":3}}),
            ("qoder-cn",{"userQuota":{"remaining":0},"user_quota":{"remaining":False}})]
        module = self.simulated([(200,body) for _,body in cases])
        for provider,body in cases:
            with self.subTest(provider=provider):
                self.assertEqual(export._one(module,provider),("read_failed",[]))


if __name__ == "__main__":
    main()
