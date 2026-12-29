"""Read-only replay of V35. All inputs come from immutable receipts and the package."""
import sys
import tempfile
import traceback
from pathlib import Path

from negative import A, D, R, T, K, PACKAGE, SERVICE, package, sealed, sha

sys.path[:0] = [str(A), str(K / 'zhan-local/backend')]
import proposal_audit as pa
from delivery_audit import authorize, history


def review(n, goal):
    assert n in ('21', '22', '23')
    case = A / ('blind' + n)
    sealed(n, case)
    pub = D / ('reviewer-blind' + n + '.json')
    assert pa.raw(pub) == pa.raw(R / pub.name)
    work = R / case.name / 'work'
    mandate = work / 'goals' / goal / 'mandate.json'
    assert list((work / 'goals').glob('g-*/mandate.json')) == [mandate]
    for name in ['submit.py', 'submit.log', 'SUBMIT_SHA256SUMS']:
        assert pa.raw(case / name) == pa.raw(R / ('field' + n) / name)
    assert pa.raw(case / 'SUBMIT_SHA256SUMS').decode() == sha(case / 'submit.py') + '  submit.py\n'
    assert pa.raw(case / 'SUBMIT_LOG_SHA256SUMS').decode() == sha(case / 'submit.log') + '  submit.log\n'
    log = pa.read(case / 'submit.log')
    assert log == dict(chromium='156.0.8078.79', sha256=sha(case / 'wish.txt'),
                       posts=1, status=200, id=goal, outside=0, blocked=0)
    old = pa.BASE, pa.TemporaryDirectory
    try:
        pa.BASE = pa.BLIND8_BASE
        pa.TemporaryDirectory = lambda *, dir: tempfile.TemporaryDirectory(dir=T)
        r = pa.Review(mandate, pub)
        assert r.gid == goal and r.body['text'].encode() == pa.raw(case / 'wish.txt')
        assert len(r.files) == 36 and r.revision == pa.BLIND8_BASE
        assert r.mandate['authorVersion'] == 35
        assert r.mandate['reviewProtocol'] == 'zhan.change.trial.v2'
        assert r.mandate['team']['review']['seat'] == 'core.review'
        assert pa.read(r.folder / 'requested-1.json')['mandate'] == pa.digest(r.mandate)
        assert {str(x.relative_to(r.project)) for x in r.project.rglob('*') if x.is_file()} == set(r.files)
        authorize(r, historical=True)
    finally:
        pa.BASE, pa.TemporaryDirectory = old
    print('Authorized', r.gid, 'source', r.source, 'wish', sha(case / 'wish.txt'),
          'mandate', pa.digest(r.mandate), 'seats', len(r.mandate['team']))
    print('Verified', len(r.files), 'files', r.revision)
    return r


def stop(r):
    from stage_e.offline_inference import decode, request
    from stage_e.local_author import propose

    def replay(system, user, schema, limit):
        unit = 'proposal-1-' + str(len(r.calls) + 1)
        req = request(system, user, schema, limit, engine=r.policy['engine'])
        answer = decode(r.proposal_call(unit, req))
        print(unit, 'request', pa.digest(req), 'response', pa.digest(answer))
        return answer

    for name in ['development-stop.json', 'requested-1.json']:
        assert pa.raw(r.folder / name) == pa.raw(A / r.root.name / name)
    assert pa.read(r.folder / 'development-stop.json') == {'reason': 'proposal'}
    try:
        propose(r.body['text'], {k: v.decode() for k, v in r.files.items()}, replay,
                version=35, feedback='')
    except ValueError as exc:
        trace = traceback.extract_tb(exc.__traceback__)
        assert all(t.name != 'replay' for t in trace)
        print('Stopped', type(exc).__name__, str(exc)[:320])
        for t in trace[1:]:
            print(Path(t.filename).name, t.lineno, t.name)
    else:
        raise AssertionError('proposal did not stop')
    pa.check_units(1, len(r.calls), r.calls, r.folder.glob('proposal-1-*'))
    bills = list(r.money.execute('SELECT pool,charged,status,dispatch_state,pending,conflict FROM leases'))
    assert len(history(r, r.scope)['participants']) == len(r.calls) == len(bills) > 0
    assert sorted(tuple(x) for x in bills) == sorted(
        ('proposal', c['tokens'], 'settled', 'settled', 0, None) for c in r.calls)
    assert not any((r.folder / x).exists() for x in [
        'proposal-1.json', 'trial-1.json', 'decision-1.json', 'approved-plan.json',
        'meta.json', 'files', 'acceptance.json', 'verification-report.json'])
    assert not any(list((r.pr / d).glob('*')) for d in ('review-requests', 'trial-requests'))
    spent = sum(c['tokens'] for c in r.calls)
    budget = pa.one(r.money, "SELECT value FROM limits WHERE name = 'tokens'")['value']
    totals = pa.one(r.money, "SELECT spent,unknown_usage,settled FROM totals WHERE id = 1")
    assert totals == dict(spent=spent, unknown_usage=0, settled=len(bills))
    assert spent <= budget and len(bills) <= r.policy['calls']
    for call in r.calls:
        receipt = r.rec('receipt', call['receipt'])
        key = receipt['key']
        file = r.pr / 'units' / pa.digest(key) / 'runtime/receipts' / (key['invocation_id'] + '.json')
        assert sha(file) == call['sha256']
        counts = pa.read(file)['counts']
        assert counts['prompt'] + counts['completion'] == counts['total'] == call['tokens']
        print('Usage', call['unit'], 'prompt', counts['prompt'], 'completion', counts['completion'])
    print('Limits', r.policy['calls'], 'calls', budget, 'tokens. Unknown usage', totals['unknown_usage'])
    print('Settled', len(r.calls), 'calls', spent,
          'tokens, zero pending. No trial, review, file, approval or acceptance.')


if __name__ == '__main__':
    if not __debug__:
        raise SystemExit('assertions required')
    blob = K / (K.name + '.zip')
    assert sha(blob) == PACKAGE
    package(blob, SERVICE)
    stop(review(sys.argv[1], sys.argv[2]))
