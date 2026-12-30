"""Synthetic OpenAI Costs, Anthropic cost_report and Analytics Cost pages. No live API."""
from contextlib import chdir, redirect_stderr, redirect_stdout
import csv
from datetime import date, timedelta
from hashlib import sha256
from io import BytesIO, StringIO
import json
import os
from pathlib import Path
import ssl
from tempfile import TemporaryDirectory
from unittest import TestCase, main
from unittest.mock import Mock, patch
from urllib.parse import parse_qs, urlsplit

if __package__:
    from . import zhan_cost_receipt as costs
else:
    import zhan_cost_receipt as costs

DAY = 86400
START = 1797465600  # 2026-12-17 00:00:00 UTC
ORG = "org-PRIVATE"
CLAUDE_ORG = "12345678-abcd-5678-1234-567812345678"
WORKSPACE = "wrkspc_01PRIVATE"
MARKER = "simulated-input-PRIVATE"
USER = dict(type="user_actor",user_id="user_01PRIVATE",deleted=False,name="PRIVATE",email_address="PRIVATE@example.invalid")
SERVICE = dict(type="service_account_actor",service_account_id="svac_01PRIVATE")
KEY = dict(type="api_actor",api_key_id="apikey_01PRIVATE")
FEDERATED = dict(type="federated_actor",provider=dict(type="gcp",project_number="PRIVATE"),subject="user:PRIVATE")


def result(project="proj_PRIVATE",value=0,currency="usd",**fields):
    return dict(object="organization.costs.result",project_id=project,amount=dict(value=value,currency=currency),**fields)


def bucket(day,*rows):
    return dict(object="bucket",start_time=START+day*DAY,end_time=START+(day+1)*DAY,results=list(rows))


def page(*buckets,next_page=None):
    return dict(object="page",data=list(buckets),has_more=next_page is not None,next_page=next_page)


def cost(cents="123.78912",workspace=WORKSPACE,**fields):
    return dict(amount=cents,currency="USD",workspace_id=workspace,**fields)


def daily(day,*rows):
    start = date(2026,12,17)+timedelta(days=day)
    return dict(starting_at=f"{start}T00:00:00Z",ending_at=f"{start+timedelta(days=1)}T00:00:00Z",results=list(rows))


def report(*days,next_page=None):
    return dict(data=list(days),has_more=next_page is not None,next_page=next_page)


def actor_cost(day=0,actor=USER,amount="100.000000"):
    row = daily(day)
    del row["results"]
    return dict(row,group=dict(actor=actor),cost=dict(amount=amount,list_amount="50000.000000",currency="USD",requests=1))


def analytics(*items,next_page=None,refresh="2026-12-21T01:00:00Z"):
    return dict(report(*items,next_page=next_page),data_refreshed_at=refresh)


def encode(data):
    return json.dumps(data,ensure_ascii=False,separators=(",",":")).encode()


def connection(doc=None,*,status=200,headers=None):
    raw = encode(doc) if doc else b"PRIVATE"
    reply = Mock(status=status,getheader=lambda key,default:(headers or {}).get(key,default))
    reply.read1.side_effect = BytesIO(raw).read1
    return Mock(getresponse=Mock(return_value=reply))


class Terminal(StringIO):
    def isatty(self):
        return True


class CostReceipt(TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.target = self.root/"export"
        self.base = ["--organization",ORG,"--start","2026-12-17","--end","2026-12-19","--output",str(self.target)]
        self.net = self.enterContext(patch.object(costs.http.client,"HTTPSConnection",side_effect=AssertionError("offline")))
        self.prompt = self.enterContext(patch.object(costs.getpass,"getpass",side_effect=AssertionError("no credentials")))
        self.first = page(bucket(0,result(value=12)),next_page="PRIVATE+/=&?")
        self.last = page(bucket(1,result(value=-2)))

    def run_tool(self,argv,expected=2):
        text = Terminal()
        with redirect_stderr(text),redirect_stdout(text):
            self.assertEqual(costs.main(argv),expected,text.getvalue())
        self.assertNotIn("PRIVATE",text.getvalue())
        self.assertNotIn(str(self.root),text.getvalue())
        return text.getvalue()

    def offline(self,*docs,expected=2):
        paths = []
        for index,doc in enumerate(docs):
            path = self.root/f"PRIVATE-{index}.json"
            path.write_bytes(doc if type(doc) is bytes else encode(doc))
            paths.append(str(path))
        saved = [Path(p).read_bytes() for p in paths]
        out = self.run_tool([*self.base,"--input",*paths],expected)
        self.assertEqual(saved,[Path(p).read_bytes() for p in paths])
        self.net.assert_not_called()
        self.prompt.assert_not_called()
        if expected:
            self.assertFalse(self.target.exists())
        return out

    def contents(self,provider="OpenAI",source=None):
        self.assertEqual({p.name for p in self.target.iterdir()},{"charges.csv","receipt.json"})
        for path in (self.target,*self.target.iterdir()):
            self.assertFalse(path.stat().st_mode&0o077)
        raw = (self.target/"charges.csv").read_bytes()
        text = (self.target/"receipt.json").read_text()
        self.assertNotIn("PRIVATE",text+raw.decode())
        bill = list(csv.DictReader(StringIO(raw.decode())))
        receipt = json.loads(text)
        self.assertEqual(receipt["csvSha256"],sha256(raw).hexdigest())
        self.assertEqual(receipt["source"],source or provider.lower()+"-organization-costs/v1")
        analytics_source = source=="anthropic-analytics-costs/v1"
        self.assertEqual(tuple(bill[0]),costs.COLUMNS+(("x_ZhanActorType",) if analytics_source else ()))
        field = "actorTag" if analytics_source else "workspaceTag" if provider=="Anthropic" else "projectTag"
        self.assertTrue(all(r["ProviderName"]==r["InvoiceIssuerName"]==provider and r["x_ZhanSource"]==receipt["source"]
                            and r["BillingAccountId"]==receipt["organizationTag"] for r in bill))
        for row,line in zip(bill,receipt["lines"],strict=True):
            self.assertEqual([int(row[k]) for k in ("x_ZhanPage","x_ZhanBucket","x_ZhanRow")],
                             [line["page"],line["bucket"],line["result"]])
            self.assertEqual((row["BilledCost"],row["BillingCurrency"],row["SubAccountId"]),
                             (line["amount"],line["currency"],line[field] or ""))
            if analytics_source:
                self.assertEqual(row["x_ZhanActorType"],line["actorType"])
        return receipt,bill

    def simulated(self,*connections):
        self.enterContext(patch.object(costs.sys,"stdin",Terminal()))
        self.prompt.side_effect = None
        self.prompt.return_value = MARKER
        self.net.side_effect = connections
        return self.run_tool([*self.base,"--read-once"],0 if all(
            conn.getresponse.return_value.status==200 for conn in connections) else 2)

    def test_offline_multicurrency_exact_decimal_and_physical_coordinates(self):
        first = page(bucket(0,result(value=11),result("proj_PRIVATE2",7,"cny"),
                            result(None,1),result("shared",0)),next_page="PRIVATE")
        last = page(bucket(1,result(value=12),result("",0)))
        left = b"9007199254740993.000000000000000000000000000001"
        a = encode(first).replace(b'"value":11',b'"value":'+left)
        b = encode(last).replace(b'"value":12',b'"value":-9007199254740993')
        output = self.offline(a,b,expected=0)
        self.assertIn("不能证明付款",output)
        receipt,rows = self.contents()
        self.assertEqual(receipt["mode"],"offline")
        self.assertEqual(receipt["organizationEvidence"],"declared")
        self.assertEqual(receipt["totals"],{"USD":"1.000000000000000000000000000001","CNY":"7"})
        self.assertEqual([p["sha256"] for p in receipt["pages"]],[sha256(p).hexdigest() for p in (a,b)])
        self.assertEqual([r["csvLine"] for r in receipt["lines"]],list(range(2,8)))
        self.assertEqual(rows[0]["BilledCost"],left.decode())
        self.assertEqual(rows[0]["BillingPeriodEnd"],"2026-12-19T00:00:00Z")
        self.assertEqual(rows[4]["ChargePeriodStart"],"2026-12-18T00:00:00Z")
        self.assertEqual(rows[0]["SubAccountId"],rows[4]["SubAccountId"])
        self.assertNotEqual(rows[0]["SubAccountId"],rows[1]["SubAccountId"])
        self.assertTrue(all(not rows[i]["SubAccountId"] for i in (2,3,5)))

    def test_public_total_example_ignores_list_price_and_does_not_guess_project(self):
        # Fields in the OpenAI Costs reference's total-cost response.
        sample = result(None,.054,list_amount={"value":.06,"currency":"usd"},line_item=None,
                        model=None,token_type=None,completion_window=None,api_key_id=None,quantity=None,quantity_unit=None)
        self.base[5] = "2026-12-18"
        self.offline(page(bucket(0,sample)),expected=0)
        receipt,rows = self.contents()
        self.assertEqual(receipt["totals"],{"USD":"0.054"})
        self.assertEqual(rows[0]["SubAccountId"],"")
        self.assertNotIn("InvoiceId",rows[0])

    def test_stable_project_tag_is_organization_scoped(self):
        tags = []
        for index,org in enumerate((ORG,ORG,"org-OTHER")):
            self.target = self.root/f"group-{index}"
            self.base[1],self.base[-1] = org,str(self.target)
            self.offline(self.first,self.last,expected=0)
            receipt,rows = self.contents()
            tags.append((receipt["organizationTag"],rows[0]["SubAccountId"]))
            self.assertNotIn(org,json.dumps(receipt))
        self.assertEqual(tags[0],tags[1])
        self.assertTrue(all(a!=b for a,b in zip(tags[1],tags[2])))

    def test_no_default_or_argument_credential_and_no_implicit_online_fallback(self):
        for argv in ([],self.base,[*self.base,"--read"],[*self.base,"--api-key","PRIVATE"],
                     [*self.base,"--read-once","--input","PRIVATE.json"],
                     [*self.base,"--read-once","--read-once"],
                     [*self.base,"--read-once","--organization","org-OTHER"],
                     [*self.base,"--read-once","--url","PRIVATE"]):
            self.run_tool(argv)
        with patch.object(costs.sys,"stdin",StringIO(MARKER)):
            self.run_tool([*self.base,"--read-once"])
        self.assertFalse(self.target.exists())
        self.prompt.assert_not_called()
        self.net.assert_not_called()

    def test_installed_output_stays_outside_the_kit_before_prompt_or_query(self):
        kit = self.root/"zhan-project"
        tools = kit/"tools"
        tools.mkdir(parents=True)
        with patch.object(costs,"__file__",str(tools/"zhan_cost_receipt.py")),chdir(kit):
            for path in ("new-folder",str(tools/"new-folder")):
                command = ["--organization",*self.base[2:-1],path,"--read-once"]
                self.assertIn("安装包外",self.run_tool(command))
            self.assertEqual(list(kit.rglob("*")),[tools])
            self.offline(self.first,self.last,expected=0)
            self.contents()

    def test_invalid_org_dates_or_occupied_output_rejected_before_prompt(self):
        for index,bad in ((1,"PRIVATE"),(1,"org-PRIVATE\nHeader:other"),(3,"2026-02-29"),(3,"20261217"),
                          (3,"2025-01-01"),(5,"2026-12-17"),(5,"9999-01-01")):
            args = self.base.copy()
            args[index] = bad
            self.run_tool([*args,"--read-once"])
        self.target.mkdir()
        saved = self.target/"charges.csv"
        saved.write_text("original")
        self.run_tool([*self.base,"--read-once"])
        self.assertEqual(saved.read_text(),"original")
        self.prompt.assert_not_called()
        self.net.assert_not_called()

    def test_missing_or_overlapping_days_extra_pages_incomplete_cursor_and_wrong_source(self):
        cases = [(self.first,), (self.last,self.first), (self.first,self.first), (self.first,self.last,self.last),
                 (page(bucket(0,result())),), (dict(self.first,has_more=False),self.last),
                 (dict(self.first,next_page=None),self.last), (dict(self.first,has_more=1),self.last),
                 (dict(self.first,next_page="PRIVATE\n"),self.last), (page(bucket(0),bucket(1)),),
                 (page(bucket(0,result()),bucket(2,result())),),
                 (page(dict(bucket(0,result()),start_time=START+1),bucket(1,result())),),
                 (page(dict(bucket(0,result()),end_time=START+2*DAY)),),
                 (dict(self.first,organization_id="org-wrong"),self.last),
                 (dict(self.first,success=False),self.last),(dict(self.first,status="error"),self.last),
                 (dict(self.first,error="PRIVATE"),self.last), (dict(self.first,object="list"),self.last)]
        for n,docs in enumerate(cases):
            with self.subTest(case=n):
                self.offline(*docs)

    def test_duplicate_project_or_mixed_non_project_grouping_is_rejected(self):
        for row in (dict(result(),object="organization.usage.completions.result"),result(api_key_id="PRIVATE"),
                    result(user_id="PRIVATE"),result(line_item="PRIVATE"),result(completion_window="2h"),
                    result(model_family="PRIVATE"),result(organization_id="org-wrong"),result("=PRIVATE"),
                    result("PRIVATE\ntext"),dict(result(),error="PRIVATE")):
            self.offline(page(bucket(0,row),bucket(1,result())))
        self.offline(page(bucket(0,result(),result()),bucket(1,result())))

    def test_invalid_values_rejected_instead_of_rounding_or_defaulting_to_zero(self):
        raw = encode(self.first)
        for token in (b"1E-31",b"1E24",b"1E1000000",b"1E-1000000",b"NaN",b"-Infinity",b"true",b"null",
                      b'"12.3"',b'12,"value":0'):
            self.offline(raw.replace(b'"value":12',b'"value":'+token),self.last)
        for amount in (None,[],{},dict(currency="usd"),dict(value=1),dict(value=1,currency="QQQ"),
                       dict(value=1,currency="US D"),dict(value=1,currency="uSd")):
            self.offline(page(bucket(0,dict(result(),amount=amount)),bucket(1,result())))
        self.offline(b"\xff",self.last)

    def test_row_limit_byte_limit_and_symlinks(self):
        self.offline(page(bucket(0,*([result(None)]*10001)),bucket(1)))
        with patch.object(costs,"MAX_BYTES",len(encode(self.first))+1):
            self.offline(self.first,self.last)
        link = self.root/"link.json"
        link.symlink_to(self.root/"PRIVATE-0.json")
        self.run_tool([*self.base,"--input",str(link)])
        self.assertFalse(self.target.exists())
        self.net.assert_not_called()

    def test_interrupted_write_cannot_publish_a_truncated_csv(self):
        with patch.object(costs.os,"fsync",side_effect=[None,OSError("PRIVATE")]):
            self.run_tool([*self.base,"--input",*self._source_files()])
        self.assertFalse((self.target/"charges.csv").exists())

    def _source_files(self):
        paths = []
        for i,doc in enumerate((self.first,self.last)):
            f = self.root/f"input-{i}.json"
            f.write_bytes(encode(doc))
            paths.append(str(f))
        return paths

    def test_online_shape_simulated_fixed_get_once_per_page_escaped_cursor_and_no_key_in_output(self):
        conns = [connection(self.first),connection(self.last)]
        self.simulated(*conns)
        self.prompt.assert_called_once()
        self.assertEqual(self.net.call_count,2)
        for i,conn in enumerate(conns):
            made = self.net.call_args_list[i]
            self.assertEqual(made.args,("api.openai.com",443))
            self.assertIs(made.kwargs["context"].check_hostname,True)
            self.assertEqual(made.kwargs["context"].verify_mode,ssl.CERT_REQUIRED)
            self.assertLessEqual(made.kwargs["timeout"],10)
            conn.request.assert_called_once()
            req = conn.request.call_args
            method,path = req.args
            self.assertEqual((method,urlsplit(path).path),("GET","/v1/organization/costs"))
            query = dict(start_time=[str(START)],end_time=[str(START+2*DAY)],bucket_width=["1d"],
                         group_by=["project_id"],limit=["2"])
            if i:
                query["page"] = [self.first["next_page"]]
            self.assertEqual(parse_qs(urlsplit(path).query),query)
            self.assertEqual(req.kwargs,dict(headers={"Authorization":"Bearer "+MARKER,
                       "OpenAI-Organization":ORG,"Accept":"application/json"}))
            conn.close.assert_called_once()
        receipt,_ = self.contents()
        self.assertEqual(receipt["mode"],"api")
        self.assertEqual(receipt["totals"],{"USD":"10"})

    def test_refusal_timeout_or_redirect_never_retries_and_never_publishes_partial_amounts(self):
        self.enterContext(patch.object(costs.sys,"stdin",Terminal()))
        self.prompt.side_effect = None
        self.prompt.return_value = MARKER
        for fail in [connection(status=n) for n in (301,302,307,401,403,429,502)]+[
                connection(self.last,headers={"OpenAI-Organization":"org-wrong"}),
                connection(self.last,headers={"Content-Length":"100000"}),
                TimeoutError("PRIVATE")]:
            self.net.reset_mock()
            self.net.side_effect = [connection(self.first),fail]
            self.run_tool([*self.base,"--read-once"])
            self.assertEqual(self.net.call_count,2)
            self.assertFalse(self.target.exists())

    def test_hidden_prompt_failure_never_falls_back_to_stdin_or_environment(self):
        self.enterContext(patch.object(costs.sys,"stdin",Terminal()))
        for reason in (costs.getpass.GetPassWarning("PRIVATE"),EOFError(),KeyboardInterrupt()):
            self.prompt.side_effect = reason
            self.run_tool([*self.base,"--read-once"])
        self.net.assert_not_called()
        self.assertFalse(self.target.exists())

    def test_locate_hidden_project_ids_and_organization_without_network_or_writes(self):
        self.enterContext(patch.object(costs.sys,"stdin",Terminal()))
        self.prompt.side_effect = [ORG]
        args = [*self.base[:1],*self.base[2:],"--input",*self._source_files()]
        self.run_tool(args,0)
        self.prompt.assert_called_once()
        self.assertIn("组织 ID",self.prompt.call_args.args[0])
        files = {p.name:p.read_bytes() for p in self.target.iterdir()}
        lookup = ["--locate-project",str(self.target/"receipt.json")]
        for value,expected,text in (("proj_PRIVATE",0,"2、3"),("proj_absent",0,"未找到"),
                                     ("shared",2,"不自动归属"),("",2,"不自动归属")):
            self.prompt.reset_mock()
            self.prompt.side_effect = [ORG,value]
            found = self.run_tool(lookup,expected)
            self.assertIn(text,found)
            self.assertEqual(self.prompt.call_count,2)
        self.prompt.side_effect = ["org-OTHER"]
        self.assertNotIn("2、3",self.run_tool(lookup))
        self.assertEqual(files,{p.name:p.read_bytes() for p in self.target.iterdir()})
        self.net.assert_not_called()

    def test_locate_rejects_extra_arguments_mismatched_csv_or_forged_row_before_prompt(self):
        self.offline(self.first,self.last,expected=0)
        self.enterContext(patch.object(costs.sys,"stdin",Terminal()))
        receipt = self.target/"receipt.json"
        csv_path = self.target/"charges.csv"
        lookup = ["--locate-project",str(receipt)]
        for extra in (["--read-once"],["--organization",ORG],["--input","PRIVATE.json"],["proj_PRIVATE"]):
            self.run_tool([*lookup,*extra])
        original = json.loads(receipt.read_bytes())
        altered = dict(original,lines=list(reversed(original["lines"])))
        receipt.write_bytes(encode(altered))
        self.run_tool(lookup)
        receipt.write_bytes(encode(original))
        csv_path.write_bytes(csv_path.read_bytes()+b"PRIVATE")
        self.run_tool(lookup)
        self.prompt.assert_not_called()
        self.net.assert_not_called()

    def anthropic(self):
        self.base[1] = CLAUDE_ORG
        self.base.extend(["--provider","anthropic"])

    def test_anthropic_fractional_cents_empty_day_unassigned_rows_and_original_page_binding(self):
        self.anthropic()
        self.base[5] = "2026-12-20"
        first = report(daily(0,cost(description=None,context_window=None,cost_type=None,inference_geo=None,
                                    model=None,service_tier=None,speed=None,token_type=None),
                             cost("50.00",None)),daily(1),next_page="page_PRIVATE=")
        last = report(dict(daily(2,cost("276.21088"),cost("0.0000000000000000000000000001",None)),
                           starting_at="2026-12-19T00:00:00.000+00:00"))
        raw = [encode(first)+b"\n",encode(last)]
        out = self.offline(*raw,expected=0)
        self.assertIn("美分",out)
        self.assertIn("最近一天可能不完整",out)
        receipt,rows = self.contents("Anthropic")
        self.assertEqual((receipt["mode"],receipt["organizationEvidence"]),("offline","declared"))
        self.assertNotIn(CLAUDE_ORG,json.dumps(receipt))
        self.assertEqual(receipt["totals"],{"USD":"4.500000000000000000000000000001"})
        self.assertEqual(receipt["pages"],[dict(page=i,sha256=sha256(p).hexdigest(),buckets=3-i)
                                           for i,p in enumerate(raw,1)])
        self.assertEqual([r["amountCents"] for r in receipt["lines"]],
                         ["123.78912","50.00","276.21088","0.0000000000000000000000000001"])
        self.assertEqual([r["BilledCost"] for r in rows],["1.2378912","0.5","2.7621088","0.000000000000000000000000000001"])
        self.assertEqual([r["csvLine"] for r in receipt["lines"]],[2,3,4,5])
        self.assertEqual(rows[2]["ChargePeriodStart"],"2026-12-19T00:00:00Z")
        self.assertRegex(rows[0]["SubAccountId"],r"^workspace-[0-9a-f]{24}$")
        self.assertEqual(rows[0]["SubAccountId"],rows[2]["SubAccountId"])
        self.assertEqual(rows[1]["SubAccountId"],"")
        self.assertEqual(rows[3]["SubAccountId"],"")
        self.assertTrue(all("projectTag" not in r for r in receipt["lines"]))

    def test_anthropic_rejects_other_units_sources_dimensions_and_repeated_workspace(self):
        self.anthropic()
        for value in (1,True,None,{},[],".5","1e2","+123","12.3 ","NaN","1_000","9"*27,
                      "0.00000000000000000000000000001"):
            with self.subTest(cents=value):
                self.offline(report(daily(0,cost(value)),daily(1)))
        for bad in (dict(cost(),currency="usd"),dict(cost(),currency="EUR"),dict(cost(),currency=None),
                    {"amount":"20","currency":"USD"},cost(workspace=""),cost(workspace="shared"),
                    cost(workspace="wrkspc_PRIVATE\n"),cost(workspace="proj_PRIVATE"),cost(api_key_id="PRIVATE"),
                    cost(organization_id="org_PRIVATE"),cost(description="PRIVATE"),cost(model="PRIVATE"),
                    cost(cost_type="tokens"),cost(error="PRIVATE"),cost(list_amount="100"),result()):
            with self.subTest(bad=bad):
                self.offline(report(daily(0,bad),daily(1)))
        for workspace in (WORKSPACE,None):
            self.offline(report(daily(0,cost("1",workspace),cost("2",workspace)),daily(1)))
        raw = encode(report(daily(0,cost()),daily(1)))
        self.offline(raw.replace(b'"amount":',b'"amount":"25","amount":'))

    def test_anthropic_requires_complete_ordered_utc_days_and_all_original_pages(self):
        self.anthropic()
        one,two = daily(0,cost()),daily(1,cost())
        first,last = report(one,next_page="page_PRIVATE"),report(two)
        cases = [(first,),(last,),(last,first),(first,first),(first,last,last),(first,self.last),
                 (report(one,two,next_page="page_PRIVATE"),),(dict(first,has_more=False),last),
                 (dict(first,next_page=None),last),(dict(first,has_more=1),last),
                 (first,dict(last,next_page="page_PRIVATE")),(report(one),last),(report(one,daily(2,cost())),),
                 (report(daily(0),daily(1)),),(dict(first,error="PRIVATE"),last),
                 (dict(first,organization_id="wrong"),last),(dict(first,data_refreshed_at="PRIVATE"),last),
                 (dict(data=[one,two],has_more=False),),(report(dict(one,ending_at=two["ending_at"])),)]
        for index,docs in enumerate(cases):
            with self.subTest(case=index):
                self.offline(*docs)
        for stamp in ("2026-12-17T01:00:00Z","2026-12-17T00:00:00.0000001Z","2026-12-17",
                      "2026-12-17T00:00:00+08:00",START,None):
            self.offline(report(dict(one,starting_at=stamp),two))
        self.base[5] = "2026-12-20"
        self.offline(first,report(two,next_page=first["next_page"]),report(daily(2,cost())))

    def test_anthropic_limit_counts_empty_days_and_repeated_file_is_not_a_second_page(self):
        self.anthropic()
        self.base[1],self.base[3] = "org_PRIVATE","2026-11-17"
        days = [daily(i) for i in range(-30,2)]
        days[0] = daily(-30,cost("100"))
        self.offline(report(*days))
        first = report(*days[:31],next_page="page_PRIVATE")
        path = self.root/"page1.json"
        path.write_bytes(encode(first))
        self.run_tool([*self.base,"--input",str(path),str(path)])
        self.assertFalse(self.target.exists())
        self.offline(first,report(days[31]),expected=0)
        receipt,rows = self.contents("Anthropic")
        self.assertEqual([p["buckets"] for p in receipt["pages"]],[31,1])
        self.assertEqual([r["BilledCost"] for r in rows],["1"])

    def test_anthropic_is_explicitly_offline_even_on_invalid_options_or_files(self):
        self.offline(report(daily(0,cost()),daily(1,cost())))
        self.anthropic()
        self.offline(self.first,self.last)
        for extra in (["--read-once"],["--provider","openai","--read-once"],["--locate-workspace","PRIVATE"],
                      ["--provider","anthropic","--input","PRIVATE.json"]):
            self.run_tool([*self.base,*extra])
        self.run_tool(["--provider","anthropic","--organization",*self.base[2:-2],"--read-once"])
        self.base[1] = ORG
        self.offline(report(daily(0,cost()),daily(1,cost())))
        self.prompt.assert_not_called()
        self.net.assert_not_called()

    def test_anthropic_locate_workspace_checks_source_org_and_unit_before_showing_rows(self):
        self.anthropic()
        self.offline(report(daily(0,cost(),cost("10",None)),daily(1,cost())),expected=0)
        self.enterContext(patch.object(costs.sys,"stdin",Terminal()))
        path = self.target/"receipt.json"
        lookup = ["--locate-workspace",str(path)]
        self.run_tool(["--locate-project",str(path)])
        self.run_tool([*lookup,"--read-once"])
        self.run_tool([*lookup,"--provider","anthropic"])
        original = path.read_bytes()
        forged = json.loads(original)
        forged["lines"][0]["amountCents"] = "1.2378912"
        path.write_bytes(encode(forged))
        self.run_tool(lookup)
        self.prompt.assert_not_called()
        path.write_bytes(original)
        self.prompt.side_effect = ["org_OTHER"]
        self.assertNotIn("2、4",self.run_tool(lookup))
        for value,expected,message in ((WORKSPACE,0,"2、4"),("wrkspc_other",0,"未找到"),("",2,"不自动归属")):
            self.prompt.side_effect = [CLAUDE_ORG.upper(),value]
            self.assertIn(message,self.run_tool(lookup,expected))
        self.assertEqual(path.read_bytes(),original)
        self.net.assert_not_called()


    def analytics(self):
        self.base[1] = CLAUDE_ORG
        self.base.extend(["--provider","anthropic-analytics"])

    def test_analytics_page_split_within_day_multiple_hidden_actors_and_absent_day(self):
        self.analytics()
        self.base[5] = "2026-12-20"
        first = actor_cost(amount="41280.000000")
        first["group"].update({k:None for k in costs._DIMENSIONS})
        other = actor_cost(actor=dict(USER,user_id="user_02PRIVATE"))  # same name and email, different user
        hidden = actor_cost(actor=None,amount="0.000001")
        removed = dict(USER,name=None,email_address=None,deleted=True)
        later = dict(actor_cost(2,removed,"270.000000"),starting_at="2026-12-19T00:00:00.000+00:00")
        raw = [encode(analytics(first,other,next_page="cursor_PRIVATE"))+b"\n",
               encode(analytics(hidden,hidden,later))]
        output = self.offline(*raw,expected=0)
        self.assertIn("2026-12-18",output)
        receipt,rows = self.contents("Anthropic","anthropic-analytics-costs/v1")
        self.assertEqual(receipt["organizationEvidence"],"declared")
        self.assertNotIn(CLAUDE_ORG,json.dumps(receipt))
        self.assertEqual(receipt["pages"],[dict(page=i,buckets=1,rows=i+1,sha256=sha256(p).hexdigest())
                                           for i,p in enumerate(raw,1)])
        self.assertIn("归属未明",output)
        self.assertIn("可见范围受限",receipt["note"])
        self.assertEqual(receipt["daysWithoutRows"],["2026-12-18"])
        self.assertEqual(receipt["totals"],{"USD":"416.50000002"})
        self.assertEqual([r["BilledCost"] for r in rows],["412.8","1","0.00000001","0.00000001","2.7"])
        self.assertEqual([r["x_ZhanActorType"] for r in rows],["user_actor"]*2+["unknown"]*2+["user_actor"])
        self.assertEqual([r["x_ZhanRow"] for r in rows],["1","2","1","2","3"])
        self.assertTrue(all(r["x_ZhanBucket"]=="1" for r in rows))
        tags = [r["SubAccountId"] for r in rows]
        self.assertRegex(tags[0],r"^actor-[a-f0-9]{24}$")
        self.assertNotEqual(tags[0],tags[1])
        self.assertEqual(tags[0],tags[4])
        self.assertEqual(tags[2:4],["",""])

    def test_analytics_locate_is_hidden_typed_scoped_and_read_only(self):
        self.analytics()
        self.offline(analytics(*(actor_cost(actor=a) for a in (USER,SERVICE,KEY,FEDERATED,None)),actor_cost(1)),expected=0)
        receipt,rows = self.contents("Anthropic","anthropic-analytics-costs/v1")
        self.assertEqual([r["x_ZhanActorType"] for r in rows],
                         ["user_actor","service_account_actor","api_actor","federated_actor","unknown","user_actor"])
        self.assertEqual(len({r["SubAccountId"] for r in rows}),4)
        self.assertEqual([r["SubAccountId"] for r in rows[3:5]],["",""])
        files = {p.name:p.read_bytes() for p in self.target.iterdir()}
        lookup = ["--locate-actor",str(self.target/"receipt.json")]
        self.enterContext(patch.object(costs.sys,"stdin",StringIO()))
        self.assertIn("私有终端",self.run_tool(lookup))
        self.prompt.assert_not_called()
        self.enterContext(patch.object(costs.sys,"stdin",Terminal()))
        self.prompt.side_effect = ["org_OTHER"]
        self.run_tool(lookup)
        self.prompt.assert_called_once()
        for value,status,text in ((USER["user_id"],0,"2、7"),(SERVICE["service_account_id"],0,"行号　3\n"),
                                  (KEY["api_key_id"],0,"行号　4\n"),("user_01private",0,"未找到"),
                                  ("",2,"不能定位"),("PRIVATE@example.invalid",2,"不能定位"),
                                  ("sk-PRIVATE",2,"不能定位"),("user_PRIVATE\n",2,"请核对")):
            self.prompt.reset_mock()
            self.prompt.side_effect = [CLAUDE_ORG.upper(),value]
            self.assertIn(text,self.run_tool(lookup,status))
            self.assertEqual(self.prompt.call_count,2)
        self.assertEqual(files,{p.name:p.read_bytes() for p in self.target.iterdir()})
        self.net.assert_not_called()

    def test_analytics_rejects_ambiguous_actor_or_extra_dimension(self):
        self.analytics()
        for actor in ("PRIVATE",{},dict(USER,type="unknown"),dict(USER,user_id=SERVICE["service_account_id"]),
                      dict(USER,user_id="user_PRIVATE\n"),dict(USER,deleted=0),dict(USER,name=[]),
                      dict(USER,api_key_id="PRIVATE"),dict(USER,email_address={}),dict(KEY,api_key_id="sk-PRIVATE"),
                      dict(SERVICE,service_account_id=""),dict(SERVICE,user_id=USER["user_id"]),
                      dict(FEDERATED,provider={"type":"aws"}),dict(FEDERATED,subject=[])):
            self.offline(analytics(actor_cost(actor=actor)))
        for group in ({},{"actor_type":"user_actor"},dict(actor=USER,actor_type="user_actor"),
                      dict(actor=USER,workspace_id=WORKSPACE),dict(actor=USER,tags={}),
                      dict(actor=USER,api_key_id=KEY["api_key_id"]),dict(actor=USER,unknown=None)):
            self.offline(analytics(dict(actor_cost(),group=group)))
        raw = encode(analytics(actor_cost()))
        self.offline(raw.replace(b'"actor":',b'"actor":null,"actor":'))

    def test_analytics_rejects_wrong_unit_currency_precision_and_component_rows(self):
        self.analytics()
        cost = actor_cost()["cost"]
        for key in ("amount","list_amount"):
            for value in (100,True,{},None,"","0","1.0","0.0000001","-1.000000","1e2","0.000000\n",
                          "１２.000000","9"*27+".000000"):
                self.offline(analytics(dict(actor_cost(),cost={**cost,key:value})))
        for wrong in (dict(cost,currency="usd"),dict(cost,currency="EUR"),dict(cost,requests=None),
                      dict(cost,requests=True),dict(cost,requests=0.5),dict(cost,requests=-1),
                      dict(cost,token_type="PRIVATE"),{k:v for k,v in cost.items() if k!="list_amount"}):
            self.offline(analytics(dict(actor_cost(),cost=wrong)))

    def test_analytics_rejects_stale_mixed_or_non_daily_ranges(self):
        self.analytics()
        for refresh in (None,"2026-12-18T23:59:59Z","2026-12-19","2026-12-20T00:00:00+08:00","9999-01-01T00:00:00Z"):
            self.offline(analytics(actor_cost(),refresh=refresh))
        self.offline(analytics(actor_cost(),next_page="PRIVATE"),
                     analytics(actor_cost(1),refresh="2026-12-21T02:00:00Z"))
        for bad in (actor_cost(-1),actor_cost(2),dict(actor_cost(),ending_at="2026-12-19T00:00:00Z"),
                    dict(actor_cost(),starting_at="2026-12-17T00:00:00.0000001Z"),
                    dict(actor_cost(),starting_at="2026-12-17T08:00:00+08:00"),
                    dict(actor_cost(),ending_at="2026-12-17T01:00:00Z")):
            self.offline(analytics(bad))
        for start,end in (("2025-12-31","2026-01-01"),("2026-11-17","2026-12-19")):
            self.base[3],self.base[5] = start,end
            self.assertIn("31 个",self.offline(analytics(actor_cost())))

    def test_analytics_pagination_and_global_actor_duplicates(self):
        self.analytics()
        first = analytics(actor_cost(),next_page="cursor_PRIVATE")
        last = analytics(actor_cost(1))
        same = actor_cost(actor=dict(USER,deleted=True,email_address=None))
        for pages in ((first,),(last,first),(first,last,last),(first,first,last),
                      (first,analytics(same)),(analytics(actor_cost(),same),),
                      (dict(first,has_more=False),last),(dict(first,has_more=1),last),
                      (dict(first,next_page=""),last),(first,dict(last,next_page="PRIVATE")),
                      (dict(first,data=[]),last),(analytics(*[actor_cost(actor=None)]*1001),),
                      (analytics(actor_cost(),actor_cost(actor=None,amount="110.000000")),),
                      (analytics(actor_cost(1),actor_cost(amount="110.000000")),)):
            self.offline(*pages)
        # Default order_by=amount ranks across days. Do not reorder its page coordinates.
        self.offline(analytics(actor_cost(1),actor_cost(amount="5.000000")),expected=0)
        _,rows = self.contents("Anthropic","anthropic-analytics-costs/v1")
        self.assertEqual(rows[0]["ChargePeriodStart"],"2026-12-18T00:00:00Z")

    def test_analytics_31_day_range_and_thousand_row_page_are_inclusive(self):
        self.analytics()
        self.base[3] = "2026-11-18"
        rows = [actor_cost(actor=dict(USER,user_id=f"user_{n}PRIVATE"),amount="0.000001") for n in range(1000)]
        self.offline(analytics(*rows,refresh="2026-12-19T00:00:00+00:00"),expected=0)
        receipt,bill = self.contents("Anthropic","anthropic-analytics-costs/v1")
        self.assertEqual(len(receipt["daysWithoutRows"]),30)
        self.assertEqual(receipt["totals"],{"USD":"0.00001"})
        self.assertEqual(len({r["SubAccountId"] for r in bill}),1000)

    def test_analytics_explicit_offline_only_and_private_source_without_links(self):
        doc = analytics(actor_cost())
        self.offline(doc)
        self.anthropic()
        self.offline(doc)
        self.base[-1] = "anthropic-analytics"
        for bad in (report(daily(0,cost())),self.first,dict(doc,error="PRIVATE"),dict(doc,organization_id="wrong")):
            self.offline(bad)
        self.run_tool([*self.base,"--read-once"])
        self.run_tool(["--organization",*self.base[2:],"--read-once"])
        self.run_tool([*self.base,"--provider","openai","--read-once"])
        source = self.root/"PRIVATE-0.json"
        source.write_bytes(encode(doc))
        self.root.chmod(0o755)
        self.assertIn("私有目录",self.run_tool([*self.base,"--input",str(source)]))
        self.root.chmod(0o700)
        (self.root/"copy.json").hardlink_to(source)
        self.assertIn("硬链接",self.run_tool([*self.base,"--input",str(source)]))
        self.assertFalse(self.target.exists())
        self.net.assert_not_called()
        self.prompt.assert_not_called()

    def test_analytics_locate_rechecks_type_totals_coordinates_and_units_before_prompt(self):
        self.analytics()
        self.offline(analytics(actor_cost()),expected=0)
        path = self.target/"receipt.json"
        lookup = ["--locate-actor",str(path)]
        self.enterContext(patch.object(costs.sys,"stdin",Terminal()))
        for option in ("--locate-project","--locate-workspace"):
            self.run_tool([option,str(path)])
        for options in (["--provider","anthropic-analytics"],["--organization",CLAUDE_ORG],["--read-once"]):
            self.run_tool([*lookup,*options])
        original = json.loads(path.read_bytes())
        line = original["lines"][0]
        for forged in (dict(original,totals={"USD":"100"}),dict(original,daysWithoutRows=[]),
                       dict(original,lines=[dict(line,actorType="service_account_actor")]),
                       dict(original,lines=[dict(line,amountCents="1.000000")]),
                       dict(original,pages=[dict(original["pages"][0],rows=2)])):
            path.write_bytes(encode(forged))
            self.run_tool(lookup)
        csv_path = self.target/"charges.csv"
        changed = csv_path.read_bytes().replace(b",1,1,1,user_actor",b",1,1,2,user_actor")
        csv_path.write_bytes(changed)
        path.write_bytes(encode(dict(original,csvSha256=sha256(changed).hexdigest(),lines=[dict(line,result=2)])))
        self.run_tool(lookup)
        self.prompt.assert_not_called()
        self.net.assert_not_called()


if __name__=="__main__":
    main()
