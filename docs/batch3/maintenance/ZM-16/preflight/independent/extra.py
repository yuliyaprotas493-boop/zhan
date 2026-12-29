from pathlib import Path
exec(Path('verify.py').read_text().split('for n in (1,55,99):')[0])
from verification.review_mandate import reference,sealed_project_reference
M=1024*1024
for n in [1,55,99]:
 files={f'deep/path/{j:02}.txt':b'Y'*(4096+j) for j in range(n)}
 with fixture(files) as (a,b,i):
  for root in (a,b):
   for inv in (None,i):
    with trace() as reads:
     result=materials(root,inv,sealed=root==b)
    paths=[(str((root/k).relative_to(a.parent)),len(v)) for k,v in files.items()]
    count=sorted((p,l) for p,l in reads if p!='.xdg/data/project.json')
    assert files==result and list(result)==sorted(files) and count in (sorted(paths),sorted(paths*2))
    emit(case='many_in_one',n=n,sealed=root==b,known=inv!=None,reads=reads)
for name,files,ok in [('limit',{'d/a':b'a'*(2*M),'d/b':b'b'*(2*M)},True),('large',{'d/a':b'a'*(2*M+1)},False),('total',{'d/a':b'a'*(2*M),'d/b':b'b'*(2*M),'d/c':b'c'},False),('bad_utf8',{'d/a':b'\xff'},False),('collapse',{'d/a':b'1','d/A':b'2'},False),('newline',{'d/a':b'\r'},False)]:
 with fixture(files) as (a,b,i):
  for root in (a,b):
   try:result=materials(root,sealed=root==b)
   except (Mismatch,Refusal,UnicodeError):accepted=False
   else:accepted=True;assert files==result
   emit(case=name,sealed=root==b,accepted=accepted,passed=ok==accepted)
   assert ok==accepted
with fixture({'a':b'a'}) as (a,b,i):
 for root in (a,b):
  for name,size,num,extra,ok in [('max',24*M,4,0,True),('total',24*M,4,1,False),('file',24*M+1,1,0,False)]:
   for f in root.iterdir():f.unlink()
   inv={}
   for j in range(num+bool(extra)):
    f=root/str(j)
    with f.open('wb') as out:out.truncate(size if j<num else extra)
    inv[f.name]=sha(bytes(f.stat().st_size))
   (b.parent/'project.json').write_text(json.dumps(dict(sources=digest(inv))))
   try:rows=reference(a) if root==a else sealed_project_reference(b.parent)
   except (Mismatch,Refusal):accepted=False
   else:accepted=True;assert rows==[dict(path=k,sha256=v) for k,v in sorted(inv.items())]
   emit(case='reference_'+name,sealed=root==b,passed=accepted==ok)
   assert ok==accepted
