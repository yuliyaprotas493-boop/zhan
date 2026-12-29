"""Offline consistency checks only. This does not query a project or sign anything."""
import json
import re
from negative import A, D, sealed, sha


def inspect(n):
    case = A / ('blind' + n)
    sealed(n, case)
    entries = {name: h for h, name in
               (s.split() for f in ['SUBMIT_SHA256SUMS', 'SUBMIT_LOG_SHA256SUMS'] for s in (case / f).read_text().splitlines())}
    assert entries == {name: sha(case / name) for name in ['submit.py', 'submit.log']}
    submit = json.loads((case / 'submit.log').read_text())
    assert submit['posts'] == 1 and submit['status'] == 200 and submit['outside'] == submit['blocked'] == 0
    assert submit['sha256'] == sha(case / 'wish.txt')
    isolated = case / 'isolated'
    evidence = case / 'evidence'
    assert (isolated / 'exit').read_text().strip() == '1'
    assert (isolated / 'original.log').read_bytes().strip() == (evidence / 'FAIL.txt').read_bytes().strip()
    assert (isolated / 'contrast.log').read_text().endswith('writes []\n')
    shots = sorted(evidence.glob('*.png'))
    assert shots and all(sha(x) == sha(isolated / x.name) for x in shots)
    pub = json.loads((D / ('reviewer-' + case.name + '.json')).read_text())
    assert pub['member'] == 'mem_r25_audit_' + case.name
    assert len(bytes.fromhex(pub['public_key'])) == 32
    assert json.loads((case / 'development-stop.json').read_text()) == {'reason': 'proposal'}
    mandate = json.loads((case / 'requested-1.json').read_text())['mandate']
    log = (case / 'stop.log').read_text()
    assert 'Authorized ' + submit['id'] + ' source ' in log
    assert 'wish ' + submit['sha256'] + ' mandate ' + mandate + ' seats 7' in log
    rows = re.findall(r'^Settled proposal-1-(\d+) \w+ (\d+) [0-9a-f]{64}$', log, re.MULTILINE)
    assert rows and [int(i) for i, _ in rows] == list(range(1, len(rows) + 1))
    usage = re.findall(r'^Usage proposal-1-(\d+) prompt (\d+) completion (\d+)$', log, re.MULTILINE)
    assert [(i, int(amount)) for i, amount in rows] == [(i, int(p) + int(c)) for i,p,c in usage]
    tokens = sum(int(amount) for _, amount in rows)
    assert f'Settled {len(rows)} calls {tokens} tokens, zero pending.' in log
    assert log.endswith('No trial, review, file, approval or acceptance.\n')
    print(n, submit['id'], len(shots), 'images', len(rows), 'calls', tokens, 'tokens')
    return pub['public_key'], len(rows), tokens


if __name__ == '__main__':
    if not __debug__:
        raise SystemExit('assertions required')
    keys, calls, tokens = zip(*(inspect(str(n)) for n in range(21, 24)))
    assert len(set(keys)) == 3
    print('Total', sum(calls), 'calls', sum(tokens), 'tokens')
