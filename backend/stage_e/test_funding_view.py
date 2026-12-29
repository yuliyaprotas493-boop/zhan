"""Read only files written by these tests, with the real private directory checks."""
from datetime import datetime, timezone
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

from batch2_protocol import Refusal
from . import dialogue, dialogue_store, funding_view, personal_space


class Funding(TestCase):
    def setUp(self):
        self.home = Path(self.enterContext(TemporaryDirectory()))
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.host = personal_space.open_space(self.home,create=True)
        self.service = dialogue.Dialogue(self.host)
        self.host.workbench.legacy_source = self.root
        self.at = datetime.now(timezone.utc).isoformat()

    def put(self, kind, **data):
        target = self.root/(kind+"-live.json")
        target.write_text(json.dumps(data))
        return target

    def view(self):
        return funding_view.handle(self.service,{})

    def test_quota_source_failure_is_not_unregistered_or_zero(self):
        self.put("quota",providers=[
            dict(provider="minimax",ok=False,status="unavailable",lanes=[dict(remain_week_pct=0)]),
            dict(provider="glm",ok=False,status="pending_registration"),
            dict(provider="antigravity",ok=False,status="skipped"),
            dict(provider="qoder",ok=False,status={"message":"PRIVATE"})])
        rows=self.view()["quota"]["groups"][0]["rows"]
        self.assertEqual([r["value"] for r in rows],["当前环境缺少可用的只读连接器","待登记只读凭证",
              "已跳过，未读取额度","旧版未读到额度，请核对连接或权限"])
        self.assertNotIn("PRIVATE",str(rows))

    def test_old_snapshots_with_conflicting_status_hide_cached_values(self):
        for status in ("read_failed","pending_registration","unavailable","skipped",None,{"reason":"PRIVATE"}):
            self.put("quota",providers=[dict(provider="glm",ok=True,status=status,lanes=[dict(percentage=15)])])
            rows=self.view()["quota"]["groups"][0]["rows"]
            self.assertNotIn("%",str(rows))
            self.assertNotIn("PRIVATE",str(rows))
        self.put("quota",providers=[dict(provider="glm",ok=True,status="ok",lanes=[dict(percentage=15)])])
        self.assertIn("85%",str(self.view()["quota"]["groups"]))

    def test_quota_windows_units_pending_and_failed_do_not_expose_raw(self):
        providers = [
            dict(provider="minimax",ok=True,endpoint="PRIVATE",lanes=[
                dict(model="general",remain_5h_pct=0,remain_week_pct=19.5)]),
            dict(provider="glm",ok=True,lanes=[dict(unit=6,percentage=61,remain_pct=39)]),
            dict(provider="kimi",ok=True,lanes=[dict(window="limit_7d",used_ratio=.25)]),
            dict(provider="opencode-go",ok=True,lanes=[dict(window="weekly",used_pct=20)]),
            dict(provider="qoder",ok=True,lanes=[dict(window="credits",total=10,used=10,remaining=0)]),
            dict(provider="zcode",ok=True,lanes=[dict(window="custom",used=8,total=9,remaining=4)]),
            dict(provider="qoder-cn",ok=False,status="pending_registration",needs="PRIVATE",lanes=[dict(total=12345)]),
            dict(provider="antigravity",ok=True,lanes=[dict(window="Weekly",remain_pct=88,raw="PRIVATE")])]
        path = self.put("quota",providers=providers,fetched_at=self.at,pending={"qoder-cn":"PRIVATE"})
        original = path.read_bytes()
        data = self.view()
        self.assertIs(data["actionAllowed"],False)
        self.assertEqual(data["quota"]["state"],"snapshot")
        self.assertEqual(data["cost"]["state"],"missing")
        rows = data["quota"]["groups"][0]["rows"]
        self.assertEqual([r["value"] for r in rows], [
            "剩余 0%", "剩余 19.5%", "剩余 39%，已用 61%", "剩余 75%，已用 25%", "剩余 80%，已用 20%",
            "剩余 0，已用 10，总额 10", "额度不一致，待核对", "待登记只读凭证","剩余 88%，已用 12%"])
        self.assertNotIn("PRIVATE",str(data))
        self.assertEqual(path.read_bytes(),original)
        self.put("quota",providers=providers,fetched_at=self.at,refreshFailed=True)
        self.assertEqual(self.view()["quota"]["groups"],[])

    def test_amount_basis_and_separate_attribution(self):
        channels = [dict(label="中转",currency="USD",billingType="metered",amount=.000007,tokens=dict(total=7)),
                    dict(label="订阅",currency="CNY",billingType="subscription",amount=12),
                    dict(label="积分",currency="CNY",billingType="credits",amount=1.25,creditsUsed=100),
                    dict(label="免费",currency="USD",billingType="free",amount=0),
                    dict(label="待填",currency="USD",billingType="metered",amount=None,missingConfig=["input"],
                         listPriceEstimate=dict(usd=8000),note="PRIVATE")]
        self.put("cost",generatedAt=self.at,byPersonCostUsd={"小林":-1.25},ledgerRows=2,unknownCostUsd=3,
                 snapshotTotalsForReconciliation=dict(balanceUsd=0,checkedAt="2020-01-01T00:00:00Z"),
                 amountAccount=dict(schema="amount-account/v1",channels=channels,configFile="PRIVATE",
                                    totalsByCurrencyComputedOnly=dict(USD=.000007,CNY=13.25)),
                 tokenAccount=dict(schema="token-account/v1",totals=dict(total=7),ledgerFile="PRIVATE"),
                 activity=dict(totalMessages=7,byPerson={"小林":dict(messages=7,models={"PRIVATE":7})}))
        data = self.view()
        self.assertNotIn("PRIVATE",str(data))
        self.assertNotIn("8000",str(data["cost"]["groups"][-1]))
        overview,activity,ledger,amounts = data["cost"]["groups"]
        self.assertEqual(overview["rows"][0]["value"],"USD 0")
        self.assertEqual(overview["rows"][0]["note"],"历史余额")
        self.assertEqual(overview["rows"][-1]["value"],"7 词元")
        self.assertEqual(activity["rows"][0]["value"],"7 条")
        self.assertEqual([r["value"] for r in ledger["rows"]],["USD -1.25","USD 3"])
        self.assertEqual([r["value"] for r in amounts["rows"]],
                         ["USD 0.000007","CNY 12","CNY 1.25","USD 0","待补输入单价","USD 0.000007","CNY 13.25"])
        self.assertIn("按配置实价估算",amounts["rows"][0]["note"])

    def test_builtin_subscription_label_does_not_admit_paths_or_impersonators(self):
        official=dict(id="opencode-go",label="OpenCode Go/订阅模型",currency="USD",billingType="subscription",amount=8)
        rows=funding_view._amounts(dict(schema="amount-account/v1",channels=[
            official,dict(official,label="private/path"),dict(official,id="other")]))
        self.assertEqual([r["name"] for r in rows[:3]],["OpenCode Go/订阅模型","渠道 2","渠道 3"])
        self.assertIn("USD 8",rows[0]["value"])

    def test_old_aliases_are_not_joined_to_bills_or_each_other(self):
        tokens = dict(schema="token-account/v1",countedRows=3,totals=dict(total=12),
                      byWhoModel=[dict(who="甲",model="small",total=8,rows=2),
                                  dict(who="甲",model="large",total=4,rows=1)])
        estimate = dict(schema="cost-estimate/v1",cost_source="price_map_estimate",
                        countedDayModelRows=3,estimatedCostUsdTotal=.3333,totalTokens=25,
                        byMember=[dict(member="甲",days=1,totalTokens=15,estimatedCostUsd=.1111),
                                  dict(member="乙",days=2,totalTokens=10,estimatedCostUsd=.2222)])
        channel = dict(label="订阅",billingType="subscription",currency="CNY",amount=5,
                       recordedSourceCostUsdPartial=.125,recordedSourceCostRows=2,rows=3)
        self.put("cost",tokenAccount=tokens,costEstimate=estimate,ledgerRows=1,byPersonCostUsd={"甲":2},
                 activity=dict(byPerson={"甲":dict(messages=9)}),
                 amountAccount=dict(schema="amount-account/v1",channels=[channel],
                                    totalsByCurrencyComputedOnly=dict(CNY=5)))
        overview,activity,bills,amounts,detail = self.view()["cost"]["groups"]
        self.assertEqual(detail["title"],"按旧代号看用量与牌价")
        self.assertEqual([(r["name"],r["value"]) for r in detail["rows"]],[
            ("观测用量 · 甲","8 词元"),("观测用量 · 甲","4 词元"),
            ("牌价估算 · 甲","USD 0.1111"),("牌价估算 · 乙","USD 0.2222")])
        self.assertIn("small",detail["rows"][0]["note"])
        self.assertIn("非实付",detail["rows"][2]["note"])
        self.assertEqual(bills["rows"][0]["value"],"USD 2")
        self.assertEqual([r["value"] for r in amounts["rows"]],["CNY 5","CNY 5"])
        self.assertIn("来源记录 USD 0.125",amounts["rows"][0]["note"])
        for covered in [0,True,-1,4]:
            row = funding_view._amounts(dict(schema="amount-account/v1",channels=[
                dict(channel,recordedSourceCostRows=covered)]))[0]
            self.assertNotIn("来源记录",row["note"])

    def test_alias_details_reconcile_independently_without_exposing_raw_fields(self):
        token = dict(who="private/path",model="sk-PRIVATE-EXAMPLE",rows=1,total=9,sessionId="PRIVATE")
        tokens = dict(schema="token-account/v1",countedRows=1,totals=dict(total=9),
                      byWhoModel=[token],ledgerFile="/private/PRIVATE")
        member = dict(member="ghp_PRIVATE_EXAMPLE",days=1,totalTokens=5,estimatedCostUsd=.1234)
        estimate = dict(schema="cost-estimate/v1",cost_source="price_map_estimate",totalTokens=10,
                        countedDayModelRows=2,estimatedCostUsdTotal=.2469,
                        byMember=[member,dict(member,member="乙")])
        def details(t=tokens,e=estimate):
            self.put("cost",tokenAccount=t,costEstimate=e)
            view = self.view()["cost"]
            self.assertNotIn("PRIVATE",str(view))
            self.assertNotIn("private/path",str(view))
            return view["groups"][-1]["rows"]
        observed,first,second = details()
        self.assertIn("模型待核对",observed["note"])
        self.assertIn("代号待核对",first["name"])
        self.assertEqual(second["value"],"USD 0.1234")
        for bad in [dict(countedRows=2),dict(totals=dict(total=1)),dict(byWhoModel=[dict(token,total=True)]),
                    dict(byWhoModel=[token]*201),dict(byWhoModel="invalid")]:
            self.assertEqual(details(t=dict(tokens,**bad))[0]["value"],"明细待核对")
        for bad in [dict(estimatedCostUsdTotal=.5),dict(totalTokens=1),dict(countedDayModelRows=1),
                    dict(byMember=[dict(member,estimatedCostUsd=False)]),dict(byMember=[None])]:
            self.assertEqual(details(e=dict(estimate,**bad)),[
                observed,funding_view._row("牌价估算","明细待核对","请核对原快照的记录、条数和合计")])
        self.assertEqual(details(e=dict(estimate,cost_source="other")),[observed])
        self.assertEqual(details(t=dict(tokens,ok=False)),[first,second])

    def test_no_activity_to_money_or_invalid_total(self):
        self.put("cost",generatedAt="2020-01-01T00:00:00Z",ledgerRows=0,unknownCostUsd=0,activity=dict(totalMessages=1100),
                 amountAccount=dict(schema="amount-account/v1",channels=[
                    dict(label="secret PRIVATE",billingType="subscription",amount=0,missingConfig=["monthlyFee"]),
                    dict(label="渠道",billingType="metered",currency="USD",amount=True)],
                    totalsByCurrencyComputedOnly={"USD":9000}))
        data = self.view()["cost"]
        self.assertEqual(data["state"],"historical")
        self.assertIn("1100 条",str(data))
        self.assertIn("待补实付月费",str(data))
        self.assertIn("尚无可核对的账单行",str(data))
        self.assertIn("与旧版合计不符",str(data))
        for text in ("USD 0","PRIVATE","9000"):
            self.assertNotIn(text,str(data["groups"]))

    def test_source_age_partial_cost_and_secondary_estimate(self):
        envelope = dict(schema="console-envelope/v1",writer_id="cost_refresh",mode="live",seq=2,
                        source_ok=True,ttl_sec=900,updated_at=self.at)
        data = dict(tokenAccount=dict(schema="token-account/v1",totals=dict(total=12),
                       amount=dict(sourceCostUsdRows=1,sourceCostUsdRecordedPartial=.15)),
                    costEstimate=dict(schema="cost-estimate/v1",cost_source="price_map_estimate",
                                      countedDayModelRows=3,estimatedCostUsdTotal=.5))
        self.put("cost",**data)
        self.assertEqual(self.view()["cost"]["state"],"historical")
        self.put("cost",generatedAt=self.at,_envelope=envelope,**data)
        view = self.view()["cost"]
        self.assertEqual(view["state"],"snapshot")
        self.assertEqual([r["value"] for r in view["groups"][0]["rows"][-2:]],["USD 0.15","USD 0.5"])
        self.put("cost",generatedAt=self.at,_envelope=dict(envelope,ttl_sec=99999),**data)
        self.assertEqual(self.view()["cost"]["state"],"historical")
        self.put("cost",generatedAt=self.at,_envelope=dict(envelope,source_ok=False),**data)
        self.assertEqual(self.view()["cost"]["groups"],[])

    def test_invalid_sources_are_independent_and_permission_checked(self):
        file = self.root/"cost-live.json"
        file.write_text('{"ledgerRows":2,"ledgerRows":1}')
        self.put("quota",providers=[dict(provider="glm",ok=True,lanes=[dict(percentage=True)])],fetched_at=self.at)
        data = self.view()
        self.assertEqual(data["cost"]["state"],"invalid")
        self.assertEqual(data["quota"]["groups"][0]["rows"][0]["value"],"待核对")
        outside = self.home/"unrelated.json"
        outside.write_text('{"ledgerRows":3}')
        file.rename(file.with_suffix(".old"))
        file.symlink_to(outside)
        self.assertEqual(self.view()["cost"]["state"],"invalid")
        with self.assertRaises(dialogue_store.Conflict):
            funding_view.handle(self.service,{"path":"unrelated.json"})
        self.host.workbench.legacy_source = None
        self.assertFalse(self.view()["connected"])
        self.host.personal_space = False
        with self.assertRaises(Refusal):
            self.view()
        self.host.personal_space = True
        (self.home/"desk"/"DELIBERATIONS_REVOKED").touch()
        with self.assertRaises(Refusal):
            self.view()
