"""Pass actual disposable backend projections through the candidate's UI parser."""
from independent import Independent,altered,encode,parse
from subprocess import run
from stage_e.development_view import list_early

script="""
import {matchesDevelopment, commissionedRecords} from '/opt/zhan-history/site-11/src/stage-e-genui/development.ts'
import fs from 'node:fs'
let [scope, view] = JSON.parse(fs.readFileSync(0,'utf-8'));
console.log(JSON.stringify({status:view.status,phase:view.development.phase,
    unresolved:view.development.unresolvedReview,summary:view.development.summary,
    acceptedByParser:matchesDevelopment(scope,view),
    flags:commissionedRecords(view.development).filter(t=>t.includes('独审结果未知')||t.includes('中断声明'))}))
"""
t=Independent()
try:
    t.setUp()
    t.interrupted()
    f=t.f
    def inspect(stage):
        scope=list_early(f.manager,[])
        result=run(["node","--input-type=module","-e",script],capture_output=True,
                   input=encode([scope,f.host.view(f.goal)]),check=True)
        print(stage,result.stdout.decode().strip(),flush=True)
    inspect("pre")
    t.valid(t.submit())
    inspect("registered")
    f.queue.control(f.goal,"pause")
    inspect("paused")
    f.queue.control(f.goal,"resume")
    inspect("resumed")
    with altered(f.folder/"development-stop.json",encode(dict(reason="authority"))):
        inspect("blocked")
    t.unreleased()
finally:
    t.doCleanups()
