"""Offline callbacks only. Real receivers, synthetic vendor events, private temp inbox."""
import json
from unittest.mock import patch
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"backend"))
from stage_e import approval_inbox as inbox
sys.path.insert(0,str(ROOT/"backend/collector"))
import hook_receiver as hook

# Both event formats can arrive for one OpenCode request. No real CLI or account.
_PLUGIN = """
import plugin from './backend/collector/console-approval-plugin.js'
import assert from 'node:assert/strict'
const seen=[]
const ctx={
  event:{async *subscribe(){
    for (const type of ['permission.asked','permission.v2.asked'])
      yield {type,data:{id:'synthetic-request',sessionID:'fixture',action:'synthetic-private'}}
    console.log("ready")
  }},
  permission:{reply:async reply=>{
    seen.push(reply)
    await new Promise(resolve=>setTimeout(resolve,1600))
  }}
}
const stop=await plugin.setup(ctx)
for(let i=0;i<300 && !seen.length;i++) await new Promise(r=>setTimeout(r,100))
await stop()
assert.deepEqual(seen,[{requestID:'synthetic-request',reply:'reject'}])
console.log("archived")
"""


# Deterministically interleave ticks, client replies and replays. Python writes
# actual decisions through the same V9 endpoint used in the realtime case above.
_RACES = """
import plugin from './backend/collector/console-approval-plugin.js'
import assert from 'node:assert/strict'
import {once} from 'node:events'
let tick
globalThis.setInterval=fn=>{tick=fn;return {}}
let stamp=Date.now()-30000
Date.now=()=>stamp
const seen=[]
const ask=id=>({type:"permission.asked",data:{id,sessionID:id.startsWith("unclear")?"ambiguous":"fixture",action:"synthetic-private"}})
const ctx={
  event:{async *subscribe(){
    stamp-=86400000
    yield ask("expired")
    stamp+=86400000
    for(const id of ["failure","native","mixed","invalid","tampered","unclear1","unclear2",
                      "negative","badHttp","null","empty","badMixed","badStatus","nullData","nested","zero","maybe","http","yes"]){
      stamp+=1000
      yield ask(id)
      yield ask(id)
    }
    yield {type:"form.created",data:{sessionID:"fixture",form:{id:"mixed"}}}
    const go=once(process.stdin,"data")
    console.log("ready")
    await go
    yield {type:"permission.v2.replied",data:{sessionID:"fixture",requestID:"native"}}
    yield ask("native")
    yield {type:"permission.replied",data:{sessionID:"ambiguous"}}
    tick()
    await new Promise(resolve=>setImmediate(resolve))
    yield ask("failure")
    yield ask("mixed")
    tick()
    stamp+=86400001
    tick()
    console.log("finished")
  }},
  permission:{reply:async ({requestID,reply})=>{
    seen.push([requestID,reply])
    if(requestID==="failure") throw Error("simulated indeterminate response")
    return {negative:{success:false},badHttp:{response:{ok:false,status:500}},null:null,
            empty:{},badMixed:{success:true,response:{ok:false,status:500}},badStatus:{ok:true,status:504},
            nullData:{data:null,success:true},nested:{data:{success:false},ok:true},
            zero:{ok:true,data:0},maybe:{success:"unconfirmed",data:true},http:{data:true,response:{ok:true,status:200}},yes:{data:true}}[requestID]
  }},
  session:{form:{reply:async ()=>seen.push(["unexpected","form"])}}
}
const finished=once(process.stdin,"end")
const stop=await plugin.setup(ctx)
await finished
await stop()
assert.deepEqual(seen.sort(),["failure","mixed","negative","badHttp","null","empty","badMixed","badStatus","nullData","nested","zero","maybe","http","yes"].sort().map(id=>[id,"reject"]))
"""


class LocalCallbacks(unittest.TestCase):
    def setUp(self):
        tmp = self.enterContext(tempfile.TemporaryDirectory())
        self.root = Path(tmp)/"inbox"
        self.env = dict(HOME=tmp,TMPDIR=tmp,CONSOLE_DATA_DIR=tmp,CONSOLE_HOOK_INBOX=str(self.root),
                        CONSOLE_HOOK_HOLD_SEC="30",CONSOLE_V9_DENY_ONLY="1",PATH="/usr/bin:/bin")
        inbox.prepare(self.root)

    def reject(self,proc,agent):
        end = time.monotonic()+90
        while True:
            data = inbox.view(self.root,lambda:None)
            rows = [r for r in data["rows"] if r["state"]=="pending"]
            if rows:
                break
            self.assertTrue(proc.poll() is None and time.monotonic()<end,agent)
            time.sleep(.05)
        self.assertNotIn("synthetic-private",json.dumps(data))
        row, = rows
        self.assertEqual(row["agent"],agent)
        inbox.deny(self.root,dict(id=row["id"],choice="deny"),lambda:None)
        out = proc.communicate(timeout=35)[0]
        self.assertEqual(proc.returncode,0)
        data = inbox.view(self.root,lambda:None)
        self.assertFalse(data["incomplete"] or data["truncated"])
        self.assertTrue(all(r["state"]=="archived" for r in data["rows"]))
        self.assertIn(dict(row,state="archived"),data["rows"])
        return out

    def test_permission_request_and_gemini_before_tool(self):
        for agent in ("claude-code","codex","qoder","qoder-cn","zcode","gemini"):
            with self.subTest(agent=agent), subprocess.Popen(
                    [sys.executable,"-IB",str(ROOT/"backend/collector/hook_receiver.py"),agent],
                    env=self.env,stdin=subprocess.PIPE,stdout=subprocess.PIPE,text=True) as proc:
                gemini = agent=="gemini"
                payload = dict(hook_event_name="BeforeTool" if gemini else "PermissionRequest",
                               session_id="synthetic-private-session",cwd="/synthetic-private-dir",
                               tool_name="run_shell_command" if gemini else "synthetic-private-tool",
                               tool_input={"command":"synthetic-private","key":"synthetic-private-key"})
                proc.stdin.write(json.dumps(payload))
                proc.stdin.close()
                proc.stdin = None
                data = json.loads(self.reject(proc,agent))
                answer = data["decision"] if gemini else data["hookSpecificOutput"]["decision"]["behavior"]
                self.assertEqual(answer,"deny")
        self.assertEqual(len(inbox.view(self.root,lambda:None)["rows"]),6)
        for record in self.root.rglob("*"):
            if record.is_file():
                self.assertNotIn("synthetic-private",record.read_text())
        self.assertFalse((self.root/"events.jsonl").exists())

    def test_package_is_deny_only_even_without_opt_in_and_never_creates_paths(self):
        kit = self.root.parent/"kit"
        (kit/"tools").mkdir(parents=True)
        (kit/"manifest.json").write_text("{}")
        (kit/"backend").symlink_to(ROOT/"backend",target_is_directory=True)
        script = kit/"tools/hook_receiver.py"
        shutil.copyfile(ROOT/"backend/collector/hook_receiver.py",script)
        env = dict(self.env,CONSOLE_V9_DENY_ONLY="0")
        payload = json.dumps(dict(hook_event_name="PermissionRequest",session_id="private",tool_name="Bash"))
        args = [sys.executable,"-IB",str(script),"codex"]
        with subprocess.Popen(args,env=env,stdin=subprocess.PIPE,stdout=subprocess.PIPE,text=True) as proc:
            proc.stdin.write(payload)
            proc.stdin.close()
            proc.stdin = None
            answer = json.loads(self.reject(proc,"codex"))
            self.assertEqual(answer["hookSpecificOutput"]["decision"],{"behavior":"deny"})
        self.assertEqual(json.loads(next((self.root/"done").glob("*.json")).read_text())["v9"],"deny-only/v1")
        env.pop("CONSOLE_HOOK_INBOX")
        env.pop("CONSOLE_DATA_DIR")
        result = subprocess.run(args,env=env,input=payload,capture_output=True,text=True,timeout=90,check=True)
        self.assertEqual(result.stdout,"")
        self.assertFalse((kit/"data").exists())

    def test_invalid_expired_or_unrelated_decision_never_acknowledged(self):
        # Inject a decision between publication and consumption, without executing
        # any vendor client. Use a deterministic clock for the expiry boundary.
        for change in ("allow","always","unknown","source","approver","version","late","moved"):
            with self.subTest(change=change):
                folder = self.root.parent/change
                inbox.prepare(folder)
                with patch.object(inbox,"now",return_value=1_800_000_000_000) as clock:
                    def respond(_):
                        row, = inbox.view(folder,lambda:None)["rows"]
                        inbox.deny(folder,dict(id=row["id"],choice="deny"),lambda:None)
                        file, = (folder/"decisions").glob("*.json")
                        data = json.loads(file.read_text())
                        if change=="late":
                            clock.return_value = data["expiresAtMs"]
                        elif change=="moved":
                            original = folder.parent/"prior"
                            folder.rename(original)
                            inbox.prepare(folder)
                        elif change in ("source","approver","version"):
                            data[change] = "different"
                            file.write_bytes(inbox.encode(data))
                        else:
                            data["kind"] = change
                            file.write_bytes(inbox.encode(data))
                    with patch.object(hook.time,"sleep",side_effect=respond):
                        try:
                            ok = hook._wait_private(inbox,folder,"codex","Bash",30)
                        except ValueError:
                            ok = False
                    self.assertFalse(ok)
                    self.assertFalse(list(folder.parent.glob("*/done/*.json")))


    def test_opencode_indeterminate_native_and_mixed_requests(self):
        with subprocess.Popen([shutil.which("node"),"--input-type=module","-e",_RACES],
                              cwd=ROOT,env=self.env,text=True,stdin=subprocess.PIPE,stdout=subprocess.PIPE) as proc:
            try:
                self.assertEqual(proc.stdout.readline().strip(),"ready")
                rows = inbox.view(self.root,lambda:None)["rows"]
                self.assertEqual(len(rows),21)
                self.assertEqual(sum(r["state"]=="pending" for r in rows),19)
                self.assertEqual(sum(r["state"]=="expired" for r in rows),1)
                cards = {}
                for path in (self.root/"pending").glob("*.json"):
                    self.assertNotIn("synthetic-private",path.read_text())
                    item = json.loads(path.read_text())
                    if item["kind"]=="permission":
                        cards[item["requestId"]] = item
                for item in cards.values():
                    row, = (r for r in rows if r["kind"]=="permission" and r["createdAtMs"]==item["createdAtMs"])
                    # Simulate an on-time decision missed by the client until after expiry.
                    with patch.object(inbox,"now",return_value=item["createdAtMs"]):
                        inbox.deny(self.root,dict(id=row["id"],choice="deny"),lambda:None)
                    path = self.root/"decisions"/(item["id"]+".json")
                    if item["requestId"] in ("invalid","tampered"):
                        data = json.loads(path.read_text())
                        if item["requestId"]=="invalid":
                            data["kind"]="unknown"
                        else:
                            data["source"]="0"*64
                        path.write_bytes(inbox.encode(data))
                out = proc.communicate("tick",timeout=25)[0]
                self.assertEqual((proc.returncode,out.strip()),(0,"finished"))
                for name, state in (("native","other"),("failure","sent"),("mixed","archived"),("expired","unconfirmed"),
                                    ("unclear1","native"),("unclear2","native"),("negative","sent"),("badHttp","sent"),
                                    ("null","sent"),("empty","sent"),("badMixed","sent"),("yes","archived"),
                                    ("badStatus","sent"),("nullData","sent"),("http","archived"),
                                    ("nested","sent"),("zero","sent"),("maybe","sent")):
                    self.assertIn((cards[name]["createdAtMs"],state),
                                  [(r["createdAtMs"],r["state"]) for r in inbox.view(self.root,lambda:None)["rows"]])
            finally:
                if proc.poll() is None:
                    proc.terminate()

    def test_opencode_plugin_with_synthetic_context(self):
        with subprocess.Popen([shutil.which("node"),"--input-type=module","-e",_PLUGIN],
                              cwd=ROOT,env=self.env,stdout=subprocess.PIPE,text=True) as proc:
            self.assertEqual(proc.stdout.readline().strip(),"ready")
            self.assertEqual(self.reject(proc,"opencode").strip(),"archived")


if __name__=="__main__":
    unittest.main()
