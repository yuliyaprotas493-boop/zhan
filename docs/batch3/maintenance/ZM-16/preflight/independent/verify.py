import os,sys,json,time,tempfile,statistics,hashlib,contextlib
from pathlib import Path
from stage_e.work_site import materials
from verification.review_sources import digest,Mismatch
from batch2_protocol import Refusal
from unittest.mock import patch
D=Path(__file__).resolve().parent
sha=lambda b:hashlib.sha256(b).hexdigest()
def emit(**row):print(json.dumps(row,sort_keys=True),flush=True)
emit(liveDispatch=False,backend=materials.__code__.co_filename)
@contextlib.contextmanager
def fixture(files):
 with tempfile.TemporaryDirectory(dir=D) as tmp:
  t=Path(tmp)
  inv={k:sha(v) for k,v in files.items()}
  a,b=t/'tested',t/'.xdg/data/samples'
  for root in [a,b]:
   root.mkdir(parents=True,mode=0o700)
   for k,v in files.items():
    p=root/k;p.parent.mkdir(exist_ok=True,parents=True);p.write_bytes(v)
  b.parent.chmod(0o700)
  (b.parent/'project.json').write_text(json.dumps(dict(sources=digest(inv))))
  yield a,b,inv
@contextlib.contextmanager
def trace(hook=None):
 reads=[]
 orig_fdopen,orig_read=os.fdopen,os.read
 def log(fd,raw):
  p=os.readlink(f'/proc/self/fd/{fd}')
  if p.startswith(str(D)+'/'):
   reads.append((p[len(str(D))+1:].split('/',1)[-1],len(raw)))
   if hook:hook(Path(p),len(reads))
  return raw
 def fdopen(fd,*args,**kwargs):
  s=orig_fdopen(fd,*args,**kwargs)
  if 'r' in s.mode:
   real=s.read
   s.read=lambda *a,**k:log(fd,real(*a,**k))
  return s
 with patch.object(os,'fdopen',fdopen),patch.object(os,'read',lambda fd,n:log(fd,orig_read(fd,n))):
  yield reads
for n in (1,55,99):
 files={f'g{i%5}/源{i:02}.txt':(f'{i:02}\r\n'.encode()+b'x'*16380) for i in range(n)}
 with fixture(files) as (a,b,inv):
  for pair in ['tested+sealed','tested+source']:
   if pair.endswith('source'):
    b=b.rename(a.parent/'source')
   wall=[];cpu=[]
   for r in range(5):
    with trace() as reads:
     start=time.perf_counter_ns();c=time.process_time_ns()
     first=materials(a,inv);second=materials(b,inv,sealed=pair.endswith('sealed'))
     cpu.append(time.process_time_ns()-c);wall.append(time.perf_counter_ns()-start)
    assert first==second==files and list(first)==list(second)==sorted(files)
    counts={str(root.relative_to(a.parent)/k):[] for root in (a,b) for k in files}
    for name,size in reads:
     if name in counts:counts[name].append(size)
    assert all(v and all(x==16384 for x in v) for v in counts.values())
    emit(pair=pair,n=n,round=r,wall=wall[-1],cpu=cpu[-1],reads=reads)
   emit(summary=pair,n=n,medianWallMs=statistics.median(wall)/1e6,medianCpuMs=statistics.median(cpu)/1e6,reads=sum(map(len,counts.values())),bytes=sum(map(sum,counts.values())))
def rewrite(p):
 st=p.stat();p.write_bytes(b'X'*st.st_size);os.utime(p,ns=(st.st_atime_ns,st.st_mtime_ns))
def case(name,files={'a':b'ab'},*,ok=False,seal=False,mod=None,mut=None,unknown=False):
 with fixture(files) as (a,b,inv):
  root=b if seal else a
  if mod:mod(root,inv)
  fired=[]
  def hook(p,i):
   if mut and not fired and p.name=='a':
    fired.append(i);time.sleep(.003);mut(root)
  with trace(hook) as rs:
   try:result=materials(root,None if unknown else inv,sealed=seal)
   except (Mismatch,Refusal,OSError,UnicodeError,KeyError,ValueError,TypeError) as e:out=type(e).__name__;accepted=False
   else:out='accepted';accepted=True;assert result==files
  assert not mut or fired
  emit(case=name,expected=ok,out=out,passed=ok==accepted,reads=rs)
M=1024*1024
for title,data,ok in [('empty',{},0),('empty_file',{'a':b''},1),('crlf',{'a':'汉\r\n'.encode()},1),('cr',{'a':b'X\r'},0),('nul',{'a':b'\0'},0),('utf8',{'a':b'\xff'},0),('bound',{'a':b'x'*(2*M),'b':b'y'*(2*M)},1),('total',{'a':b'x'*(2*M),'b':b'y'*(2*M),'c':b'3'},0),('one',{'a':b'x'*(2*M+1)},0),('count',{str(i):b'' for i in range(100)},0),('collision',{'A':b'', 'a':b''},0)]:
 case(title,data,ok=bool(ok))
for k in ['.dot','a/.d','target/a','node_modules/b','__pycache__/a','a.pyc','a\\b','AUX.txt','a\u2028b','bad\x7fname','x'*241,'__GOALID__','a~1','tail.','a\u200db']:
 case('path_'+k,{k:b'ab'})
for name,mod in {
 'extra':lambda p,i:(p/'extra').touch(),'missing':lambda p,i:(p/'a').unlink(),
 'bad_hash':lambda p,i:i.update(a='0'*64),'wrong_type':lambda p,i:i.update(a=None),
 'escaped':lambda p,i:i.update({'../foo':'0'*64}),'invalid_extra':lambda p,i:(p/'.hidden').mkdir(),
 'fifo':lambda p,i:os.mkfifo(p/'fifo'),'symlink':lambda p,i:(p/'link').symlink_to(p/'a'),
 'symlink_dir':lambda p,i:(p/'loop').symlink_to(p),'hardlink':lambda p,i:os.link(p/'a',p.parent/'alias'),
 'rewrite':lambda p,i:rewrite(p/'a')}.items():case(name,mod=mod)
for n in [1,511,512]:case('empty_dirs_'+str(n),ok=n<512,mod=lambda p,i:[(p/str(j)).mkdir() for j in range(n)])
for name,mod in {'private':lambda p,i:p.chmod(0o755),'private_parent':lambda p,i:p.parent.chmod(0o755),'seal_missing':lambda p,i:(p.parent/'project.json').unlink(),'seal_invalid':lambda p,i:(p.parent/'project.json').write_text('{"sources":"'+'0'*64+'"}'),'seal_alias':lambda p,i:os.link(p.parent/'project.json',p.parent/'alias')}.items():case(name,mod=mod,seal=True)
case('seal_unknown',seal=True,unknown=True,ok=True)
case('unknown',unknown=True,ok=True)
case('mutate_during_read',mut=lambda p:rewrite(p/'a'))
case('mutate_seal',seal=True,mut=lambda p:rewrite(p.parent/'project.json'))
case('mutate_tree',mut=lambda p:(p/'extra').touch())
case('replace_same',mut=lambda p:((p/'a').unlink(),(p/'a').write_bytes(b'ab')))
case('hardlink_during',mut=lambda p:os.link(p/'a',p.parent/'alias'))
with fixture({'a':b'ab'}) as (a,b,i):
 for root in (a,b):
  assert materials(root,i,sealed=root==b)=={'a':b'ab'}
  rewrite(root/'a')
  try:materials(root,i,sealed=root==b)
  except (Mismatch,Refusal):accepted=False
  else:accepted=True
  emit(case='reread_'+root.name,passed=not accepted)
with fixture({'a':b'aa','b':b'bb'}) as (a,b,i):
 for label,root,sealed in [('unsealed_hidden',b,False),('wrong_name',b.rename(b.parent/'other'),True),('root_alias',a.parent/'link',False)]:
  if label=='unsealed_hidden':
   root=(b.parent/'other').rename(b)
  if label=='wrong_name':
   root=b.rename(root)
  if label=='root_alias':root.symlink_to(a)
  try:materials(root,i,sealed=sealed)
  except (Mismatch,Refusal,OSError):accepted=False
  else:accepted=True
  emit(case=label,passed=not accepted)
for mode in ('bytes','directory'):
 with fixture({'a/one':b'aa','b/two':b'bb'}) as (a,b,i):
  seen=[]
  def change(p,n):
   if n==2:
    time.sleep(.003)
    if mode=='bytes':rewrite(seen[0])
    else:(seen[0].parent/'extra').touch()
   seen.append(p)
  with trace(change) as rs:
   try:materials(a,i)
   except (Mismatch,Refusal,OSError):accepted=False
   else:accepted=True
  assert len(seen)>=2
  emit(case='earlier_'+mode,passed=not accepted,reads=rs)
