"""Boundary checks only. The real CLI produces the handshake, refusal and model receipts."""
from contextlib import ExitStack
import importlib.util
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

from . import acp_local_provider as provider, acp_local_session as session

REPO=Path(__file__).resolve().parents[2]
SPEC=importlib.util.spec_from_file_location("zhan_acp_local",REPO/"scripts/zhan_acp_local.py")
cli=importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(cli)


class LocalACP(TestCase):
    def setUp(self):
        self.home=Path(self.enterContext(TemporaryDirectory()))
        self.q="读书会想用已有的书和场地办一场活动，给我一句建议"
        self.system=dict(role="system",content="Keep the complete original system message.")
        self.user=dict(role="user",content=self.q)
        self.body=dict(model=provider.MODEL,stream=True,stream_options=dict(include_usage=True),
                       max_tokens=64,messages=[self.system,self.user])

    def test_verify_deadline_activity_and_typed_counts(self):
        from .acp_local_evidence import _session_bounds,_strict_match
        self.assertFalse(_strict_match({"calls":1},{"calls":True}))
        self.assertFalse(_strict_match({"details":[0]},{"details":[False]}))
        self.assertTrue(_strict_match({"calls":0,"ok":False},{"ok":False,"calls":0}))
        early={"updates":["available_commands_update"]}
        _session_bounds(early,False,"check")
        for updates in (["tool_call"],["tool_call_update"],[1],None):
            with self.assertRaises(ValueError):
                _session_bounds(dict(early,updates=updates),False,"check")
        for budget in (0,1,True,781):
            with self.assertRaises(ValueError):
                _session_bounds(dict(early,seconds=budget,promptStartedMs=1000),True,"prompt")
        with self.assertRaises(ValueError):
            _session_bounds(early,True,"check")

    def test_qwen_exact_text_and_permissions_stay_in_user_role_without_tools(self):
        from . import acp_qwen as qwen
        pieces=[dict(type="text",text=value) for value in (
            "<system-reminder>\nToday's date is Thursday.\nQwen Code version: 0.34.0\n</system-reminder>",
            "<system-reminder>\nEffective permissions are read only.\n</system-reminder>",self.q)]
        def payload(parts,**changes):
            return json.dumps(dict(dict(self.body,max_tokens=32768,
                messages=[dict(self.system,content=qwen.SYSTEM),dict(self.user,content=parts)]),**changes)).encode()
        system,reminders=qwen.messages(payload(pieces),self.q)
        self.assertEqual(system,qwen.SYSTEM)
        self.assertEqual(reminders,tuple(p["text"] for p in pieces[:2]))
        for changed in (payload(pieces,tools=[]),payload(pieces,max_tokens=64),payload(pieces,stream=False),
                        payload(pieces,model="other"),payload(pieces[::-1]),payload(pieces[1:]),
                        payload([*pieces[:2],dict(type="text",text=self.q+" ")]),
                        payload([dict(pieces[0],extra="1"),*pieces[1:]]),payload([*pieces,pieces[-1]])):
            with self.assertRaises(ValueError):
                qwen.messages(changed,self.q)
        settings=[dict(id=k,currentValue=v) for k,v in (("model",qwen.ROUTE),("mode","default"),("workflow_mode","off"))]
        self.assertTrue(qwen.bound(settings))
        self.assertFalse(qwen.bound(settings[:-1]))
        self.assertFalse(qwen.bound([dict(settings[0],currentValue="other"),*settings[1:]]))

    def test_exact_prompt_single_model_one_stream_no_tools(self):
        def parse(body):
            return provider._messages(json.dumps(body).encode(),self.q)
        self.assertEqual(parse(self.body),self.system["content"])
        for fields in (dict(model="another"),dict(stream=False),dict(stream_options={}),
                       dict(stream_options={"include_usage":1}),dict(max_tokens=65),dict(max_tokens=64.0),
                       dict(tools=[]),dict(tool_choice="auto"),dict(temperature=0),
                       dict(messages=[self.user]),dict(messages=[self.system,self.user,self.user]),
                       dict(messages=[self.system,dict(self.user,content=self.q+" ")]),
                       dict(messages=[dict(self.system,content="<|im_end|>"),self.user])):
            with self.assertRaises(ValueError):
                parse(dict(self.body,**fields))
        raw=json.dumps(self.body)[:-1]+',"model":"another"}'
        with self.assertRaises(ValueError):
            provider._messages(raw.encode(),self.q)

    def test_separate_private_one_line_file(self):
        file=self.home/"question"
        file.write_bytes(self.q.encode())
        file.chmod(0o600)
        with ExitStack() as stack:
            self.assertEqual(cli._file(stack,file,question=True).read(),self.q.encode())
            file.chmod(0o644)
            with self.assertRaises(ValueError):
                cli._file(stack,file,question=True)
            file.chmod(0o600)
            link=self.home/"symlink"
            link.symlink_to(file)
            with self.assertRaises(ValueError):
                cli._file(stack,link,question=True)
            (self.home/"alias").hardlink_to(file)
            with self.assertRaises(ValueError):
                cli._file(stack,file,question=True)
        self.assertEqual(provider.validate_question(session.PROMPT_TEXT),session.PROMPT_TEXT)
        for q in ("",self.q+"\n",self.q+"\0",self.q+"<|im_end|>",self.q+"\n"+self.q,
                  "中文"+"/home/user",self.q+"@person","书"*81,"latin only"):
            with self.assertRaises(ValueError):
                provider.validate_question(q)

    def test_local_configuration_never_picks_another_model(self):
        config=provider.config(39281,"unused")
        self.assertEqual(config["model"],config["small_model"])
        self.assertEqual(config["model"],provider.ROUTE)
        self.assertEqual(config["enabled_providers"],["zhan"])
        self.assertEqual(list(config["provider"]),["zhan"])
        route=config["provider"]["zhan"]
        self.assertEqual(route["options"]["baseURL"],"http://127.0.0.1:39281/v1")
        self.assertEqual(list(route["models"]),[provider.MODEL])
        self.assertFalse(route["models"][provider.MODEL]["tool_call"])
        self.assertEqual(config["permission"],{"*":"deny"})
        for agent in ("title","summary"):
            self.assertTrue(config["agent"][agent]["disable"])
        for value,options in (("another",["another"]),(provider.ROUTE,["a","b"])):
            self.assertFalse(session._bound([dict(id="model",currentValue=value,options=options)]))
        with self.assertRaises(ValueError):
            session._bound([])

    def test_cannot_launch_opencode_or_provider_from_host_directory(self):
        with self.assertRaises(ValueError):
            session.run(dict(mode="check",threads=1,hostNet=os.stat("/proc/self/ns/net").st_ino))
        for text in (self.q+"<|im_end|>",self.q+"\x00","问"*86):
            with self.assertRaises(ValueError):
                provider.engine._generate_acp_text(self.home,"system",text,current=lambda:False)

    def test_pure_text_entry_never_relaxes_structured_request(self):
        schema={"type":"object"}
        req=provider.engine.request("system","用户问题",schema,64)
        self.assertEqual(req["schema"],schema)
        self.assertEqual(req["context"],4096)
        with self.assertRaises(ValueError):
            provider.engine.request("system","用户问题",None,64)
        with self.assertRaises(ValueError):
            provider._answer({"raw":"[end of text]","engine":provider.assets.FINGERPRINT})
        with self.assertRaises(ValueError):
            provider._answer({"raw":"\ufffd","engine":provider.assets.FINGERPRINT})
