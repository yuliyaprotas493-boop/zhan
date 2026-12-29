"""Offline --check contract in a clean extracted kit, with no project or model."""
import argparse
from hashlib import sha256
import json
import os
from pathlib import Path
import shutil
import subprocess
from tempfile import TemporaryDirectory
from zipfile import ZipFile

from zhan_local_kit import build


# Run the extracted CLI with file writes, browser/service, network and engine
# processes forbidden. The sole permitted child is the pinned TS probe.
PROBE = r"""
from hashlib import sha256
import os, runpy, stat, sys
from pathlib import Path

def guard(event, args):
    if event == "open":
        name, _, flags = args
        if isinstance(name, int) and stat.S_ISFIFO(os.fstat(name).st_mode):
            return  # stdin pipe of the syntax probe
        if name != os.devnull and flags & (os.O_WRONLY|os.O_RDWR|os.O_CREAT|os.O_TRUNC|os.O_APPEND):
            raise AssertionError("write")
        if isinstance(name, str) and Path(name).name == ".owner":
            raise AssertionError("owner access")
    if event.startswith("socket.") or event in ("os.mkdir", "os.chmod", "os.utime", "os.remove",
                                                "os.rename", "os.system", "os.exec", "fcntl.flock"):
        raise AssertionError(event)
    if event == "subprocess.Popen":
        assert Path(args[0]).name == "node" and Path(args[1][-1]).name == "ts_preflight.cjs"

sys.addaudithook(guard)
if sys.argv[1] == "fixture":
    # Small temporary files in place of weights. Only the digest inputs to
    # the verifier change, in this test process. Never alter the extracted kit.
    sys.path.insert(0, str(Path("backend").resolve()))
    from stage_e import offline_assets as a
    a.FILES = {name:sha256(name.encode()).hexdigest() for name in a.FILES}
    a.MODEL_BYTES = len(a.MODEL.encode())
sys.argv = ["start.py", *sys.argv[2:]]
runpy.run_path("start.py", run_name="__main__")
"""


def snapshot(root):
    def stamp(path):
        s = path.lstat()
        return s.st_ino, s.st_size, s.st_mode, s.st_mtime_ns, s.st_ctime_ns
    return {p: stamp(p) for p in [root, *root.rglob("*")]}


def run(args):
    with TemporaryDirectory() as tmp:
        home = Path(tmp).resolve()
        archive = home/"kit.zip"
        print("临时包", build(args.root, archive))
        with ZipFile(archive) as z:
            z.extractall(home)
        kit = home/"zhan-local"
        engine, data = home/"engine", home/"new"
        source, reviewer = home/"samples", home/"public.json"
        source.mkdir()
        raw = b"export const notice = 'not shown';\n"
        src = source/"entry.ts"
        src.write_bytes(raw)
        public = dict(member="unit-test", instance="local", family="independent", public_key="11"*32)
        reviewer.write_text(json.dumps(public))
        node = shutil.which("node")
        assert node, "测试机需要可信 Node.js"
        options = ["--data", data, "--develop", engine, "--sample-dir", source, "--reviewer", reviewer]

        def check(*params, ok=True, fixture=False, compiler=False, cli=False, stdlib=False):
            before = snapshot(home)
            path = str(Path(node).resolve().parent) if compiler else str(home/"no-node")
            env = dict(HOME=str(home), LANG="C.UTF-8", PATH=path)
            command = [args.python, "start.py"] if cli else [
                args.python, "-IBS" if stdlib else "-IB", "-c", PROBE, "fixture" if fixture else "real"]
            proc = subprocess.run([*command, "--check", *params], cwd=kit, env=env, capture_output=True,
                                  text=True, timeout=40)
            msg = proc.stdout + proc.stderr
            assert snapshot(home) == before, "检查改变了文件、目录或权限"
            assert (proc.returncode == 0) == ok and "Traceback" not in msg, msg
            for private in (str(home), "not shown", public["public_key"], "unit-test"):
                assert private not in msg, "输出包含原文、身份或路径"
            return msg

        default = check("--browser", cli=True)
        assert "仅讨论" in default or "讨论" in default
        assert "--develop" in default and "--reviewer" in default and "没有独审" in default
        assert "只读" in check(stdlib=True)
        assert "演练材料" in check("--compare-costs", "--data", data)
        assert "cryptography" in check(*options, stdlib=True, ok=False)
        assert "--proposal-calls" in check(*options, "--proposal-calls", "65", ok=False)
        assert "--data" in check("--develop", engine, ok=False)
        assert "--reviewer" in check(*options[:-2], ok=False)
        assert "默认" in check(*options[:-1], kit/"reviewer6.json", ok=False)
        for bad in (dict(public, family="qwen"), dict(public, public_key="bad"), dict(public, extra="x")):
            reviewer.write_text(json.dumps(bad))
            assert "独立审查员" in (msg := check(*options, ok=False)) or "公钥" in msg or "公开身份" in msg
        reviewer.write_text(json.dumps(public))
        src.write_bytes(b"\x00")
        assert "UTF-8" in check(*options, ok=False)
        src.write_bytes(raw)
        link = source/"alias"
        link.symlink_to(src)
        assert "样例" in check(*options, ok=False)
        link.unlink()
        missing = check(*options, ok=False, compiler=True)
        assert "引擎" in missing and "语法预检工具可用" in missing and "不代表有人接单" in missing

        # Build an inert fixture outside the package using *only* the names
        # from the bundled verifier. Real mode must still reject these bytes.
        inventory = subprocess.check_output([args.python, "-IBS", "-c",
            "import json,sys;sys.path.insert(0,'backend');from stage_e import offline_assets as a;"
            "print(json.dumps([list(a.FILES),a.BINARY,a.MODEL,a.FINGERPRINT]))"], cwd=kit, text=True)
        names, binary, model, fingerprint = json.loads(inventory)
        (engine/"bin").mkdir(parents=True)
        for name in names:
            (engine/name).write_bytes(name.encode())
        (engine/binary).chmod(0o500)
        assert "未通过核验" in check(*options, ok=False)
        ready = check(*options, "--proposal-calls", "7", fixture=True)
        assert "上限为 7 次" in ready and "未预检" in ready and "未试运行模型" in ready
        assert "去掉 --check" in check(*options, fixture=True, compiler=True)
        # A deliberately minimal sealed input fixture, not a live organization.
        old = home/"old"
        old.mkdir(mode=0o700)
        work = old/"work"
        (work/"records").mkdir(parents=True)
        (work/".owner").touch()  # Presence only. The audit hook rejects reading it.
        (old/"organization").mkdir()
        (old/"organization/organization.json").touch()
        (old/"trial-reviewer.json").write_bytes(reviewer.read_bytes())
        (old/"samples").mkdir()
        (old/"samples/entry.ts").write_bytes(raw)
        hashes = {"entry.ts": sha256(raw).hexdigest()}
        (old/"trial-samples.sha256").write_text(sha256(json.dumps(hashes).encode()).hexdigest())
        scope = dict(org_id="temp", project_id="unit", project_root_digest="f"*64)
        policy = dict(version=1, engine=fingerprint, files=4, calls=7, steps=35,
                      reviewer=sha256(json.dumps(public, sort_keys=True, separators=(",", ":")).encode()).hexdigest())
        plan = dict(**scope, objective="在受权项目副本中拟定并验证软件改动", development=policy,
                    inventory=[dict(path=k, sha256=v) for k,v in hashes.items()])
        authority = dict(reviewer=public, rehearsal=True, manageSeats=scope, deliberations=scope,
                         development=dict(scope=scope, policy=policy))
        record = json.dumps(["plan", plan]).encode()
        ref = sha256(record).hexdigest()
        (work/"order.json").write_text(json.dumps(ref))
        (work/"records"/ref).write_bytes(record)
        (work/"authority.json").write_text(json.dumps(authority))
        resume = ["--data", old, "--develop", engine, "--proposal-calls", "7"]
        assert "去掉 --check" in check(*resume, fixture=True)
        assert "同一引擎" in check(*resume[:-1], "8", fixture=True, ok=False)
        assert "--sample-dir" in check(*resume, "--sample-dir", source, fixture=True, ok=False)
        (old/"samples/entry.ts").write_bytes(b"changed")
        assert "变化" in check(*resume, fixture=True, ok=False)
        (work/"DEVELOPMENT_REVOKED").touch()
        assert "撤回" in check(*resume, fixture=True, ok=False)
        (engine/model).write_bytes(b"a" * len(model.encode()))
        assert "未通过核验" in check(*options, fixture=True, ok=False)
        assert not data.exists()
        (kit/"backend/stage_e/ts_preflight.cjs").write_bytes(b"damaged")
        assert "重新解压" in check(*options, ok=False)
        print("只读检查覆盖默认、新建、缺件、签署身份限制、源码、预算、引擎和语法工具，未执行模型。")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--python", default="/usr/bin/python3")
    run(parser.parse_args())
