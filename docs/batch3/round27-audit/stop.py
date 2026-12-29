"""Verify a V36 stop with stored calls only. No engine and no signature."""
from verify import *
import traceback

def stop(r):
    from stage_e.offline_inference import decode, request
    from stage_e.local_author import propose

    def replay(system, user, schema, limit):
        unit = 'proposal-1-' + str(len(r.calls) + 1)
        req = request(system, user, schema, limit, engine=r.policy['engine'])
        answer = decode(r.proposal_call(unit, req))
        print(unit, 'request', p.digest(req), 'response', p.digest(answer))
        return answer

    for name in ['development-stop.json', 'requested-1.json']:
        (C / r.root.name / name).write_bytes(raw(r.folder / name))
    assert p.read(r.folder / 'development-stop.json') == {'reason': 'proposal'}
    try:
        propose(r.body['text'], {k: v.decode() for k, v in r.files.items()}, replay,
                version=36, feedback='')
    except ValueError as exc:
        trace = traceback.extract_tb(exc.__traceback__)
        assert all(t.name != 'replay' for t in trace)
        print('Stopped', type(exc).__name__, str(exc)[:320])
        for t in trace[1:]:
            print(Path(t.filename).name, t.lineno, t.name)
    else:
        raise AssertionError('proposal did not stop')

    p.check_units(1, len(r.calls), r.calls, r.folder.glob('proposal-1-*'))
    assert not any((r.folder / x).exists() for x in [
        'proposal-1.json', 'trial-1.json', 'decision-1.json', 'approved-plan.json',
        'meta.json', 'files', 'acceptance.json', 'verification-report.json'])
    assert not any(list((r.pr / d).glob('*')) for d in ('review-requests', 'trial-requests'))
    account(r)
    print('No trial, review, file, approval or acceptance.')

if __name__=='__main__':
    n=sys.argv[1]
    r,suite=active(n,stopped=True)
    assert read(r.folder/'requested-1.json')['mandate']==p.digest(r.mandate)
    stop(r)
