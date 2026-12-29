"""Offline archive checks. This never launches a browser or submits a goal."""
from frozen import A, D, REV, HASH, SERVICE, PACKAGE, sealed, sha

if not __debug__:
    raise SystemExit('assertions required')

logs = (D / 'frozen.log').read_text()
for label, rev, blob, code, counts in [('previous', SERVICE, PACKAGE, 1, [2,4,6]),
                                       ('repaired', REV, HASH, 0, [2,3,5])]:
    assert f'{rev} {blob} 223 files and manifest matched' in logs
    for n, count in zip(['21','22','23'],counts):
        case = A / ('blind'+n)
        sealed(n, case)
        t = D / label / n
        assert (t / 'exit').read_text().strip() == str(code)
        output = (t / 'console.log').read_text()
        assert f"{label} {n} check.py {sha(case / 'check.py')}\n{code} {output}" in logs
        assert len(list(t.glob('*.png'))) == count
        if code:
            assert output.strip() == (case / 'evidence/FAIL.txt').read_text().strip()
        else:
            assert output.endswith('PASS\n')
        print(label, n, 'exit', code, 'screenshots', count)
touch = (D / 'touch.log').read_text()
assert touch.count('Draft retained, task count 0, writes [] page errors 0') == 2
assert touch.endswith('PASS\n')
themes = (D / 'theme.log').read_text()
assert 'restart dark system light theme dark saved dark' in themes
assert 'restart paper system dark theme paper saved paper' in themes
assert 'restart light system dark theme light saved light' in themes
assert 'same-origin upgrade without prior user choice system dark theme light saved light' in themes
assert themes.endswith('Observed retained legacy light preference. No post-connection writes.\n')
print('Touch and theme records present, including legacy preference limitation.')
upgrade = (D / 'upgrade.log').read_text()
assert 'Before upgrade ./assets/stage-e-genui-e-AjPyC6.js' in upgrade
assert 'After upgrade ./assets/stage-e-genui-izwH0a-2.js' in upgrade
assert 'same-origin upgrade without prior user choice system dark theme light saved light' in upgrade
from PIL import Image
for path in (D / 'repaired/23').glob('*.png'):
    with Image.open(path) as frame:
        assert frame.getpixel((50,300)) == frame.getpixel((1230,300)) == (246,242,234)
print('Confirmed same-origin asset switch and unchanged desktop side margins.')
