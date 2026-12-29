"""Keep first-run batching, workload, clocks, resource samples and checks identical."""
import argparse
from hashlib import sha256
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "round13-scale"))
import run as frozen


def measure(repo, output):
    sources = sorted(p for p in repo.rglob("*") if p.is_file() and "target" not in p.relative_to(repo).parts
                     and "__pycache__" not in p.relative_to(repo).parts and p.name != "Cargo.lock")
    manifest = b"".join(str(p.relative_to(repo)).encode() + b"\0" + sha256(p.read_bytes()).digest()
                        for p in sources)
    assert sha256(manifest).hexdigest() == "5124e9f8943898a99efadc7301541c439c18013d9e4032a3a8b9a6b9de88741d"
    # Only benchmark parameters. The worker and product code retain their original behavior.
    frozen.HERE = HERE
    frozen.VERSION = "3218c9dcc93fc50723034797573a5d7cb3512d4c"
    machine = frozen.machine(repo)
    machine["spanFields"] = "runtimePid receivedNs startedNs endedNs finishedNs finishedAtMs"
    with output.open("x") as stream:
        print(json.dumps(machine), file=stream, flush=True)
        for n in frozen.SIZES:
            for offset in range(0,n,64):
                with TemporaryDirectory() as tmp:
                    data = frozen.project(repo, Path(tmp).resolve(), offset, min(n,64))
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
    measure(args.repo.resolve(), args.output)
