"""Preflight the reviewer's decision. No signing."""
from verify import *
n,decision,reason=sys.argv[1:]
assert n in goals and decision in ('pass','revise') and reason.strip()
path,out,suite=check(n)
case=C/n
assert raw(path)==raw(case/'request.json')
for file,data in out.items():
    assert raw(T/n/file.removeprefix('candidate/'))==data
for pair in [(suite/'check.py',T/n/'check.py'),(suite/'localui.py',T/n/'localui.py'),(C/'extra.py',T/n/'extra.py')]:
    assert raw(pair[0])==raw(pair[1])
logs={f.name:raw(f).decode() for f in sorted(case.glob('*.log'))}
assert 'TypeScript PASS' in logs['tsc.log'] and 'built in' in logs['build.log']
assert 'Reapplied candidate' in logs['revert.log']
if decision=='pass':
    assert all(logs[k].strip().endswith('PASS') and 'Traceback' not in logs[k] for k in ('frozen.log','extra.log'))
base=raw(C/'baseline'/(n+'.log'))
assert base.startswith(b'FAIL ') and base.strip()==raw(suite/'evidence/FAIL.txt').strip()
bundle=sha(raw(T/n/'test.zip'))
assert bundle in logs['package.log']
package(T/n/'test.zip',p.BLIND8_BASE)
proof=dict(requestOriginal=raw(path).decode(),requestSHA256=path.stem,decision=decision,reason=reason,
    base=p.BLIND8_BASE,scope=dict(service,order=n,goal=goals[n]),zipSHA256=bundle,testSHA256=sha(raw(suite/'check.py')),
    methods=['逐项核对服务 ZIP、授权、七席、基线和实单回执，离线重放并重建试验。',
             '对隔离副本应用原补丁，类型检查、构建和打包，核对解包字节和正反向补丁。',
             'Chromium 原版负对照、原封存检查和独立交互补测，限本机离线演练。'],
    images={f.name:sha(raw(f)) for f in sorted(case.glob('*.png'))},extraSHA256=sha(raw(C/'extra.py')),
    negativeSHA256=sha(base),rawLogs=logs)
if n=='excess37':
    assert raw(T/n/'disabled.py')==raw(C/'disabled.py')
    assert logs['disabled.log'].strip().endswith('PASS')
    proof['disabledSHA256']=sha(raw(C/'disabled.py'))
    proof['methods'].append('另在隔离页面显式设置文本框 disabled 属性，检验防误操作及恢复后的键盘选择。')
assert proof['images']
report=C/('trial-'+path.stem[:12]+'.json')
with report.open('xb') as f:f.write(pretty(proof))
args=[sys.executable,'-IB',str(K/'scripts/zhan_change_proof.py'),'--trusted',str(C/('reviewer-'+n+'.json')),
      'preflight','--trial',str(path),'--evidence',str(report)]
log=subprocess.check_output(args)
assert path.stem.encode() in log and sha(raw(report)).encode() in log
(case/'preflight.txt').write_bytes(log)
print(log.decode())
