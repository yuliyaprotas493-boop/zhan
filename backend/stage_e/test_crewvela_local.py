"""Recheck an actual zero-budget refusal. Never start a CLI or model from a test."""
from copy import deepcopy
import json
import os
from unittest import TestCase

from . import crewvela_local as crew


class LocalCrew(TestCase):
    def setUp(self):
        # Deliberately non-private question from the isolated OpenCode 1.19.6 run.
        self.question="读书会想用已有的书和场地办一场活动，给我一句建议"
        result=dict(id="20261230-124348-2c788b",ts="2026-12-30T12:43:48+08:00",kind="ask",
                    member="opencode-free",member_zh="OpenCode免费",
                    funding="OpenCode 免费模型 (OPENCODE_FREE_MODEL 指定)",message=self.question,
                    ok=False,reply="[error] provider error",exit=1,duration_s=15.9,
                    error="[error] provider error",dispatchStarted=True,model="zhan/Qwen3-4B-Q4_K_M",
                    command="opencode-free <private arguments>",stderr_tail="")
        self.raw=json.dumps(result,ensure_ascii=False,indent=2).encode()
        self.log=json.dumps(result,ensure_ascii=False).encode()+b"\n"
        self.receipt=dict(mode="denied",agentSha256=crew.PIN,seconds=220,error="budget_denied",
                          elapsedMs=15950,calls=0,requests=1,
                          resultDigest="bc281a7eff13b642ca023467f0e7e7824f3bd53d869a45113ea9f0d36380ed3b",
                          journalDigest="fabbf92fd6c9560829cfa0dbc97bec0df1427c22e79672dfdc36ea5bed636b8d",
                          providerEvidence=dict(systemBytes=8849,bodyBytes=9207,
                              systemDigest="1d3d2de80d85483c4aee92e907c4b95cde5cd0076fd5bdd8ca5a96f429c4fb4a",
                              bodyDigest="ef6beb9b296a79af3f4706a28898f4ed7457d87e0ccc786b75f0bd99b1e48a45"))
        self.export=crew._projection(result,self.receipt)

    def test_denial_proves_one_request_without_authorizing_an_answer(self):
        row=crew.verify(self.receipt,self.export,self.raw,self.log,self.question)
        self.assertIs(row["ok"],False)
        self.assertEqual((row["local"]["calls"],row["local"]["requests"]),(0,1))
        self.assertIsNone(row["local"]["replyDigest"])
        self.assertIsNone(row["local"]["usage"])
        for text in (self.question,"[error]","免费模型","private arguments","20261230-124348-2c788b"):
            self.assertNotIn(text,str(row))

    def test_refuse_inconsistent_private_and_public_files(self):
        for fields in (dict(mode="prompt"),dict(groupRoute=crew.ROUTE),dict(calls=1),dict(requests=2),dict(calls=False),
                       dict(seconds=221),dict(resultDigest=""),dict(agentSha256="")):
            with self.assertRaises(ValueError):
                crew.verify(dict(self.receipt,**fields),self.export,self.raw,self.log)
        for raw,log,q in ((self.raw+b" ",self.log,None),(self.raw,self.log*2,None),
                          (self.raw,self.log,self.question+"。")):
            with self.assertRaises(ValueError):
                crew.verify(self.receipt,self.export,raw,log,q)
        for field,value in (("exit",True),("ok",0),("ok",True),("reply",self.question)):
            changed=deepcopy(self.export)
            changed["records"][0][field]=value
            with self.assertRaises(ValueError):
                crew.verify(self.receipt,changed,self.raw,self.log)

    def test_no_host_mode_or_cli_options_from_questions(self):
        with self.assertRaises(ValueError):
            crew.run(dict(hostNet=os.stat("/proc/self/ns/net").st_ino))
        self.assertEqual(crew._question(crew.PROBE),crew.PROBE)
        self.assertEqual(crew._question("问 一句",historical=True),"问 一句")
        for text in ("--模型","-问","中文\n二","中文@收件人","问"*81,"问 一句"):
            with self.assertRaises(ValueError):
                crew._question(text)

    def test_extra_cli_quotes_are_classified_without_keeping_content(self):
        from . import acp_local_provider as provider
        original="问 一句"
        body=dict(model=provider.MODEL,max_tokens=64,stream=True,stream_options=dict(include_usage=True),
                  messages=[dict(role="system",content="PRIVATE"),dict(role="user",content='"'+original+'"')])
        diagnostic={}
        with self.assertRaises(ValueError):
            provider._messages(json.dumps(body).encode(),original,evidence=diagnostic)
        self.assertEqual(diagnostic,{"rejectedAt":"quoted_question"})
