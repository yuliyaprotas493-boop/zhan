"""Read only files written by these tests, with the real private directory checks."""
from datetime import datetime, timezone, timedelta
from base64 import b64encode
from hashlib import sha256
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from batch2_protocol import Refusal
from . import dialogue, dialogue_store, funding_view, personal_space


def ledger(*items):
    raw=json.dumps(dict(schema="v9-charge-lines/v1",lines=items)).encode()
    return dict(op="reconcile",name="cost-ledger.jsonl",size=len(raw),sha256=sha256(raw).hexdigest(),
                data=b64encode(raw).decode())


def charge(n,usd,who="小林"):
    return dict(line=n,kind="named" if who else "unknown",who=who,model="校对模型",channel="metered",
                costUsd=usd,ts="2026-12-21T00:10:00+08:00")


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

    def test_provider_region_units_and_end_of_interval_survive_manual_import(self):
        dt=datetime.fromisoformat(self.at)
        end=(dt+timedelta(minutes=3)).isoformat()
        old=(dt-timedelta(seconds=1)).isoformat()
        self.put("quota",fetched_at=self.at,providers=[
            dict(provider="minimax",source="minimax-io",ok=True,status="ok",
                 lanes=[dict(remain_5h_pct=37,reset_5h=old,unlimited_week=True)]),
            dict(provider="glm",source="glm-cn",ok=True,status="ok",
                 lanes=[dict(type="TIME_LIMIT",unit=6,percentage=8,next_reset_time=end)]),
            dict(provider="kimi",status="ok",ok=True,
                 lanes=[dict(window="limit_7d",total=12,used=3,remaining=9,used_ratio=.25)]),
            dict(provider="qoder",source="glm-cn",ok=True,lanes=[dict(remaining=555)])])
        view=self.view()["quota"]
        rows=view["groups"][0]["rows"]
        self.assertEqual(view["validUntil"],funding_view._at(self.at)+900000)
        self.assertEqual(rows[0]["name"],"MiniMax 国际 5 小时")
        self.assertEqual(rows[0]["value"],"此期已结束")
        self.assertEqual(rows[1]["value"],"无此限制")
        self.assertEqual(rows[2]["name"],"GLM 国内 工具调用")
        self.assertIn("92%",rows[2]["value"])
        self.assertEqual(rows[3]["value"],"剩余 9，总额 12")
        self.assertEqual(rows[4]["value"],"来源与地区待核对")
        self.assertNotIn("555",str(rows[4]))
        self.assertNotIn("37%",str(rows))

    def test_payment_scope_survives_restart_and_differs_between_personal_spaces(self):
        scope=self.view()["matchScope"]
        self.assertRegex(scope,r"^[a-f0-9]{64}$")
        def reopen(home,create):
            service=dialogue.Dialogue(personal_space.open_space(home,create=create))
            return funding_view.handle(service,{})["matchScope"]
        self.assertEqual(scope,reopen(self.home,False))
        with TemporaryDirectory() as folder:
            self.assertNotEqual(scope,reopen(Path(folder),True))

    def test_quota_source_failure_is_not_unregistered_or_zero(self):
        self.put("quota",providers=[
            dict(provider="minimax",ok=False,status="unavailable",lanes=[dict(remain_week_pct=0)]),
            dict(provider="glm",ok=False,status="pending_registration"),
            dict(provider="antigravity",ok=False,status="skipped"),
            dict(provider="zcode",ok=False,status="unsupported"),
            dict(provider="qoder",ok=False,status={"message":"PRIVATE"})])
        rows=self.view()["quota"]["groups"][0]["rows"]
        self.assertEqual([r["value"] for r in rows],["当前环境缺少可用的只读连接器","待登记只读凭证",
              "已跳过，未读取额度","暂无独立查询入口，请到客户端核对","旧版未读到额度，请核对连接或权限"])
        self.assertNotIn("PRIVATE",str(rows))

    def test_old_snapshots_with_conflicting_status_hide_cached_values(self):
        for status in ("read_failed","pending_registration","unavailable","skipped",None,{"reason":"PRIVATE"}):
            self.put("quota",providers=[dict(provider="glm",ok=True,status=status,lanes=[dict(percentage=15)])])
            rows=self.view()["quota"]["groups"][0]["rows"]
            self.assertNotIn("%",str(rows))
            self.assertNotIn("PRIVATE",str(rows))
        self.put("quota",providers=[dict(provider="glm",ok=True,status="ok",lanes=[dict(percentage=15)])])
        self.assertIn("85%",str(self.view()["quota"]["groups"]))

    def test_unknown_provider_broken_lane_and_valid_sibling_are_independent(self):
        self.put("quota",providers=[
            dict(provider="PRIVATE",ok=True,lanes=[dict(used_pct=91)]),
            dict(provider="minimax",ok=True,lanes=None),
            dict(provider="glm",ok=True,lanes=[dict(percentage=101,remain_pct=77),
                                              dict(percentage=25,ok=False),dict(percentage=5)]),
            dict(provider="qoder",ok=True,lanes=[dict(total=5,used=7,remaining=-2)]),
            dict(provider="opencode-go",ok=True,error="PRIVATE",lanes=[dict(used_pct=8)]),
            dict(provider="kimi",ok=True,lanes=[dict(used_ratio=0)])])
        values=[r["value"] for r in self.view()["quota"]["groups"][0]["rows"]]
        self.assertEqual(values,["未识别此渠道的额度单位","额度窗口待核对","待核对","该窗口未读到额度",
                                 "剩余 95%，已用 5%","额度不一致，待核对","旧版未读到额度，请核对连接或权限",
                                 "剩余 100%，已用 0%"])
        self.assertNotIn("PRIVATE",str(self.view()))

    def test_stale_heartbeat_failed_collections_and_token_only_snapshot(self):
        token=dict(schema="token-account/v1",countedRows=1,totals=dict(total=15),
                   amount=dict(sourceCostUsdRows=2,sourceCostUsdRecordedPartial=94))
        self.put("cost",generatedAt=self.at,collector_heartbeat_at="2020-01-01T00:00:00Z",tokenAccount=token)
        view=self.view()["cost"]
        self.assertEqual(view["state"],"historical")
        self.assertIn("15 词元",str(view))
        for hidden in ("USD 94","渠道估算","中转余额"):
            self.assertNotIn(hidden,str(view))
        estimate=dict(schema="cost-estimate/v1",cost_source="price_map_estimate",estimatedCostUsdTotal=28,
                      countedDayModelRows=1,ingest=dict(ok=False,err="PRIVATE"))
        self.put("cost",tokenAccount=dict(token,status="failed"),costEstimate=estimate,
                 snapshotTotalsForReconciliation=dict(balanceUsd=5,ok=False))
        self.put("quota",providers=[dict(provider="glm",ok=True,lanes=[dict(percentage=20)])],error="PRIVATE")
        data=self.view()
        self.assertEqual(data["quota"]["state"],"failed")
        self.assertIn("用量账待核对",str(data))
        self.assertIn("估算记录待核对",str(data))
        for hidden in ("15 词元","USD 28","USD 5","80%","PRIVATE"):
            self.assertNotIn(hidden,str(data))

    def test_unsupported_or_conflicting_channel_verdict_cannot_create_a_charge(self):
        channel=dict(id="a",billingType="credits",currency="USD",creditsUsed=12,amount=9,
                     amountStatus="credits折算(估算,账单为准)")
        def rows(item,unknown=None):
            return funding_view._amounts(dict(schema="amount-account/v1",channels=[item],
                totalsByCurrencyComputedOnly={"USD":9},unknownAmountChannels=unknown or []))
        self.assertEqual(rows(channel)[0]["value"],"USD 9")
        for state in (None,False,"unknown","按量实价计算(估算,账单为准)","PRIVATE"):
            result=rows(dict(channel,amountStatus=state))
            self.assertNotIn("USD 9",str(result))
            self.assertNotIn("PRIVATE",str(result))
        self.assertNotIn("USD 9",str(rows(channel,["a"])))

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

    def test_minimized_ledger_compares_named_charges_and_missing_sources(self):
        doc = self.put("cost",generatedAt=self.at,ledgerRows=5,byPersonCostUsd={"小林":.1+.2,"乙":4,"丙":6},
                       unknownCostUsd=2.5,sources=dict(costLedger="rows=4 bad=1"))
        original=doc.read_bytes()
        request=ledger(charge(1,.1),charge(2,.2),charge(3,5,"乙"),charge(5,-.25,"乙"),
                       charge(6,.5,""),dict(kind="excluded",line=7),dict(kind="invalid",line=9))
        result=funding_view.handle(self.service,request)
        self.assertIs(result["actionAllowed"],False)
        view=result["ledger"]
        self.assertEqual(view["sha256"],request["sha256"])
        self.assertEqual([r["line"] for r in view["entries"]],[1,2,3,5,6])
        self.assertEqual([r["value"] for r in view["people"]],["USD 0.3","USD 4.75","USD 0.5","所选明细中未见"])
        self.assertIn("按原口径金额相同",view["people"][0]["note"])
        self.assertIn("快照减明细 USD -0.75",view["people"][1]["note"])
        self.assertIn("快照减明细 USD +2",view["people"][2]["note"])
        self.assertEqual(view["entries"][3]["credit"],True)
        self.assertEqual(view["checks"][0]["value"],"USD 5.55")
        self.assertIn("1 条用量或估算未计入",view["checks"][0]["note"])
        self.assertIn("原件行号 9",view["checks"][1]["note"])
        self.assertIn("其他来源 1 行",view["checks"][2]["note"])
        self.assertIn("本次计价行数变化 +1",view["checks"][2]["note"])
        self.assertNotIn("ledger",self.view())
        self.assertEqual(doc.read_bytes(),original)

    def test_no_comparison_without_snapshot_and_failed_or_inconsistent_source(self):
        body=ledger(charge(1,0),dict(charge(2,1,""),kind="hidden"))
        for doc in ({},dict(ledgerRows=0),dict(ledgerRows=1,byPersonCostUsd={"甲":1,"乙":2}),
                    dict(ledgerRows=2,byPersonCostUsd={"小林":1},refreshFailed=True)):
            self.put("cost",**doc)
            view=funding_view.handle(self.service,body)["ledger"]
            self.assertIn("尚无可对照",str(view["checks"]))
            self.assertIn("已隐藏署名",str(view["people"]))
            self.assertNotIn("快照减明细",str(view))
        self.host.workbench.legacy_source=None
        response=funding_view.handle(self.service,body)
        self.assertFalse(response["connected"])
        self.assertEqual(response["ledger"]["people"][0]["value"],"USD 0")
        self.assertFalse(self.view()["connected"])

    def test_minimized_request_rejects_private_fields_and_session_change(self):
        line=charge(1,4)
        body=ledger(line)
        for request in (dict(body,sha256="0"*64),dict(body,size=True),dict(body,extra=1),
                        dict(body,name="../cost-ledger.jsonl"),dict(body,data="not base64"),
                        ledger(line,line),ledger(*([line]*1025)),ledger(dict(line,line=2049)),
                        ledger(dict(line,model="private/path")),ledger(dict(line,who="private")),
                        ledger(dict(line,who="AKIAEXAMPLE")),ledger(dict(line,ts="/private")),
                        ledger(dict(line,channel="test")),ledger(dict(line,costUsd=True)),
                        ledger(dict(line,kind="hidden")),ledger(dict(line,note="private")),
                        ledger(dict(kind="excluded",line=1,costUsd=99))):
            with self.assertRaises(dialogue_store.Conflict) as caught:
                funding_view.handle(self.service,request)
            self.assertNotIn("private",str(caught.exception))
        previous=funding_view._statement
        def interrupt(*args):
            self.host.workbench.session="another-view"
            return previous(*args)
        with patch.object(funding_view,"_statement",side_effect=interrupt), self.assertRaises(dialogue_store.Conflict):
            funding_view.handle(self.service,body)

    def test_channel_terms_and_currency_reconciliation(self):
        monthly=dict(id="sub",label="订阅",billingType="subscription",currency="CNY",amount=3,
                     tokens=dict(total=250),perTokenRate=.012,isEstimate=True,rows=1)
        other=dict(label="按量",billingType="metered",currency="USD",amount=.25,rows=1,tokens=dict(total=150))
        rec=dict(ledgerCountedTotalTokens=400,amountLayerTotalTokens=400,diff=0,
                 sessionsLiveTotalTokens=90,sessionsVsLedgerDiff=-310)
        account=dict(schema="amount-account/v1",isEstimate=True,channels=[monthly,other],reconciliation=rec,
                     totalsByCurrencyComputedOnly=dict(CNY=3,USD=.125))
        rows=funding_view._amounts(account)
        self.assertIn("每词元 CNY 0.012",rows[0]["note"])
        self.assertEqual([r["value"] for r in rows],["CNY 3","USD 0.25","CNY 3","USD +0.125","0 词元","-310 词元"])
        for bad in (dict(perTokenRate=.01),dict(isEstimate=False),dict(amountStatus="待填实付月费"),
                    dict(tokens=dict(total=True)),dict(missingConfig=["monthlyFee"])):
            invalid=funding_view._amounts(dict(account,channels=[dict(monthly,**bad),other]))
            self.assertNotIn("CNY 3",str(invalid))
            self.assertIn("USD +0.125",str(invalid))
        self.assertIn("差额待核对",str(funding_view._amounts(dict(account,reconciliation=dict(rec,diff=1)))))

    def test_token_checks_recompute_the_amount_layer_and_cross_check_original_usage(self):
        channel=dict(label="订阅",billingType="subscription",currency="CNY",amount=1,tokens=dict(total=40))
        rec=dict(ledgerCountedTotalTokens=50,amountLayerTotalTokens=50,diff=0,
                 sessionsLiveTotalTokens=5,sessionsVsLedgerDiff=-45)
        amount=dict(schema="amount-account/v1",channels=[channel],reconciliation=rec,
                    unmatched=dict(rows=1,tokens=dict(total=10)))
        tokens=dict(schema="token-account/v1",totals=dict(total=50))
        def values(a=amount,t=tokens):
            self.put("cost",amountAccount=a,tokenAccount=t)
            return [r["value"] for r in self.view()["cost"]["groups"][-1]["rows"][-2:]]
        self.assertEqual(values(),["0 词元","-45 词元"])
        for units in [True,None,39]:
            bad=dict(amount,channels=[dict(channel,tokens=dict(total=units))])
            self.assertEqual(values(a=bad),["差额待核对","-45 词元"])
        self.assertEqual(values(t=dict(tokens,totals=dict(total=51))),["差额待核对"]*2)

    def test_legacy_labels_cannot_leak_private_names_from_adjacent_reports(self):
        self.put("cost",byPersonCostUsd={"签名测试":2},ledgerRows=1,
                 activity=dict(byPerson={"成员 AKIAEXAMPLE":dict(messages=1)}),
                 amountAccount=dict(schema="amount-account/v1",channels=[
                     dict(label="private-example",currency="USD",billingType="metered",amount=.25)]),
                 tokenAccount=dict(schema="token-account/v1",totals=dict(total=2),countedRows=1,
                     byWhoModel=[dict(who="12345678",model="会话标识",rows=1,total=2)]))
        data=str(self.view()["cost"]["groups"])
        for text in ("签名测试","AKIAEXAMPLE","private-example","12345678","会话标识"):
            self.assertNotIn(text,data)
        self.assertIn("USD 0.25",data)
        self.assertIn("USD 2",data)
