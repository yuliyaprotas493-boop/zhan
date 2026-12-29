"""Recheck the sealed controls on a fresh independent 87f4447 bundle."""
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import zipfile

D = Path(__file__).resolve().parent
A = D.parent / 'round22-audit'
R = Path('/opt/zhan-history/site-09')
T = Path('/tmp/sealed25')
K = R / 'zhan-v9-3f44a5f'
PACKAGE = '3fee44d52f1207bbc3d3d1c83219864fa1d24bb584eeea2afa533c0dae0c0c02'
SERVICE = '3f44a5f43d927a519e400240c518dd72523f984c'
BASE = '87f44477a7b50bc913c79439b01b572b52e7801b'


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def package(bundle, revision):
    root = bundle.parent / 'zhan-local'
    manifest = json.loads((root / 'manifest.json').read_bytes())
    assert manifest['revision'] == revision
    assert {str(file.relative_to(root)) for file in root.rglob('*') if file.is_file()} == {
        *manifest['sha256'], 'manifest.json'
    }
    with zipfile.ZipFile(bundle) as z:
        assert len(z.namelist()) == len(set(z.namelist())) == len(manifest['sha256']) + 1
        assert set(z.namelist()) == {'zhan-local/' + k for k in [*manifest['sha256'], 'manifest.json']}
        for name in z.namelist():
            assert name.startswith('zhan-local/') and z.read(name) == (bundle.parent / name).read_bytes()
    for name, value in manifest['sha256'].items():
        assert sha(root / name) == value
    print(revision, sha(bundle), len(manifest['sha256']), 'files and manifest matched')


def sealed(n, case):
    frozen = D.parent / 'round22/frozen/field21-23-precommit.log'
    anchors = {Path(p).parts[-2:]: h for h, p in (s.split() for s in frozen.read_text().splitlines())}
    for name in ['wish.txt', 'SHA256SUMS']:
        assert sha(case / name) == anchors['field' + n, name]
    for row in (case / 'SHA256SUMS').read_text().splitlines():
        h, name = row.split()
        assert (case / name).resolve().is_relative_to(case)
        assert sha(case / name) == h


def negative(n):
    case = A / ('blind' + n)
    sealed(n, case)
    repo = T / ('baseline-' + n)
    repo.mkdir()
    for name in ['check.py', 'localui.py']:
        shutil.copyfile(case / name, repo / name)
    out = case / 'isolated'
    if out.exists():
        out = repo / 'replay'
    out.mkdir()
    proc = subprocess.run([sys.executable, '-B', D / 'childwatch.py', sys.executable, '-B',
                           'check.py', T / 'zhan-local', out],
                          cwd=repo, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    (out / 'original.log').write_bytes(proc.stdout)
    (out / 'exit').write_text(str(proc.returncode) + '\n')
    assert proc.returncode == 1 and proc.stdout.strip() == (case / 'evidence/FAIL.txt').read_bytes().strip()
    for image in sorted((case / 'evidence').glob('*.png')):
        print(n, image.name, sha(out / image.name), 'identical', sha(out / image.name) == sha(image))
    print(n, proc.returncode, proc.stdout.decode().strip())


if __name__ == '__main__':
    if not __debug__:
        raise SystemExit('assertions required')
    os.environ.pop('PYTHONPATH', None)
    bundle = K / (K.name + '.zip')
    assert sha(bundle) == PACKAGE
    package(bundle, SERVICE)
    package(T / 'original.zip', BASE)
    for number in ['21', '22', '23']:
        negative(number)
