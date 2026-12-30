"""Meter parsing and native cost_ledger summary, without a model or user data."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

from . import orca_local_usage as usage
from .offline_assets import CODER_FINGERPRINT, FINGERPRINT, MODEL_NAMES


class LocalUsage(TestCase):
    def setUp(self):
        self.root=Path(self.enterContext(TemporaryDirectory()))
        self.path=self.root/"local-usage.jsonl"
        self.start=dict(invocation="task-v3-ff4439de9c01c4becca32a23-04e0d44c4d2b353dd7f24b002ac09b70ee2c336f7c40b385fd0e3d7cfd1b0232",
                        role="author",engine=CODER_FINGERPRINT,state="reserved",
                        request="9d3cd170e169207984116b22104eb2dcbb8692d6ec4fb736d541d732845453c4")
        self.last=dict(self.start,state="generated",counts=dict(prompt=217,completion=68,total=285),elapsedMs=44868,
                       outputDigest="0d3daed98e165ba2c739ea0399e511c5eae621f4a7ea217c4ee02c63ee41fed5")

    def write(self,*records):
        self.path.write_bytes(b"".join(json.dumps(row).encode()+b"\n" for row in records))
        self.path.chmod(0o600)

    def test_pair_requires_complete_unambiguous_immutable_local_records(self):
        self.write(self.start,self.last)
        self.assertEqual(usage._meter(self.path),{self.start["invocation"]:self.last})
        raw=self.path.read_bytes()
        for payload in (raw[:-1],raw*2,raw.splitlines(keepends=True)[0],raw+b"\n",raw[::-1]):
            self.path.write_bytes(payload)
            with self.assertRaises(ValueError):
                usage._meter(self.path)
        for field in (dict(role="review"),dict(invocation="../private"),dict(engine=FINGERPRINT),
                      dict(state="stopped"),dict(request="f"*64),dict(costUsd=3),dict(elapsedMs=False),
                      dict(counts=dict(prompt=4000,completion=5,total=4005)),
                      dict(counts=dict(prompt=217,completion=129,total=346)),
                      dict(counts=dict(prompt=217,completion=True,total=218)),
                      dict(counts=dict(prompt=217,completion=68,total=284))):
            self.write(self.start,dict(self.last,**field))
            with self.assertRaises(ValueError):
                usage._meter(self.path)

    def test_private_directories_links_and_duplicate_sources(self):
        self.write(self.start,self.last)
        link=self.root/"other"
        link.symlink_to(self.path)
        with self.assertRaises(ValueError):
            usage._meter(link)
        self.path.chmod(0o644)
        with self.assertRaises(ValueError):
            usage._meter(self.path)
        for roots in ([],[self.root,self.root],[link]):
            with self.assertRaises(ValueError):
                usage.projection(roots)

    def test_original_summary_combines_all_six_measured_invocations_without_charges(self):
        rows=[]
        for seat,engine,counts in (("hu.1",CODER_FINGERPRINT,[(217,68),(217,68),(488,68)]),
                                   ("menxia.1",FINGERPRINT,[(452,53),(531,105),(725,40)])):
            for prompt,answer in counts:
                rows.append(dict(kind="local-generation",countInTotals=True,who=seat,model=MODEL_NAMES[engine],
                                 tokens=dict(input=prompt,output=answer,total=prompt+answer)))
        summary=usage._summary(rows)
        self.assertEqual(set(summary),{"schema","countedRows","totals","byWhoModel"})
        self.assertEqual(summary["schema"],"token-account/v1")
        self.assertEqual(summary["countedRows"],6)
        self.assertEqual(summary["totals"],dict(input=2630,output=402,total=3032))
        self.assertEqual(summary["byWhoModel"],[
            dict(who="menxia.1",model=MODEL_NAMES[FINGERPRINT],rows=3,input=1708,output=198,total=1906),
            dict(who="hu.1",model=MODEL_NAMES[CODER_FINGERPRINT],rows=3,input=922,output=204,total=1126)])
        with self.assertRaises(ValueError):
            usage._summary([dict(rows[0],sourceCostUsd=1)])
