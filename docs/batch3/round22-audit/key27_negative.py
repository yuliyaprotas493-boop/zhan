"""Exercise static discrimination on copies, no inference, no authority or real changes."""
import subprocess,sys
from pathlib import Path
from stage_e import action_map,action_focus,action_author
from proposal_audit import BASE,KEY_WISH,sha
wish=(Path(__file__).parent/"blind7/wish.txt").read_text()
assert sha(wish.encode())==KEY_WISH
d='src/stage-e-genui/v9/'
original={s:subprocess.check_output(['git','show',BASE+':'+s]).decode() for s in subprocess.check_output(['git','ls-tree','-r','--name-only',BASE,d],text=True).splitlines()}
assert len(original)==32
t=d+'ShellChrome.tsx'
h=d+'useMuseV9State.ts'
for case,path,old,new in [
 ('original',t,'',''),
 ('duplicate action',t,'<button','<button aria-label="菜单与对话" onClick={() => m.setMode("drawer")} />\n<button'),
 ('no drawer area',t,'m.mode === "drawer"','m.mode === "idle"'),
 ('second area',t,'{m.mode === "drawer" ? (','{m.mode === "drawer" ? <aside/> : null}\n      {m.mode === "drawer" ? ('),
 ('wrong hotkey',h,'key !== "Escape"','key !== "F2"')]:
 files=original.copy()
 assert old in files[path]
 files[path]=files[path].replace(old,new,1)
 label,rows=action_map.match(files,wish) or ('',[])
 b=action_focus.binding(files,rows)
 regions=[r['first'] for r in rows if r['kind']=='region']
 try:
  if not label:raise ValueError('no unique label')
  action_author._bound_return(wish,label,rows,files)
  result='generated'
 except ValueError as e:result='refused '+str(e)
 print(case,regions,result)
