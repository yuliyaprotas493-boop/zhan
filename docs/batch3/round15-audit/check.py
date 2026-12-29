"""Independent CLI and loopback checks. Run with three previously verified, local ZIP files."""
from contextlib import contextmanager, closing
from hashlib import sha256
from http.client import HTTPConnection
import json
import os
from pathlib import Path
import re
import select
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
import time
from zipfile import ZipFile


def digest(blob):
    return sha256(blob).hexdigest()


def extract(archive, target):
    with ZipFile(archive) as z:
        z.extractall(target)
    kit = target / "zhan-local"
    revision = json.loads((kit / "manifest.json").read_bytes())["revision"]
    print("zip", revision, digest(archive.read_bytes()))
    return kit


@contextmanager
def launch(kit, home, data, *args, refuse=False):
    cmd = [sys.executable, "-I", "-B", "start.py", "--port", "0"]
    if data:
        cmd.extend(["--data", data])
    env = dict(HOME=str(home), PATH="/usr/bin:/bin", LANG="C.UTF-8")
    proc = subprocess.Popen(cmd + list(args), env=env, cwd=kit, stdout=subprocess.PIPE,
                            stderr=subprocess.PIPE)
    try:
        assert select.select([proc.stdout], [], [], 15)[0], "startup timed out"
        banner = proc.stdout.readline().decode()
        if refuse:
            assert not banner, "unexpected start"
            assert proc.wait(5) != 0
            message = proc.stderr.read().decode()
            assert message.strip() and "Traceback" not in message and str(home) not in message
            yield message
            return
        if not banner:
            raise AssertionError(proc.stderr.read().decode())
        port = int(re.match(r"http://127[.]0[.]0[.]1:(\d+)/", banner).group(1))
        owner = json.loads((data / "work/.owner").read_bytes())

        def api(path, body=None, expected=200):
            headers = {"Origin": f"http://127.0.0.1:{port}", "Authorization": "Bearer " + owner,
                       "Content-Type": "application/json"}
            with closing(HTTPConnection("127.0.0.1", port, timeout=10)) as conn:
                conn.request("GET" if body is None else "POST", "/api/stage-e" + path,
                             None if body is None else json.dumps(body), headers)
                resp = conn.getresponse()
                assert resp.status == expected, (path, resp.status)
                return json.load(resp)
        yield api
    finally:
        if proc.poll() is None:
            proc.terminate()
        proc.wait(5)
        proc.stdout.close()
        proc.stderr.close()


def rejected(kit, home, data, *args):
    with launch(kit, home, data, *args, refuse=True) as message:
        return message


def old_data(old, new, home, discussions):
    data = home / "legacy"
    with launch(old, home, data) as api:
        listing = api("/workspaces")
        assert listing["inventorySize"] == 3
        view = api("/goals", dict(text=listing["approvedObjective"], requestId="legacy"))
        assert view["status"] == "awaiting_review"
    work = data / "work"
    keys = (work / "authority.json", work / "order.json", work / ".owner", data / "trial-reviewer.json")
    receipts = {p: p.read_bytes() for p in work.glob("private/units/*/runtime/receipts/*.json")}
    assert len(receipts) == 3
    baseline = [digest(p.read_bytes()) for p in keys]
    rejected(new, home, data, "--sample-dir", home)
    with launch(new, home, data) as api:
        info = api("/workspaces")
        assert bool(info.get("deliberations")) == discussions
        assert not info.get("handoverObjective")
        assert info["inventorySize"] == 3
        assert api("/workspaces/" + view["id"])["status"] == "awaiting_review"
        api("/intent-preview", {"text": "请帮我检查这些文件，准备交接"}, 403)
    assert [digest(p.read_bytes()) for p in keys] == baseline
    assert not (data / "trial-samples.sha256").exists()
    assert receipts == {p: p.read_bytes() for p in work.glob("private/units/*/runtime/receipts/*.json")}
    assert not list(work.glob("private/review-requests/*.sig"))
    print("legacy reopen unchanged, no new grant, discussions", discussions)


def invalid_samples(kit, home):
    data = home / "must-not-exist"
    source = home / "samples"
    source.mkdir()
    rejected(kit, home, None, "--sample-dir", source)
    assert not (home / ".local/share/zhan-trial").exists()
    hidden = home / ".hidden"
    hidden.mkdir()
    (hidden / "example.txt").write_text("public")
    alias = home / "alias"
    alias.symlink_to(hidden, target_is_directory=True)
    for path in (home, kit, data, hidden, alias, source):
        rejected(kit, home, data, "--sample-dir", path)
        assert not data.exists()
    (source / "readme").write_text("ordinary sample")
    rejected(kit, home, source / "output", "--sample-dir", source)
    assert not (source / "output").exists()
    for name in (".hidden", "bad\nname", "bad\x7fname", "bad\u0085name", "bad\u2028name", "bad\u2029name",
                 "x" * 241, "target", "__GOALID__", "node_modules", "foo.pyc"):
        p = source / name
        p.write_text("ordinary")
        rejected(kit, home, data, "--sample-dir", source)
        assert not data.exists()
        p.unlink()
    item = source / "bad"
    for create in (lambda: item.symlink_to("readme"), lambda: item.hardlink_to(source / "readme"),
                   lambda: os.mkfifo(item)):
        create()
        rejected(kit, home, data, "--sample-dir", source)
        assert not data.exists()
        item.unlink()
    for count, size in ((100, 1), (1, 24*1024**2+1), (5, 20*1024**2)):
        with TemporaryDirectory(dir=home) as src:
            for i in range(count):
                with (Path(src) / str(i)).open("wb") as output:
                    output.truncate(size)
            rejected(kit, home, data, "--sample-dir", src)
            assert not data.exists()
    for i in range(512):
        (source / str(i)).mkdir()
    rejected(kit, home, data, "--sample-dir", source)
    assert not data.exists()
    print("preflight refusal, no data directory and no fallback")


def custom(kit, home):
    data, source = home / "private", home / "演练"
    (source / "嵌套").mkdir(parents=True)
    (source / "空目录").mkdir()
    files = {"嵌套/共享.txt": b"sample\n", "副本.txt": b"sample\n",
             "空文件": b"", "样本.bin": bytes(range(256))}
    for key, raw in files.items():
        (source / key).write_bytes(raw)
    with launch(kit, home, data, "--sample-dir", source) as api:
        assert api("/workspaces")["inventorySize"] == len(files)
    copy = data / "samples"
    assert {str(p.relative_to(copy)): p.read_bytes() for p in copy.rglob("*") if p.is_file()} == files
    for key, raw in files.items():
        assert (source / key).read_bytes() == raw
        assert not (copy / key).samefile(source / key)
    assert not (copy / "空目录").exists()
    assert all(p.stat().st_mode & 0o077 == 0 for p in (data, copy, *copy.rglob("*")))
    seal = data / "trial-samples.sha256"
    hashes = {k: digest(v) for k, v in files.items()}
    assert seal.read_text() == digest(json.dumps(hashes, sort_keys=True, ensure_ascii=False).encode())
    rejected(kit, home, data, "--sample-dir", source)
    alt = home / "other-reviewer.json"
    public = json.loads((kit / "reviewer6.json").read_bytes())
    public["member"] = "different-public-identity"
    alt.write_text(json.dumps(public))
    rejected(kit, home, data, "--reviewer", alt)
    shutil.rmtree(source)
    print("four independent private files; original removed")
    work = data / "work"
    with launch(kit, home, data) as api:
        listing = api("/workspaces")
        assert listing["inventorySize"] == 4 and listing["deliberations"]
        text = "请帮我检查这些文件，准备交接"
        preview = api("/intent-preview", dict(text=text))
        assert preview["objective"] == listing["handoverObjective"] and preview["files"] == 4
        cmd = dict(text=text, requestId="local", confirmation=preview["confirmation"])
        g = api("/goals", cmd)
        assert g["status"] == "running"
        goal = work / "goals" / g["id"]
        until = time.monotonic() + 15
        while time.monotonic() < until:
            m = json.loads((goal / "meta.json").read_bytes())
            if m["status"] == "awaiting_review":
                break
            time.sleep(0.05)
        assert m["status"] == "awaiting_review" and not m["modelCalls"]
        receipts = {p: p.read_bytes() for p in work.glob("private/units/*/runtime/receipts/*.json")}
        assert sorted(json.loads(raw)["output"] for raw in receipts.values()) == sorted(hashes.values())
        assert not list(work.glob("private/review-requests/*.sig"))
    for name in ("DELIBERATIONS_REVOKED", "GOVERNANCE_REVOKED"):
        (work / name).touch()
    with launch(kit, home, data) as api:
        assert not api("/workspaces").get("deliberations")
        api("/deliberations", expected=403)
        member = api("/constitution")["seats"][0]["founder"]
        assert api("/members/" + member)["office"] is None
        assert api("/workspaces/" + g["id"])["status"] == "awaiting_review"
    assert receipts == {p: p.read_bytes() for p in work.glob("private/units/*/runtime/receipts/*.json")}
    print("sealed replay awaiting review: four Rust hashes unchanged, separate revocations effective")
    for item in (seal, copy / "样本.bin"):
        old = item.read_bytes()
        item.write_bytes(b"x" * len(old))
        rejected(kit, home, data)
        assert item.read_bytes() == b"x" * len(old)
        item.write_bytes(old)
    extra = copy / "added"
    extra.write_text("example")
    rejected(kit, home, data)
    extra.unlink()
    (work / "REVOKED").touch()
    rejected(kit, home, data)
    print("modified seal, same-size change, added sample and global revocation refused")


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("Use Python without -O")
    with TemporaryDirectory() as folder:
        root = Path(folder)
        new, old12, old13 = [extract(Path(p), root / str(i)) for i, p in enumerate(sys.argv[1:])]
        for check in (lambda home: old_data(old12, new, home, False),
                      lambda home: old_data(old13, new, home, True),
                      lambda home: custom(new, home), lambda home: invalid_samples(new, home)):
            with TemporaryDirectory(dir=root) as home:
                check(Path(home))
