"""Prepare a reviewed passing report and preflight it. No publication or signing."""
from verify import *
if not __debug__:
    raise SystemExit("assertions required")
n=sys.argv[1]
assert n in goals
path,out,suite=check(n)
case=C/n
assert raw(path)==raw(case/'request.json')
for file,data in out.items():
    assert raw(T/n/file.removeprefix("candidate/"))==data
logs={p.name:raw(p).decode() for p in sorted(case.glob('*.log'))}
assert all(logs[name].strip().endswith("PASS") for name in ("frozen.log","extra.log"))
assert "TypeScript PASS" in logs["tsc.log"] and "built in" in logs["build.log"]
assert "Reapplied candidate" in logs["revert.log"]
baseline=raw(C/'baseline'/(n[:-2]+'.log'))
assert b'AssertionError:' in baseline
bundle=sha(raw(T/n/'test.zip'))
assert bundle in logs["package.log"]
reason={
"copy36":"本机独立构建并核对试验补丁。两条讨论分别单击复制得到本人原文，另两条含表情或换行的原话实际粘贴一致。可返回，仅发生主动创建讨论的两次本机写入。未观察到外发。",
"arrow36":"本机独立构建并核对试验补丁。键盘打开轮盘后右右左右可来回选择，底页仍在任务，按回车进入所选页面并收起。取消后仍在任务，原鼠标入口可进成果，没有写请求。"}[n]
proof=dict(requestOriginal=raw(path).decode(),requestSHA256=path.stem,decision="pass",reason=reason,
    base=p.BLIND8_BASE,scope=env,zipSHA256=bundle,testSHA256=sha(raw(suite/'check.py')),
    methods=["逐项核对服务 ZIP、授权、七席、基线原件和实单回执，离线重放并重建试验。",
             "对隔离副本应用原补丁，类型检查、构建和打包，核对解包字节与正反向修改。",
             "Chromium 原版负对照、原封存检查和独立交互补测，限本机离线演练。"],
    images={f.name:sha(raw(f)) for f in sorted(case.glob('*.png'))},extraSHA256=sha(raw(C/'extra.py')),
    negativeSHA256=sha(baseline),rawLogs=logs)
report=C/('trial-'+path.stem[:12]+'.json')
with report.open('xb') as f:f.write(pretty(proof))
args=[sys.executable,'-B',str(K/'scripts/zhan_change_proof.py'),'--trusted',str(C/('reviewer-'+n+'.json')),
      'preflight','--trial',str(path),'--evidence',str(report)]
log=subprocess.check_output(args)
assert path.stem.encode() in log and sha(raw(report)).encode() in log
(case/'preflight.txt').write_bytes(log)
print(log.decode())
