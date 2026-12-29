"""Check first-start recovery in a freshly extracted Linux kit, without a model."""
import argparse
import os
from pathlib import Path
import select
import signal
import socket
import subprocess
from tempfile import TemporaryDirectory
from zipfile import ZipFile

from zhan_local_kit import build


def run(root, python):
    with TemporaryDirectory() as folder, socket.socket() as listener:
        home = Path(folder).resolve()
        archive = home / "kit.zip"
        print("临时包", build(root, archive))
        with ZipFile(archive) as z:
            z.extractall(home)
        listener.bind(("127.0.0.1", 0))
        listener.listen()
        port = str(listener.getsockname()[1])
        options = dict(cwd=home / "zhan-local", env=dict(HOME=str(home), PATH=os.defpath, LANG="C.UTF-8"),
                       stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        command = [python, "-ISB", "start.py"]

        def attempt(*args, ok):
            result = subprocess.run([*command, *args], timeout=12, **options)
            output = result.stdout + result.stderr
            assert (result.returncode == 0) == ok and "Traceback" not in output
            assert "#launch=" not in output and str(home) not in output
            return output

        costs = attempt("--check", "--compare-costs", "--data", home / "prices", ok=True)
        assert "按预算比较方案总成本" in costs and "查重" not in costs and not (home / "prices").exists()
        source = home / "examples"
        source.mkdir()
        (source / "copy.txt").write_text("example")
        for custom in (False, True):
            data = home / ("trial" if custom else ".local/share/zhan-trial")
            resume = ["--data", data] if custom else []
            first = [*resume, "--sample-dir", source] if custom else []
            msg = attempt(*first, "--port", port, ok=False)
            assert f"端口 {port} 已被占用" in msg and "python3 start.py --port 0" in msg
            if custom:
                assert "--data" in msg and "无需再指定 --sample-dir" in msg
                source.rename(home / "moved")
                assert "去掉 --sample-dir" in attempt("--check", *first, ok=False)
            order = data / "work/order.json"
            before = order.read_bytes()
            assert "查重和校验清单" in attempt("--check", "--data", data, ok=True)
            # Keep the original port occupied. No browser, credentials or orders needed.
            proc = subprocess.Popen([*command, "--port", "0", *resume], **options)
            try:
                assert select.select([proc.stdout], [], [], 12)[0]
                line = proc.stdout.readline()
                assert line.startswith("http://127.0.0.1:") and f":{port}/" not in line
            finally:
                if proc.poll() is None:
                    proc.send_signal(signal.SIGINT)
                proc.communicate(timeout=10)
            assert proc.returncode == 0 and order.read_bytes() == before
        print("报价检查、默认与自选演练端口冲突后重开通过。原演练记录未替换。")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", required=True, type=Path)
    parser.add_argument("--python", default="/usr/bin/python3")
    args = parser.parse_args()
    run(args.root, args.python)
