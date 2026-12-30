"""Only the two completed ownerlearn test orders. No signing, model process, writes or network.

Run from the original checked-out project with
    python3 -IB /path/to/verify_ownerlearn.py /path/to/retained-test-home

Keep the test directory in place. Native evidence is bound to its absolute path.
Use the source version that built the tested executable. No raw input or identity is printed.
"""
import json
import os
import re
import sqlite3
import sys
from contextlib import closing
from hashlib import sha256
from pathlib import Path

if not sys.flags.isolated or not sys.dont_write_bytecode or not __debug__ or len(sys.argv)!=2:
    raise SystemExit('Run python3 -IB verify_ownerlearn.py /absolute/ownerlearn/test-home from the project directory')
ROOT=Path.cwd()
HOME=Path(sys.argv[1])
assert HOME.is_absolute() and HOME.resolve(strict=True)==HOME and HOME.is_dir()
assert HOME.stat().st_uid==os.getuid() and not HOME.stat().st_mode&0o077
assert (ROOT/'scripts/zhan_goal_worker.py').is_file()
os.environ.clear()
CORE=ROOT/'backend/core-rust/target/release/console-core'
assert CORE.is_file()
os.environ.update(PATH=os.defpath,LANG='C.UTF-8',CONSOLE_CORE_BIN=str(CORE))
sys.path[:0]=[str(ROOT/p) for p in ('backend','backend/orca','scripts')]

def readonly(kind,args):
    if kind=='subprocess.Popen' and Path(args[0]).resolve()==CORE.resolve() and len(args[1])==3 and args[1][1] in {
        'artifact-check','goal-review-check','route-attention-check','goal-contract-check','org-check'}:
        return  # Read-only Rust checks required by the original Orca readers.
    if (kind.startswith('subprocess.') or kind in ('os.system','os.spawn','os.exec','os.mkdir','os.remove',
        'os.rmdir','os.rename','os.symlink','os.link','os.chmod','os.truncate','socket.connect','socket.bind')):
        raise RuntimeError('verification is read-only')
    if kind=='open' and not isinstance(args[0],int) and args[0]!=os.devnull and args[2]&(os.O_WRONLY|os.O_RDWR|os.O_CREAT|os.O_APPEND|os.O_TRUNC|os.O_EXCL):
        raise RuntimeError('no file writes during verification')
    if kind=='sqlite3.connect' and not str(args[0]).endswith('?mode=ro&immutable=1'):
        raise RuntimeError('database must be immutable for this offline check')
sys.addaudithook(readonly)

from batch2_protocol import digest
from stage_e import owner_goals as goals,owner_methods as methods
from stage_e.offline_assets import MODEL_NAMES
from stage_e.orca_local_bridge import _request,_arithmetic
from stage_e.roster import bot_id
from zhan_goal_worker import _operate
import mobile_goal,review_execution

def sha(value):
    return sha256(value.encode() if isinstance(value,str) else value).hexdigest()

def snapshot(path):
    files={}
    for p in path.rglob('*'):
        assert not p.is_symlink() and p.resolve()==p
        if p.is_file():
            assert p.stat().st_size<=16*1024*1024
            files[p.relative_to(path)]=sha(p.read_bytes())
    return files

def read_book(scope):
    files=[]
    for p in (scope.parent/'.decisions').glob('*.sqlite'):
        assert p.is_file() and p.resolve()==p and not p.with_suffix('.sqlite-wal').exists()
        uri=p.as_uri()+'?mode=ro&immutable=1'
        with closing(sqlite3.connect(uri,uri=True)) as db:
            if goals._exists(db): files.append(p)
    p,=files
    return p

def verify(scope,db,r,index,prior=None):
    key=r['id']
    assert goals.identifier(key)
    folder=scope/key
    contract=r['contract']
    assert contract['requestId']==key
    team=r['team']
    assert team['author']['id']==bot_id('hubu') and team['review']['id']==bot_id('menxia')
    assert contract['authorizationRef']==methods.binding(r['request'],team,r['source'])
    proof=goals._proof(folder,r,r['receipt'])
    # Recheck using the supported read-only operation. Never synthesize an owner verdict.
    expect=goals._expected(r,proof)
    result=_operate(folder,dict(op='check',contract=contract,expected=expect),os.getppid())
    verified=result['accepted']
    assert result==dict(expect,accepted=verified) and verified is (index==1)
    assert verified==(r['state']=='accepted')==bool(r['accepted'])
    assert r['state']==('accepted' if index==1 else 'ready')
    assert methods.method(r,proof,db,None) is None  # A projection alone must not authorize reuse.
    guide=None
    if index==1:
        assert r['source'] is None and r['withdrawn']
        guide=methods.method(r,{**proof,'ownerVerified':verified},db,None)
        assert guide['selected']==1 and guide['accepted']==0 and guide['withdrawn']==r['withdrawn']
        assert guide['formal'] is False and 'seal' not in guide and 'withdrawSeal' not in guide
        assert not re.search(r'\d|读书会|mem_',guide['text'])
    else:
        assert r['source']==prior['record']['id'] and team==prior['record']['team']
    text=proof['text']
    assert not goals.discrepancies(text)
    supplied,total,balance=(120,(3+1)*25,20) if index==1 else (260,6*30,80)
    assert supplied-total==balance
    assert all(str(n) in re.findall(r'\d+',text) for n in (supplied,total,balance))
    assert re.search(r'(?:没[有]?|不[会]?|未[有]?|无|没有出现)超[出支]|预算[之以]?内',text)
    ledger=folder/'ledger'
    cfg=ledger/'config.json'
    row,=mobile_goal.wake.read_config(cfg)['goals']
    _,_,store,(_,goal,children)=mobile_goal._access(cfg,row['id'],row['authorizationDigest'],readonly=True)
    task,=children
    run=task['textExecution']
    assert task['result']==text and goal['contract']==contract
    author=store.text_input(task['id'])
    review=review_execution.prompt_for(author,text,run,contract_files=contract.get('contextFiles'))
    assert sha(author)==run['inputDigest'] and sha(review)==run['autoReview']['promptDigest']
    assert json.loads(review)['originalTask']==json.loads(author)
    assert json.loads(author)['goal']['originalInput']==contract['originalInput']
    assert json.loads(author)['instruction']==contract['steps'][0]['instruction']
    journal=list(map(json.loads,(ledger/'local-usage.jsonl').read_bytes().splitlines()))
    assert [j['state'] for j in journal]==['reserved','generated']*2
    assert [j['role'] for j in journal]==['author','author','review','review']
    bills={v['invocation']:v for v in journal if v['state']=='generated'}
    resources={f.stem:json.loads(f.read_bytes()) for f in (ledger/'resource-receipts').glob('*.json')}
    assert len(bills)==2 and resources.keys()==bills.keys()
    meter=proof['meter']
    assert meter['calls']==meter['completed']==meter['measured']==len(bills)
    counts={}
    for role,prompt,ident in [('author',author,run['invocation']),('review',review,run['autoReview']['invocation'])]:
        item=bills[ident]
        assert item['role']==role
        math=_arithmetic(prompt) if role=='review' else None
        assert item.get('arithmetic')==math
        # Construct the complete CPU request but never invoke the engine.
        request=_request(role,prompt,item['engine'],arithmetic=math)
        assert digest(request)==item['request']
        payload=request['prompt']
        assert contract['originalInput'] in payload
        if prior:
            assert prior['guide']['text'] in payload
            assert prior['record']['contract']['originalInput'] not in payload
            assert prior['text'] not in payload and json.dumps(prior['text'],ensure_ascii=False)[1:-1] not in payload
            assert not re.search(r'读书会|mem_|(?<![a-zA-Z0-9])(?:120|25)(?![a-zA-Z0-9])',payload)
        rc=resources[ident]
        attempt,=rc['attempts']
        assert rc['state']=='completed' and rc['seat']==('hu.1' if role=='author' else 'menxia.1')
        assert attempt['state']=='response_received' and attempt['modelVerified'] is True
        assert MODEL_NAMES[item['engine']]==attempt['model']==r['models'][role]
        assert sha(rc['output'])==item['outputDigest']
        counts[role]={k:item['counts'][k] for k in ('prompt','completion')}
        assert meter['roles'][role]==dict(calls=1,measured=1,**counts[role])
    assert all(sum(c[k] for c in counts.values())==meter[k] for k in ('prompt','completion'))
    report=dict(order=index,ownerVerified=verified,measured=counts,matchedRequests=2,
                outputMatchesExtractionRule=bool(methods.pattern('budget',text)))
    if prior:report.update(selectedHintInBothRequests=True,priorQuestionAndOutputExcluded=True)
    else:report.update(withdrawn=True,selected=guide['selected'],subsequentAccepted=guide['accepted'],formal=False)
    return dict(record=r,text=text,guide=guide,report=report)

def main():
    scope,=[s for s in HOME.glob('**/owner-orders') if s.is_dir() and (s.parent/'.decisions').is_dir()]
    assert scope.resolve()==scope
    book=read_book(scope)
    before=snapshot(scope),sha(book.read_bytes())
    with closing(sqlite3.connect(book.as_uri()+'?mode=ro&immutable=1',uri=True)) as db:
        db.execute('PRAGMA query_only=on')
        a,b=[goals._get(db,key) for key, in db.execute('SELECT id FROM owner_goal_runs ORDER BY rowid')]
        first=verify(scope,db,a,1)
        second=verify(scope,db,b,2,first)
        if db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='owner_candidates'").fetchone():
            (key,raw,withdrawn),=db.execute("SELECT source,proposal,withdrawn FROM owner_candidates")
            row=json.loads(raw)
            assert key==a["id"] and withdrawn==a["withdrawn"] and withdrawn>0
            assert row["schema"]=="learning-candidate/v1" and row["author_seat"]==row["author"]=="hubu"
            assert row["lesson"]==first["guide"]["text"] and row["status"]=="pending_review"
            assert row["evidence"]==["source-"+a["receipt"]["evidenceSha256"]+".json"]
            assert row["applied"] is row["review"] is None
            assert a["contract"]["originalInput"] not in raw and first["text"] not in raw
            fp=sha(json.dumps({k:row[k] for k in ("trigger","fact","lesson","target","scope","expiry","evidence")},
                     ensure_ascii=False,sort_keys=True,separators=(",",":")))
            assert row["fingerprint"]==fp and row["id"]=="cand-"+fp[:12]
            first["report"]["candidate"]=dict(id=row["id"],registeredOnce=True,withdrawnWithSource=True,
                 approved=False,applied=False)
    assert before==(snapshot(scope),sha(book.read_bytes()))
    print(json.dumps(dict(orders=[first['report'],second['report']],originalsUnchanged=True),ensure_ascii=False,indent=2))

if __name__=='__main__':main()
