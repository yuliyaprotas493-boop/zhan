"""Observe existing behavior with a disposable project. No service, task, model or signing."""
from contextlib import closing, contextmanager
import json
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory


def require(value):
    if not value:
        raise AssertionError("unexpected observation")


def probe(base):
    from batch2_protocol import Refusal
    from members.constitution import constitution
    from members.continuity_archive import FILE, backup, restore
    from stage_e.local_project import _publish, open_project
    from stage_e.office import bind_discussions
    from stage_e.project_intent import OBJECTIVE

    project, old, org = base / 'samples', base / 'work', base / 'organization'
    project.mkdir()
    (project / 'example.txt').write_text('disposable fixture')

    @contextmanager
    def journal(work, organization):
        fresh = not (work / 'order.json').exists()
        with closing(open_project(work, project, OBJECTIVE, organization=organization)) as host:
            grant = {'deliberations': host.scope.copy()}
            _publish(work / 'authority.json', grant)
            bind_discussions(host, grant, create=fresh)
            store = host.ports['C'].target.registry(host.scope['org_id'])
            founders = [seat['founder'] for seat in constitution(store)['seats']]
            yield host.deliberations, founders

    def append(book, note, kind, **fields):
        request = f"trial-{note['id']}-{note['revision']}"
        return book.record(note['id'], dict(requestId=request, expectedRevision=note['revision'], kind=kind, **fields))

    with journal(old, org) as (book, members):
        note = book.record('', dict(requestId='one', text='演练原话'))
        note = append(book, note, 'option', option='方案甲')
        note = append(book, note, 'evidence', option='方案甲', position='support', source='试验', text='撤回材料')
        note = append(book, note, 'retract', evidenceId='e-3')
        note = append(book, note, 'choose', option='方案甲', reason='观察期')
        note = append(book, note, 'outcome', impact='refuted', text='仅供演练的反馈')
        note = append(book, note, 'remember', outcomeRevision=6, trigger='演练词')
        other = book.record('', dict(requestId='two', text='下次见到演练词'))
        require(len(other['reminderMatches']) == 1 and other['actionAllowed'] is False)
        require('仅供演练的反馈' not in json.dumps(other['history'], ensure_ascii=False))
        require(not note['evidence'] and note['history'][2]['text'] == '撤回材料')
        require(note['needsReview'] and note['history'][4]['adviceAtChoice'])
        print('same partition: 2 topics, 1 reminder projected, 0 copied into the receiving history')

    with journal(base / 'separate', org) as (fresh, others):
        require(members == others and not fresh.read('')['items'])
        require(not fresh.record('', dict(requestId='two', text='下次见到演练词'))['reminderMatches'])
        print('new workspace, same organization and project: 7 founder ids unchanged, 0 original topics, 0 matches')

    with journal(old, org) as (reopened, _):
        require(reopened.read(note['id']) == note and reopened.read(other['id']) == other)
        note = append(reopened, note, 'clear')
        note = append(reopened, note, 'removeOption', option='方案甲')
        require(not note['selected'] and not note['options'] and note['pins'])
        require(len(reopened.read(other['id'])['reminderMatches']) == 1)
        print('cleared choice and removed option: explicit reminder remains active in original partition')
        note = append(reopened, note, 'revise', text='另一方向')
        require(not note['pins'] and not reopened.read(other['id'])['reminderMatches'])
        require(note['original'] == '演练原话' and note['outcomes'][0]['text'] == '仅供演练的反馈')
        note = append(reopened, note, 'withdraw')
        require(note['history'][2]['text'] == '撤回材料' and note['outcomes'])
        print('restart: both topics identical; revision: inactive pin, prior original and outcome still present')
        print('withdraw: retracted evidence still in history, prior feedback still in outcomes')
        (old / 'DELIBERATIONS_REVOKED').touch()
        try:
            reopened.read(note['id'])
        except Refusal:
            print('discussion grant withdrawn: read refused')
        else:
            raise AssertionError('revocation ignored')

    archived, restored = base / 'archive', base / 'new-organization'
    saved = backup(org, archived)
    require('仅供演练的反馈' not in (archived / FILE).read_text())
    require({'notes', 'topics'}.isdisjoint(saved['counts']))
    recovered = restore(archived, restored, saved['sha256'])
    require(recovered['organization'] != json.loads((org / 'organization.json').read_bytes()))
    with journal(base / 'fresh', restored) as (fresh, others):
        require(members == others and len(members) == 7 and not fresh.read('')['items'])
        print('member archive: 7 founder ids unchanged, new org id, 0 discussion topics')

    moved = base / 'moved-workspace'
    (base / 'separate').rename(moved)
    try:
        with closing(open_project(moved, project, OBJECTIVE, organization=org)):
            raise AssertionError("moved workspace reopened")
    except Refusal as exc:
        require('UNAUTHORIZED_PLAN' in str(exc))
        print('workspace path changed, original project and organization unchanged: UNAUTHORIZED_PLAN')
    require(not list(base.rglob('meta.json')) and not list(base.rglob('*.sig')))
    print('0 goal metadata files, 0 signatures')


if __name__ == '__main__':
    sys.path.insert(0, str(Path(__file__).resolve().parents[3] / 'backend'))
    os.umask(0o077)
    with TemporaryDirectory(dir=Path.cwd()) as folder:
        temp = Path(folder)
        os.environ.update(HOME=folder, TMPDIR=folder, CONSOLE_DATA_DIR=str(temp / 'data'),
                          GENAI_SPANS_DB=str(temp / 'spans.sqlite3'),
                          STAGE_E_MODEL_ALLOW_PAID='0', STAGE_E_MODEL_ROUTE_FILE='')
        probe(temp)
