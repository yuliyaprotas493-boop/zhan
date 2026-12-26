#!/usr/bin/env python3
"""Measure file data, metadata, kernel copy and independent byte/isolation checks."""
import fcntl
import json
from pathlib import Path
import runpy
import sys
import tempfile
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))
from performance.fd_pair import fd_pair
from performance.measure import hardware


def probe():
    with tempfile.TemporaryFile() as src, tempfile.TemporaryFile() as dst:
        src.write(b"0"*16384)
        src.flush()
        try:
            fcntl.ioctl(dst, 0x40049409, src.fileno())
        except OSError as e:
            return {"supported": False, "errno": e.errno}
        dst.seek(0)
        return {"supported": dst.read() == b"0"*16384}


def main():
    app = runpy.run_path(str(Path(__file__).with_name("benchmark-batch2-e-io-load.py")))
    compare = app["workspace_sample"]
    print(json.dumps(dict(hardware=hardware(), reflink=probe())), flush=True)
    failures = 0
    for count, size in ((16, 1024), (256, 16384), (1024, 4096), (8, 2097152)):
        with tempfile.TemporaryDirectory() as tmp:
            src = Path(tmp)
            for i in range(count):
                p = src / f"d{i%8}/{i}"
                p.parent.mkdir(exist_ok=True)
                p.write_bytes(bytes([i%251])*size)

            def run(dest, mode):
                if mode == "prior":
                    return compare(src, dest, "pair", count, size)

                def build(source, a, b, *, ignore, kernel_threshold):
                    return fd_pair(source, a, b, ignore=ignore, mode=mode)

                with patch.dict(compare.__globals__, copy_pair=build):
                    return compare(src, dest, "pair", count, size)

            failures += app["series"]("workspace", count, size, ["prior", "stream", "range"], run)
    return bool(failures)


if __name__ == "__main__":
    sys.exit(main())
