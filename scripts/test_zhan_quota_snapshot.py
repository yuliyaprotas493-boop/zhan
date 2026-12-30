"""Offline contract tests. All provider responses and the connector are simulated."""
from contextlib import chdir, redirect_stderr, redirect_stdout
from io import BytesIO, StringIO
import urllib.request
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

    def run_cli(self, args, code, tty=False):
        out = StringIO()
        out.isatty = lambda: tty
        with redirect_stdout(out),redirect_stderr(out),patch.object(sys,"stdin",out):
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

    def manual_args(self,source="glm"):
        return ["--read-once","--prompt-key","--provider",source,"--output",str(self.file)]

    def team_args(self):
        # Every team import is file-only, including errors and mixed-mode attempts.
        for name in ("_reader","_adapter","_prompted_request","_snapshot"):
            blocked = self.enterContext(patch.object(export,name,side_effect=AssertionError(name)))
            self.addCleanup(blocked.assert_not_called)
        self.team_source = self.root/"PRIVATE.json"
        self.team_file = self.file.with_name("qoder-team.json")
        return ["--input-qoder-team",str(self.team_source),"--output",str(self.team_file)]

    @staticmethod
    def team_quota(used,limit,unit="credits"):
        return dict(quotaSummary=dict(usedValue=used,limitValue=limit,unit=unit))

    def team_body(self,**changes):
        # Qoder OpenAPI, Member APIs §6. The example identifier is replaced.
        return dict(dict(userId="PRIVATE",status="active",lastResetAt="2026-03-01T00:00:00Z",
                         nextResetAt="2026-04-01T00:00:00Z",planQuota=self.team_quota(350.5,1000),
                         resourcePackageQuota=self.team_quota(100,500),totalQuota=self.team_quota(450.5,1500),
                         sharedQuota=self.team_quota(200,1000)),**changes)

    def test_team_member_example_excludes_shared_cap_from_total_and_never_claims_freshness(self):
        args = self.team_args()
        original = json.dumps(self.team_body())
        self.team_source.write_text(original)
        self.assertIn("历史核对",self.run_cli(args,0))
        self.assertEqual(self.team_source.read_text(),original)
        self.assertEqual(self.team_file.parent.stat().st_mode&0o777,0o700)
        self.assertEqual(self.team_file.stat().st_mode&0o777,0o600)
        self.assertEqual(list(self.team_file.parent.iterdir()),[self.team_file])
        row = dict(provider="qoder-team",ok=True,status="ok",period_start="2026-03-01T00:00:00+00:00",
                   period_end="2026-04-01T00:00:00+00:00",lanes=[
                       dict(window="plan",used=350.5,total=1000),dict(window="resource",used=100,total=500),
                       dict(window="total",used=450.5,total=1500),dict(window="shared",used=200,total=1000)])
        self.assertEqual(json.loads(self.team_file.read_text()),
                         dict(schema="zhan.qoder-team/v1",fetched_at=None,stale=True,providers=[row],pending={}))

    def test_team_restricted_example_drops_all_amounts_and_identity(self):
        args = self.team_args()
        body = self.team_body(status="restricted",planQuota=self.team_quota(1000,1000),
                              totalQuota=self.team_quota(1000,1000))
        del body["resourcePackageQuota"],body["sharedQuota"]
        self.team_source.write_text(json.dumps(body))
        self.assertIn("受限",self.run_cli(args,1))
        raw = self.team_file.read_text()
        for private in ("PRIVATE","userId","1000","quotaSummary"):
            self.assertNotIn(private,raw)
        doc = json.loads(raw)
        self.assertEqual(list(doc["pending"]),["qoder-team"])
        row, = doc["providers"]
        self.assertEqual((row["status"],row["ok"],row["lanes"]),("restricted",False,[]))

    def test_team_optional_resource_shared_unlimited_zero_and_decimal_sum(self):
        args = self.team_args()
        body = self.team_body(planQuota=self.team_quota(0,0),totalQuota=self.team_quota(0,0),
                              sharedQuota=self.team_quota(0,-1),lastResetAt="2026-03-01T08:00:00+08:00")
        del body["resourcePackageQuota"]
        self.team_source.write_text(json.dumps(body))
        self.run_cli(args,0)
        row, = json.loads(self.team_file.read_text())["providers"]
        self.assertEqual(row["period_start"],"2026-03-01T00:00:00+00:00")
        self.assertEqual(row["lanes"],[dict(window="plan",used=0,total=0),dict(window="total",used=0,total=0),
                                      dict(window="shared",used=0,unlimited=True)])
        body = self.team_body(planQuota=self.team_quota(.1,1),resourcePackageQuota=self.team_quota(.2,2),
                              totalQuota=self.team_quota(.3,3),sharedQuota=None)
        self.team_source.write_text(json.dumps(body))
        row, = export._team_snapshot(self.team_source)["providers"]
        self.assertEqual(row["lanes"][-1],dict(window="total",used=.3,total=3))

    def test_team_rejects_ambiguous_period_amount_credential_and_error_payloads(self):
        args = self.team_args()
        invalid = [
            dict(error="PRIVATE"),dict(authorization="PRIVATE"),dict(userId=""),dict(status="pending"),
            dict(lastResetAt="2026-03-01T00:00:00"),dict(lastResetAt="PRIVATE"),
            dict(nextResetAt="2026-03-01T00:00:00Z"),dict(nextResetAt="2026-03-01T01:00:00+02:00"),
            dict(totalQuota=self.team_quota(650.5,2500)),dict(planQuota=self.team_quota(350.5,1000,"usd")),
            dict(planQuota=self.team_quota(350.5,-1)),dict(resourcePackageQuota=None),
            dict(sharedQuota={"quotaSummary":dict(usedValue=1,limitValue=2,unit="credits",name="PRIVATE")})]
        invalid.extend(dict(sharedQuota=self.team_quota(bad,1000)) for bad in
                       (-1,1001,False,"10",None,{},float("nan"),float("inf")))
        raw = json.dumps(self.team_body())
        samples = [json.dumps(self.team_body(**change)) for change in invalid]+[
            raw.replace("350.5","350.5000000000000001"),raw.replace("350.5","1e10000"),
            raw.replace('"unit":','"unit":"PRIVATE","unit":'),raw.replace('"active"','"active","status":"restricted"'),
            " "*65536+raw,"[PRIVATE]","{}","null",json.dumps({"quotas":[self.team_body()]})]
        for n,sample in enumerate(samples):
            with self.subTest(case=n):
                self.team_source.write_text(sample)
                self.run_cli(args,2)
                self.assertFalse(self.team_file.parent.exists())

    def test_team_rejects_links_mixed_options_personal_paths_and_overwrites(self):
        args = self.team_args()
        self.team_source.write_text(json.dumps(self.team_body()))
        link = self.root/"alias.json"
        link.symlink_to(self.team_source)
        for extra in (["--read-once"],["--prompt-key"],["--json"],["--provider","qoder"],args[:2],args[2:]):
            self.run_cli(args+extra,2)
        self.run_cli(["--read-once","--provider","qoder",*args[2:]],2)
        self.run_cli(["--input-qoder-team",str(link),*args[2:]],2)
        self.run_cli([*args[:-1],str(self.file)],2)
        self.assertFalse(self.team_file.parent.exists())
        self.team_file.parent.mkdir()
        self.team_file.write_text("original")
        self.run_cli(args,2)
        self.assertEqual(self.team_file.read_text(),"original")

    def test_manual_needs_explicit_request_one_supported_region_and_new_folder(self):
        args = self.manual_args()
        invalid = [args[1:],args+["--provider","kimi"],args+["--read-once"],args+["--prompt-key"],
                   args+["--json"],args[:-2]+["--json"],args[:-2],args+["--url","https://PRIVATE"],
                   args+["PRIVATE"],args[:-1]+[str(self.root/"fresh"/"PRIVATE.json")],
                   args[:-1]+[str(self.root/"parent"/".."/"fresh"/"quota-live.json")]]
        invalid.extend(self.manual_args(p) for p in ("qoder","qoder-cn","zcode","antigravity","https://PRIVATE"))
        with patch.object(export.getpass,"getpass") as prompt,patch.object(export,"_adapter") as adapter:
            for invalid_args in invalid:
                self.run_cli(invalid_args,2,tty=True)
            self.assertFalse(self.file.parent.exists())
            self.file.parent.mkdir()
            self.file.write_text("original")
            self.run_cli(args,2,tty=True)
            self.assertEqual(self.file.read_text(),"original")
            prompt.assert_not_called()
            adapter.assert_not_called()

    def test_manual_never_accepts_pipes_visible_entry_or_session_material(self):
        args = self.manual_args()
        with patch.object(export.getpass,"getpass") as prompt,patch.object(export,"_adapter") as adapter:
            self.run_cli(args,2)
            prompt.assert_not_called()
            for invalid in ("","PRIVATE","Bearer fake-PRIVATE-TEST","PRIVATE\r\nX: OTHER-VALUE",
                            "Cookie=PRIVATE-SESSION","eyJPRIVATE.header.body","PRIVATE-邮件地址@example.com"):
                prompt.return_value = invalid
                self.run_cli(args,2,tty=True)
            def unsafe_tty(*args):
                export.warnings.warn("PRIVATE",export.getpass.GetPassWarning)
                return "PRIVATE-SHOULD-NOT-BE-USED"
            for failure in (unsafe_tty,KeyboardInterrupt(),EOFError()):
                prompt.side_effect = failure
                self.assertIn("私有终端",self.run_cli(args,2,tty=True))
            self.assertFalse(self.file.parent.exists())
            adapter.assert_not_called()

    def manual_result(self,source,response,code):
        self.file = self.root/("result-"+str(len(list(self.root.iterdir()))))/"quota-live.json"
        observed = []
        def read(request,timeout):
            observed.append((request.full_url,request.get_method(),request.data,request.get_header("Authorization"),
                             request.headers.get("Authorization"),timeout))
            if isinstance(response,Exception):
                raise response
            status,body = response
            stream = BytesIO(body if isinstance(body,bytes) else json.dumps(body).encode())
            stream.status = status
            return stream
        with (patch("urllib.request.build_opener") as builder,
              patch.object(export.getpass,"getpass",return_value="PRIVATE-TEST-ONLY-VALUE") as prompt,
              patch.object(export,"_reader",side_effect=AssertionError("no fallback")) as reader,
              patch.dict(os.environ,ANTHROPIC_AUTH_TOKEN="PRIVATE-IGNORED",SSLKEYLOGFILE=str(self.root/"log"))):
            builder.return_value.open.side_effect = read
            self.run_cli(self.manual_args(source),code,tty=True)
            prompt.assert_called_once()
            self.assertIn(export._ACCESS[source][0],prompt.call_args.args[0])
            reader.assert_not_called()
            self.assertNotIn("dynamic_credentials",sys.modules)
            builder.assert_called_once()
            redirect,https = builder.call_args.args
            with self.assertRaises(RuntimeError):
                redirect.redirect_request(None,None,302,None,None,"https://PRIVATE")
            self.assertTrue(https._context.check_hostname)
            self.assertEqual(https._context.verify_mode,export.ssl.CERT_REQUIRED)
            self.assertFalse((self.root/"log").exists())
            builder.return_value.open.assert_called_once()
            self.assertIsNone(builder.return_value.open.call_args.args[0].get_header("Authorization"))
        self.assertEqual(list(self.file.parent.iterdir()),[self.file])
        self.assertEqual(self.file.parent.stat().st_mode&0o077,0)
        self.assertEqual(self.file.stat().st_mode&0o077,0)
        raw = self.file.read_text()
        for word in ("PRIVATE","Bearer","Authorization","https://","cookie","user_id"):
            self.assertNotIn(word,raw)
        row, = json.loads(raw)["providers"]
        self.assertEqual(row.get("source",row["provider"]),source)
        request, = observed
        return row,request

    def test_manual_exact_headers_and_no_environment_or_connector(self):
        mm = {"model_remains":[dict(model_name="PRIVATE",current_interval_remaining_percent=1)]}
        glm = {"data":{"limits":[dict(unit=6,percentage=50)]}}
        endpoints = [
            ("minimax","api.minimax.cn/backend/account/token_plan/remains_percent",mm,"Bearer "),
            ("minimax-io","api.minimax.io/backend/account/token_plan/remains_percent",mm,"Bearer "),
            ("glm","api.z.ai/api/monitor/usage/quota/limit",glm,""),
            ("glm-cn","open.bigmodel.cn/api/monitor/usage/quota/limit",glm,""),
            ("opencode-go","opencode.ai/inference/go/v1/usage",{"usage":{"weekly":{"percent":0}}},"Bearer "),
            ("kimi","api.kimi.com/coding/v1/usages",{"usage":{"limit":10,"used":5}},"Bearer ")]
        self.assertEqual(set(export._PROMPT_KEYS),{source for source,*_ in endpoints})
        for source,path,body,prefix in endpoints:
            with self.subTest(source=source):
                row,request = self.manual_result(source,(200,dict(body,user_id="PRIVATE",cookie="PRIVATE")),0)
                self.assertEqual(request,("https://"+path,"GET",None,prefix+"PRIVATE-TEST-ONLY-VALUE",None,6))
                self.assertEqual(row["status"],"ok")
                self.assertTrue(row["lanes"])

    def test_manual_refusals_timeouts_and_errors_never_repeat_or_fall_back(self):
        for response,status in [
            ((200,b" "*65536+b"{}"),"read_failed"),((200,b'{"data":{},"data":{}}'),"read_failed"),
            ((200,{"base_resp":{"status_code":1016}}),"denied"),((302,{}),"read_failed"),
            ((200,{"model_remains":[{"current_interval_remaining_percent":5}],
                    "info":"PRIVATE-TEST-ONLY-VALUE"}),"read_failed"),
            ((401,{}),"denied"),((403,{}),"denied"),((429,{}),"limited"),
            (urllib.error.HTTPError("PRIVATE",403,"PRIVATE",{},BytesIO()),"denied"),
            (RuntimeError("PRIVATE"),"read_failed"),(urllib.error.URLError(TimeoutError()),"timeout")]:
            row,_ = self.manual_result("minimax",response,1)
            self.assertEqual(row,dict(provider="minimax",ok=False,status=status,lanes=[]))

    def test_legacy_still_requires_connector_and_converts_unregistered_status(self):
        module = export._adapter()
        self.assertNotIn("dynamic_credentials",sys.modules)
        self.proxy.mkdir()
        (self.proxy/"dynamic_credentials.py").write_text(
            "class DynamicCredentialError(Exception): pass\n"
            "def add_surrogate_to_request(*args,**kwargs): raise DynamicCredentialError('PRIVATE')\n")
        original = sys.path[:]
        doc,_ = self.snapshot(["glm"],1)
        self.assertEqual(sys.path,original)
        self.assertEqual(doc["providers"][0]["status"],"pending_registration")
        self.assertEqual(module.glm()["status"],"pending_registration")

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

    def test_installed_exports_stay_outside_the_kit_before_prompt_or_import(self):
        kit = self.root/"zhan-project"
        tools = kit/"tools"
        tools.mkdir(parents=True)
        args = self.team_args()
        self.team_source.write_text(json.dumps(self.team_body()))
        with patch.object(export,"__file__",str(tools/"zhan_quota_snapshot.py")),chdir(kit):
            for command in (self.manual_args()[:-1]+["fresh/quota-live.json"],
                            args[:-1]+[str(tools/"fresh"/"qoder-team.json")]):
                self.assertIn("安装包外",self.run_cli(command,2))
            self.assertEqual(list(kit.rglob("*")),[tools])
            self.run_cli(args,0)
            self.assertTrue(self.team_file.is_file())

    def test_missing_connector_and_external_program_are_explicit(self):
        doc,out = self.snapshot(["glm","antigravity"],1)
        self.assertEqual([p["status"] for p in doc["providers"]],["unavailable","skipped"])
        self.assertIn("已跳过",out)
        self.assertIn("连接器",out)
        self.assertTrue(all(not p["ok"] and p["lanes"]==[] for p in doc["providers"]))

    def test_original_seven_sources_keep_qoder_regions_and_pending_separate_from_team(self):
        # 4cf4ba23 backend/hud/quota.py predates the eighth, Antigravity reader.
        providers = ["minimax","glm","opencode-go","qoder-cn","qoder","zcode","kimi"]
        module = self.simulated([])
        module.get_via_connector.side_effect = [
            (200,{"model_remains":[dict(current_interval_remaining_percent=0)]}),
            (200,{"limits":[dict(unit=6,percentage=55)]}),
            module.DynamicCredentialError("PRIVATE"),(403,{}),
            (200,{"userQuota":dict(total=10,remaining=2,used=8)}),TimeoutError()]
        self.run_cli(["--read-once","--provider","qoder-team","--output",str(self.file)],2)
        doc,_ = self.snapshot(providers,1)
        self.assertEqual(set(doc),{"fetched_at","providers","pending"})
        self.assertEqual([p["status"] for p in doc["providers"]],
                         ["ok","ok","pending_registration","denied","ok","unsupported","timeout"])
        self.assertEqual(list(doc["pending"]),["opencode-go","qoder-cn","zcode","kimi"])
        self.assertTrue(all(not p["lanes"] and not p["ok"] for p in doc["providers"] if p["provider"] in doc["pending"]))
        self.assertEqual([c.args[1] for c in module.get_via_connector.call_args_list],[
            "custom.minimax","custom.zai-glm","custom.opencode-go","custom.qoder-cn","custom.qoder","custom.kimi"])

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
            {"usages":{"limit_7d":{"used_ratio":.4}}}]
        module = self.simulated([(200,dict(b,extra="PRIVATE")) for b in bodies])
        doc,_ = self.snapshot(export._READERS,0)
        self.assertEqual(set(doc),{"fetched_at","providers","pending"})
        self.assertEqual(doc["pending"],{})
        self.assertEqual([c.args[1] for c in module.get_via_connector.call_args_list],
                         ["custom.minimax","custom.zai-glm","custom.opencode-go","custom.qoder","custom.qoder-cn","custom.kimi"])
        lanes = [p["lanes"][0] for p in doc["providers"]]
        self.assertEqual(lanes[0]["remain_5h_pct"],0)
        self.assertEqual(lanes[1],dict(unit=6,percentage=75,next_reset_time="unknown"))
        self.assertEqual(lanes[2]["used_pct"],week["used_pct"])
        self.assertEqual([x["remaining"] for x in (lanes[3],lanes[4])],[0,2])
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
        doc,_ = self.snapshot(["minimax","glm","opencode-go","qoder","kimi","qoder-cn"],1)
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
            ("glm",{"data":{"limits":[{"percentage":15,"remain_pct":30}]}}),
            ("glm",{"refreshFailed":True,"data":{"limits":[{"percentage":15}]}}),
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
            ("glm",{"data":{"code":500,"limits":[{"percentage":2}]}})]
        module = self.simulated([(200,body) for _,body in cases])
        for provider,body in cases:
            with self.subTest(provider=provider):
                self.assertEqual(export._one(module,provider),("read_failed",[]))

    def test_simulated_success_codes_and_zero_values(self):
        self.simulated([
            (200,{"data":{"base_resp":{"status_code":0},"model_remains":[{"current_weekly_remaining_percent":0}]}}),
            (200,{"code":200,"success":True,"data":{"limits":[{"percentage":0}]}}),
            (200,{"result":{"success":True,"userQuota":{"remaining":0}}}),
            (200,{"data":{"user_quota":{"total":0,"remaining":0,"used":0}}})])
        doc,_ = self.snapshot(["minimax","glm","qoder","qoder-cn"],0)
        self.assertEqual(doc["providers"][-1]["lanes"],[{"window":"credits","total":0,"used":0,"remaining":0}])

    def test_simulated_conflicting_aliases_are_not_silently_chosen(self):
        cases = [
            ("qoder",{"userQuota":{"remaining":0},"expiresAt":"PRIVATE","expires_at":"unknown"}),
            ("qoder-cn",{"data":{"userQuota":{"used":0}},"result":{"userQuota":{"used":5}}}),
            ("qoder",{"userQuota":{"remaining":0},"user_quota":{"remaining":3}}),
            ("qoder-cn",{"userQuota":{"remaining":0},"user_quota":{"remaining":False}})]
        module = self.simulated([(200,body) for _,body in cases])
        for provider,body in cases:
            with self.subTest(provider=provider):
                self.assertEqual(export._one(module,provider),("read_failed",[]))

    def test_zcode_is_not_a_registration_request_and_never_imports_connector(self):
        with patch.object(export,"_reader") as reader:
            doc,_ = self.snapshot(["zcode"],1)
        reader.assert_not_called()
        self.assertEqual(doc["providers"],[dict(provider="zcode",ok=False,status="unsupported",lanes=[])])

    def test_official_minimax_example_and_no_cross_region_fallback(self):
        # Public M Plan example, https://platform.minimax.io/docs/m-plan/usage-rules.md
        row = dict(model_name="general",current_interval_used_percent="8%",
                   current_interval_total_percent="100%",current_interval_status=1,
                   end_time=1796731215319,remains_time=1553506,
                   current_weekly_used_percent="19%",current_weekly_total_percent="100%",
                   current_weekly_status=1,weekly_end_time=1797274352477,weekly_remains_time=544690664)
        scale = dict(row,current_interval_status=3,current_weekly_status=2,current_weekly_used_percent="100%")
        module = self.simulated([(200,{"model_remains":[r],"base_resp":{"status_code":0}}) for r in (row,scale)])
        info = export._one(module,"minimax-io")
        self.assertEqual(info[0],"ok")
        lane, = info[1]
        self.assertEqual((lane["remain_5h_pct"],lane["remain_week_pct"]),(92,81))
        self.assertTrue(lane["reset_5h"].endswith("319000+00:00"))
        self.assertTrue(lane["reset_week"].endswith("477000+00:00"))
        doc,_ = self.snapshot(["minimax"],0)
        lane, = doc["providers"][0]["lanes"]
        self.assertIs(lane["unlimited_5h"],True)
        self.assertNotIn("remain_5h_pct",lane)
        self.assertEqual(lane["remain_week_pct"],0)
        self.assertEqual([c.args for c in module.get_via_connector.call_args_list],[
            ("https://api.minimax.io/backend/account/token_plan/remains_percent","custom.minimax-io",["api.minimax.io"]),
            ("https://api.minimax.cn/backend/account/token_plan/remains_percent","custom.minimax",["api.minimax.cn"])])

    def test_explicit_regions_and_single_output_only(self):
        module = self.simulated([(200,{"code":200,"data":{"limits":[dict(type="TOKENS_LIMIT",
                        percentage=75,number=5,unit=3,nextResetTime=1796731215319)]}})])
        for args in (["--provider","minimax","--provider","minimax-io","--output",str(self.file)],
                     ["--json","--provider","glm","--provider","kimi"],
                     ["--json","--provider","glm","--output",str(self.file)]):
            self.run_cli(["--read-once",*args],2)
        self.run_cli(["--json","--provider","glm"],2)
        self.assertFalse(self.file.parent.exists())
        module.get_via_connector.assert_not_called()
        raw = self.run_cli(["--json","--read-once","--provider","glm-cn"],0)
        row = json.loads(raw)["providers"][0]
        self.assertEqual((row["provider"],row["source"]),("glm","glm-cn"))
        self.assertEqual(row["lanes"][0]["percentage"],75)
        self.assertTrue(row["lanes"][0]["next_reset_time"].endswith("319000+00:00"))
        module.get_via_connector.assert_called_once_with(
            "https://open.bigmodel.cn/api/monitor/usage/quota/limit","custom.glm-cn",["open.bigmodel.cn"])

    def test_official_opencode_example_preserves_an_exhausted_window_and_current_endpoint(self):
        module = self.simulated([(200,{"usage":{
            "rolling":dict(status="ok",percent=30,resetsAt="2026-11-21T15:00:00.000Z"),
            "weekly":dict(status="rate-limited",percent=100,resetsAt="2026-11-23T00:00:00.000Z"),
            "monthly":dict(status="ok",percent=50,resetsAt="2026-12-01T00:00:00.000Z")}})])
        doc,_ = self.snapshot(["opencode-go"],0)
        self.assertEqual([w["used_pct"] for w in doc["providers"][0]["lanes"]],[30,100,50])
        module.get_via_connector.assert_called_once_with(
            "https://opencode.ai/inference/go/v1/usage","custom.opencode-go",["opencode.ai"])

    def test_kimi_cli_count_based_schema_and_no_optimistic_defaults(self):
        body = {"usage":{"limit":"100","remaining":"34","name":"PRIVATE"},
                "limits":[{"window":{"duration":300,"timeUnit":"TIME_UNIT_MINUTE"},
                    "detail":{"used":0,"limit":10,"resetAt":"2026-12-31T12:30:00Z"}}]}
        module = self.simulated([(200,body)])
        doc,_ = self.snapshot(["kimi"],0)
        short,week = doc["providers"][0]["lanes"]
        self.assertEqual((short["window"],short["used_ratio"],short["remaining"]),("limit_5h",0,10))
        self.assertEqual((week["window"],week["used_ratio"],week["used"]),("limit_7d",.66,66))
        module.get_via_connector.assert_called_once_with(
            "https://api.kimi.com/coding/v1/usages","custom.kimi",["api.kimi.com"])

    def test_contradictory_windows_and_error_codes(self):
        row = dict(current_interval_status=1,current_interval_total_percent="100%",current_interval_used_percent="80%")
        cases = [
            ("minimax",{"model_remains":[dict(row,current_interval_status=2)]}),
            ("minimax",{"model_remains":[dict(row,current_interval_remaining_percent=35)]}),
            ("minimax",{"model_remains":[dict(row,current_interval_used_percent="1e+2%")]}),
            ("minimax",{"model_remains":[dict(row,current_interval_status=True)]}),
            ("minimax",{"model_remains":[dict(row,current_interval_total_percent="50%")]}),
            ("opencode-go",{"usage":{"rolling":dict(status="rate-limited",percent=10)}}),
            ("kimi",{"usage":dict(limit=3,remaining=1,used=3)}),
            ("kimi",{"usage":dict(limit=3)}),
            ("kimi",{"usage":dict(limit=3,used=True)}),
            ("kimi",{"usage":dict(limit=0,used=0)}),
            ("kimi",{"usage":dict(limit=10,used=0),"usages":dict(limit_7d=dict(used_ratio=1))}),
            ("kimi",{"limits":[{"window":dict(duration=7,timeUnit="DAY"),"detail":dict(ok=False,limit=3,used=2)}]})]
        module = self.simulated([(200,body) for _,body in cases])
        for provider,body in cases:
            with self.subTest(provider=provider,body=body):
                self.assertEqual(export._one(module,provider),("read_failed",[]))
        module.get_via_connector.side_effect = [(200,{"base_resp":{"status_code":1016}}),
                                                (401,{}),(403,{}),(429,{}),(302,{})]
        self.assertEqual([export._one(module,name)[0] for name in
             ("minimax","glm","qoder","opencode-go","qoder-cn")],
             ["denied","denied","denied","limited","read_failed"])
        module.get_via_connector.side_effect = [TimeoutError(),urllib.error.URLError(TimeoutError()),urllib.error.URLError("PRIVATE")]
        self.assertEqual([export._one(module,"glm")[0] for _ in range(3)],["timeout","timeout","read_failed"])

    def test_only_get_exact_endpoint_and_bounded_unique_json(self):
        module = self.simulated([])
        url = "https://api.z.ai/api/monitor/usage/quota/limit"
        for request in (urllib.request.Request(url,data=b"no"),urllib.request.Request(url,method="POST"),
                        urllib.request.Request(url+"?account=1")):
            with self.assertRaises(ValueError):
                export._open(module,url,request)
        for raw in (b'{"limits":[],"limits":[]}',b" "*65536+b"{}"):
            stream = BytesIO(raw)
            stream.status = 200
            with patch("urllib.request.build_opener") as proxy:
                proxy.return_value.open.return_value = stream
                with self.assertRaises(ValueError):
                    export._open(module,url,urllib.request.Request(url))
                proxy.return_value.open.assert_called_once()
                self.assertIsInstance(proxy.call_args.args[0],module.NoRedirect)


if __name__ == "__main__":
    main()
