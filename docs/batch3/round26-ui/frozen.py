"""Recheck the same three sealed controls after a product-side change."""
import os
from pathlib import Path
import subprocess
import sys
import tempfile

D = Path(__file__).resolve().parent
V = D.parent / 'round25-blind'
sys.path.insert(0, str(V))
from negative import A, SERVICE, PACKAGE, R, sha, package, sealed

REV = '2caac5f72b34bbeb56d12eb0b92aa93cd349ca11'
HASH = 'eb065d4cb2eafcd45f0099b4e393ad40f411cbf4ce202695d7acc95bf2aafe9e'
WATCH = [sys.executable, '-B', V / 'childwatch.py', sys.executable, '-B']


def unpack(tmp, revision=REV, checksum=HASH):
    name = 'zhan-v9-' + revision[:7]
    src = R / name / (name + '.zip')
    assert sha(src) == checksum
    dest = Path(tmp) / src.name
    dest.write_bytes(src.read_bytes())
    assert sha(dest) == checksum
    subprocess.run(['unzip', '-q', dest], cwd=tmp, check=True)
    package(dest, revision)
    return Path(tmp) / 'zhan-local'


def controls(out, label, revision, checksum):
    with tempfile.TemporaryDirectory() as tmp:
        kit = unpack(tmp, revision, checksum)
        for n in ('21', '22', '23'):
            original = A / ('blind' + n)
            sealed(n, original)
            dest = out / label / n
            dest.mkdir(parents=True)
            print(label, n, 'check.py', sha(original / 'check.py'), flush=True)
            r = subprocess.run([*WATCH, original / 'check.py', kit, dest],
                               cwd=tmp, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
            (dest / 'console.log').write_bytes(r.stdout)
            (dest / 'exit').write_text(str(r.returncode) + '\n')
            print(r.returncode, r.stdout.decode(), end='')
            sealed(n, original)


if __name__ == '__main__':
    if not __debug__:
        raise SystemExit('assertions required')
    os.environ.pop('PYTHONPATH', None)
    out = Path(sys.argv[1]).resolve()
    controls(out, 'repaired', REV, HASH)
    controls(out, 'previous', SERVICE, PACKAGE)
