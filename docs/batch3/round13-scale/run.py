"""Serial projects in isolated short-lived processes. Linux, Python, psutil and local Rust."""
import argparse
from hashlib import sha256
import json
import os
from pathlib import Path
import platform
import subprocess
import sys
from tempfile import TemporaryDirectory
import time


HERE = Path(__file__).resolve().parent
VERSION = "6c691a79b621ae2d115d6f2e81f41da40e46e083"
FILE_BYTES = 4 * 1024 * 1024
SIZES = [16, 32, 64, 128, 256]
BINS = {"core":"console-core", "genkernel":"genkernel", "runtime":"gen-runtime"}


def binary(repo, name):
    return repo / "backend" / (name + "-rust") / "target/release" / BINS[name]


def sample(n):
    return (n.to_bytes(4, "big") + bytes(range(252))) * (FILE_BYTES // 256)


def machine(repo):
    import psutil
    def version(cmd):
        return subprocess.check_output([cmd, "-V"], text=True).strip()

    def cgroup(name):
        p = Path("/sys/fs/cgroup") / name
        return p.read_text().strip() if p.exists() else None

    cpu = next(line.split(":")[1].strip() for line in Path("/proc/cpuinfo").read_text().splitlines()
               if line.startswith("model name"))
    return dict(version=VERSION, bytesPerFile=FILE_BYTES, rustc=version("rustc"), cargo=version("cargo"),
                python=platform.python_version(), psutil=psutil.__version__, kernel=platform.release(),
                arch=platform.machine(), cpu=cpu, affinity=len(os.sched_getaffinity(0)),
                cpuMax=cgroup("cpu.max"), memoryMax=cgroup("memory.max"),
                binarySHA256={k:sha256(binary(repo,k).read_bytes()).hexdigest() for k in BINS},
                rowFields="number station member invocation bridgeStartNs bridgeEndNs builtinUs sourceSHA256 receiptSHA256")


def project(repo, folder, offset, count):
    import psutil
    src = folder / "input"
    src.mkdir()
    for i in range(count):
        f = src / f"sample-{offset+i+1:03}.bin"
        f.write_bytes(sample(offset+i+1))
        f.chmod(0o400)
    src.chmod(0o500)
    env = dict(HOME=str(folder), TMPDIR=str(folder), PATH=os.environ["PATH"],
               CONSOLE_CORE_BIN=str(binary(repo,"core")), CONSOLE_DATA_DIR=str(folder / "data"),
               GENAI_SPANS_DB=str(folder / "spans.db"), STAGE_E_MODEL_ALLOW_PAID="0",
               STAGE_E_MODEL_ROUTE_FILE="")
    snapshots = []
    try:
        with subprocess.Popen([sys.executable, "-I", "-B", str(HERE / "project.py"), str(repo)],
                              cwd=folder, env=env) as proc:
            root = psutil.Process(proc.pid)
            while proc.poll() is None:
                begin = time.monotonic_ns()
                rss = processes = 0
                try:
                    for process in [root] + root.children(recursive=True):
                        try:
                            rss += process.memory_info().rss
                            processes += 1
                        except psutil.NoSuchProcess:
                            pass
                except psutil.NoSuchProcess:
                    break
                snapshots.append([begin, time.monotonic_ns(), rss, processes])
                time.sleep(.025)
            if proc.wait() != 0:
                raise RuntimeError("host failed")
    finally:
        src.chmod(0o700)
    result = json.loads((folder / "result.json").read_bytes())
    origin = result.pop("beginNs")
    observed = [[a-origin, rss, procs] for a,b,rss,procs in snapshots if origin <= a and b <= origin+result["endNs"]]
    result.update(rssPeak=max(observed, key=lambda r:r[1]), processPeak=max(observed, key=lambda r:r[2]),
                  samples=len(observed))
    assert len(result["rows"]) == count
    for number, *_, source_hash, receipt_hash in result["rows"]:
        assert sha256(sample(number+offset)).hexdigest() == source_hash
    return result


def main(repo, output):
    # Check the expected archive before labeling any run as this revision.
    sources = sorted(p for p in repo.rglob("*") if p.is_file() and "target" not in p.relative_to(repo).parts
                     and "__pycache__" not in p.relative_to(repo).parts and p.name != "Cargo.lock")
    manifest = b"".join(str(p.relative_to(repo)).encode() + b"\0" + sha256(p.read_bytes()).digest()
                        for p in sources)
    assert sha256(manifest).hexdigest() == "fc992e4c64ef3e6eb2401adf88827a70c9ca933befdee0a56b2607b08a4d8280"
    with output.open("x", encoding="utf-8") as stream:
        print(json.dumps(machine(repo)), file=stream, flush=True)
        for n in SIZES:
            for offset in range(0,n,64):
                with TemporaryDirectory() as scratch:
                    print("start", n, offset+1, flush=True)
                    data = project(repo, Path(scratch).resolve(), offset, min(n,64))
                    print(json.dumps(dict(size=n, offset=offset, **data), separators=(",",":")),
                          file=stream, flush=True)
                    print(n, offset+1, data["status"], round(data["endNs"]/1e9,3), "s", flush=True)


if __name__ == "__main__":
    if not __debug__:
        raise RuntimeError("Assertions are required")
    parser = argparse.ArgumentParser()
    parser.add_argument("repo", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    main(args.repo.resolve(), args.output)
