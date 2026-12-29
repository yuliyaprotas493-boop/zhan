"""Build a static reader for one public rehearsal. No live workspace input."""
import argparse
from base64 import b64encode
from hashlib import sha256
import json
from pathlib import Path
import runpy

HERE = Path(__file__).resolve().parent
R14 = HERE.parent / 'round14'
# The entire reader payload is pinned, including photos outside the signed requests.
PIN = '89c5f958530769560a8ef537494506e2dc307233d6f799d9fa0437d929074f4b'
REPORTS = ('HANDOVER.json', 'DUPLICATES.json', 'SHA256SUMS')
SOURCES = ('交接/方向-副本.md', '交接/访谈.csv', '研发/方向.md', '研发/访谈表.csv', '说明.txt')
PHOTOS = {
    '14': ['browser/390-' + p for p in ('delivery', 'wish', 'choice')],
    '13': ['wish', 'opening', 'conflict', 'resumed'],
    '11': ['directory', 'paused', 'tenure', 'work', 'link'],
}


def read(name, chapter='14'):
    path = HERE.parent / ('round' + chapter) / 'evidence' / name
    if path.resolve() != path or not path.is_file() or path.stat().st_size > 300_000:
        raise ValueError('无法读取指定演练材料')
    return path.read_bytes()


def encoded(name, chapter='14'):
    return b64encode(read(name, chapter)).decode('ascii')


def pinned(name, digest):
    raw = read(name)
    if sha256(raw).hexdigest() != digest:
        raise ValueError('演练索引不符')
    return json.loads(raw)


def collect():
    meta = pinned('goal.json', 'c0a5707810bf373e630422cc5f4d88761a4ce213c925b525c8b3e9999b15fae1')
    packet = pinned('packet.json', '916aadc8403476b55f27f76997441b74ea8e59e14fb17bb72d2d77f0c6cb43dd')
    if b'Browser closed. Status running receipts 0' not in read('browser.log').splitlines():
        raise ValueError('缺少关闭浏览器时的记录')
    goal, = packet['goals']
    history = {r['unit_id']: r for r in meta['history']}
    units = []
    for unit in goal['units']:
        record = history[unit['unit']]
        versions = []
        for v in unit['versions']:
            ref = v['request']
            versions.append(dict(ref=ref, current=v['current'], body=encoded(f'review/{ref}.json'),
                                 signature=encoded(f'review/{ref}.sig')))
        units.append(dict(name=unit['unit'], history=record['verification']['history_ref'],
                          receipt=encoded('receipts/' + record['invocation_id'] + '.json'), versions=versions))
    return dict(quote=meta['text'], goal=goal['goal'], plan=goal['plan'], units=units,
                reviewer=json.loads(read('review/reviewer.json')),
                sources={p: encoded('input/' + p) for p in SOURCES},
                reports={p: encoded('browser/' + p) for p in REPORTS},
                photos={c: [encoded(p + '.png', c) for p in paths] for c, paths in PHOTOS.items()})


def serialize(data):
    return json.dumps(data, ensure_ascii=False, sort_keys=True, separators=(',', ':')).replace('<', r'\u003c')


def render():
    payload = serialize(collect())
    if sha256(payload.encode()).hexdigest() != PIN:
        raise ValueError('演练材料有变，请核对原件')
    runpy.run_path(str(R14 / 'verify.py'))['verify']()
    script = (HERE / 'book.js').read_text(encoding='utf-8').replace('@pin@', PIN)
    script_digest = b64encode(sha256(script.encode()).digest()).decode('ascii')
    html = (HERE / 'book.html.in').read_text(encoding='utf-8')
    css = (HERE / 'book.css').read_text(encoding='utf-8')
    return (html.replace('@script_digest@', script_digest).replace('@style@', css)
            .replace('@script@', script).replace('@data@', payload).encode())


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description='生成单文件离线验收册')
    parser.add_argument('--output', required=True, type=Path, help='新的 HTML 文件路径')
    output = parser.parse_args().output
    raw = render()
    with output.open('xb') as file:
        file.write(raw)
    print(sha256(raw).hexdigest(), output)
