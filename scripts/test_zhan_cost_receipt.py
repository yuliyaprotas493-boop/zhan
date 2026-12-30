"""Synthetic Costs API pages and the published total-cost example. No live API."""
from contextlib import redirect_stderr, redirect_stdout
import csv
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
MARKER = "simulated-input-PRIVATE"


def result(project="proj_PRIVATE",value=0,currency="usd",**fields):
    return dict(object="organization.costs.result",project_id=project,amount=dict(value=value,currency=currency),**fields)


def bucket(day,*rows):
    return dict(object="bucket",start_time=START+day*DAY,end_time=START+(day+1)*DAY,results=list(rows))


def page(*buckets,next_page=None):
    return dict(object="page",data=list(buckets),has_more=next_page is not None,next_page=next_page)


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

    def contents(self):
        self.assertEqual({p.name for p in self.target.iterdir()},{"charges.csv","receipt.json"})
        for path in (self.target,*self.target.iterdir()):
            self.assertFalse(path.stat().st_mode&0o077)
        raw = (self.target/"charges.csv").read_bytes()
        text = (self.target/"receipt.json").read_text()
        self.assertNotIn("PRIVATE",text+raw.decode())
        bill = list(csv.DictReader(StringIO(raw.decode())))
        receipt = json.loads(text)
        self.assertEqual(receipt["csvSha256"],sha256(raw).hexdigest())
        self.assertEqual(receipt["source"],"openai-organization-costs/v1")
        self.assertTrue(all(r["ProviderName"]=="OpenAI" and r["x_ZhanSource"]==receipt["source"]
                            and r["BillingAccountId"]==receipt["organizationTag"] for r in bill))
        for row,line in zip(bill,receipt["lines"],strict=True):
            self.assertEqual([int(row[k]) for k in ("x_ZhanPage","x_ZhanBucket","x_ZhanRow")],
                             [line["page"],line["bucket"],line["result"]])
            self.assertEqual((row["BilledCost"],row["BillingCurrency"],row["SubAccountId"]),
                             (line["amount"],line["currency"],line["projectTag"] or ""))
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


if __name__=="__main__":
    main()
