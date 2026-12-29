"""Run the frozen worker unchanged, then inspect its original receipts after close."""
from hashlib import sha256
import json
from pathlib import Path
import re
import sys
import time


def scope():
    # Independent Python reconstruction. Only the digest leaves this process.
    assert time.get_clock_info("monotonic").implementation == "clock_gettime(CLOCK_MONOTONIC)"
    boot = Path("/proc/sys/kernel/random/boot_id").read_text().strip()
    ns = Path("/proc/thread-self/ns")
    pid = re.fullmatch(r"pid:\[(\d+)\]", str((ns/"pid").readlink()))[1]
    try:
        clock = re.fullmatch(r"time:\[(\d+)\]", str((ns/"time").readlink()))[1]
    except FileNotFoundError:
        for file in (ns/"time_for_children", ns.parent/"timens_offsets"):
            try:
                file.lstat()
            except FileNotFoundError:
                continue
            raise ValueError("Incomplete clock metadata")
        clock = "global"
    return sha256(f"builtin-v1/{boot}/{pid}/{clock}".encode()).hexdigest()


def capture():
    path = Path("result.json")
    result = json.loads(path.read_bytes())
    origin = result["beginNs"]
    raw = {p.stem:p for p in Path("work/private").glob("units/*/runtime/receipts/*.json")}
    expected = scope()
    spans = {}
    for row in result["rows"]:
        iid = row[3]
        body = raw.pop(iid).read_bytes()
        assert sha256(body).hexdigest() == row[-1]
        receipt = json.loads(body)
        assert receipt["status"] == "succeeded" and not receipt.get("replayed")
        assert receipt["invocationId"] == iid and receipt["output"] == row[-2]
        assert receipt["capabilityId"] == "fn.sha256" and receipt["sandbox"] == "in_process_confined"
        span = receipt["builtinTiming"]
        assert span["clock"] == "CLOCK_MONOTONIC" and span["scope"] == expected
        stamps = [span[k] for k in ("receivedNs","startedNs","endedNs","finishedNs")]
        assert all(type(x) is str and re.fullmatch("[0-9]+", x) for x in stamps)
        recv,start,end,finish = map(int, stamps)
        assert origin+row[4] <= recv <= start < end <= finish <= origin+row[5]
        spans[iid] = [span["runtimePid"], *stamps, receipt["finishedAtMs"]]
    assert not raw
    result.update(originNs=str(origin), scope=expected, clock="CLOCK_MONOTONIC", spans=spans)
    path.write_text(json.dumps(result))


if __name__ == "__main__":
    if not __debug__:
        raise RuntimeError("Assertions are required")
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "round13-scale"))
    import project as frozen
    frozen.main(Path(sys.argv[1]), Path.cwd() / "input")
    capture()
