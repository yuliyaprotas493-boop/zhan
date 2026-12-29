"""Check recorded edit lines independently with local TypeScript. No file modifications."""
from delivery_audit import *
from stage_e.offline_inference import decode
import sys,re
r=Review(*map(Path,sys.argv[1:3]));authorize(r,historical=True)
path='src/stage-e-genui/v9/ShellChrome.tsx'
assert r.gid=='g-048ac066b7' and r.revision.startswith('87f4447')
orig=r.files[path].decode().splitlines()
for u in sorted(r.folder.glob('proposal-1-*'))[2:]:
 b=read(u/'bound.json');ctx=r.rec('context',b['context']);req=parse(ctx['text'])
 key=b['key']
 rr=r.pr/'units'/digest(key)/'runtime/receipts'/(key['invocation_id']+'.json')
 if not rr.exists():continue
 val=decode(read(rr)['raw'])
 print(u.name,sha(raw(rr)))
 lines=orig.copy()
 changes={}
 for e in val['edits']:
  tag=e['line']
  rawline,=[s[len(tag)+1:] for s in req['prompt'].splitlines() if s.startswith(tag+'|')]
  i,=[i for i,s in enumerate(orig) if s==rawline]
  if i in changes:
   print("Rejected duplicate anchor",tag,i+1);break
  changes[i]=e
  print(tag,i+1,rawline)
 if len(changes)!=len(val["edits"]):continue
 for i,e in sorted(changes.items(),reverse=True):
  old=orig[i];new=e['code'];lines[i]={'replace':new,'before':new+'\n'+old,'after':old+'\n'+new}[e['action']]
 result=subprocess.run(['node','-e',"""const ts=require(process.argv[1]);const f=ts.createSourceFile('ShellChrome.tsx',require('fs').readFileSync(0,'utf8'),ts.ScriptTarget.Latest,true,ts.ScriptKind.TSX);console.log(ts.version,f.parseDiagnostics.length,f.parseDiagnostics.slice(0,3).map(d=>[f.getLineAndCharacterOfPosition(d.start),d.code]))""",str(Path(sys.argv[3]).resolve())],input='\n'.join(lines),text=True,capture_output=True,check=True)
 print(result.stdout.strip())
