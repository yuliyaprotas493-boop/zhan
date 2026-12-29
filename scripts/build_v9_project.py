"""Build a V9 project ZIP from the current Git commit in a disposable clone."""
import argparse
from importlib.util import find_spec
import os
from pathlib import Path
import platform
import subprocess
import sys
from tempfile import TemporaryDirectory


ROOT = Path(__file__).resolve().parents[1]
CRATES = ("core-rust", "runtime-rust", "genkernel-rust", "text-editor-rust")


def rust_environment(work, crate):
    """Give local stage-e-json diagnostics a stable path outside the temporary checkout."""
    if crate not in ("runtime-rust", "genkernel-rust"):
        return None
    env = os.environ.copy()
    previous = env.get("CARGO_ENCODED_RUSTFLAGS")
    flags = previous.split("\x1f") if previous else env.get("RUSTFLAGS", "").split()
    flags.append(f"--remap-path-prefix={work}=/usr/src/zhan")
    env["CARGO_ENCODED_RUSTFLAGS"] = "\x1f".join(flags)
    return env


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, help="输出 ZIP 路径，默认写入仓库的上级目录")
    args = parser.parse_args()
    if sys.version_info < (3, 11) or platform.system() != "Linux" or platform.machine() != "x86_64":
        parser.error("此版需要 Linux x86_64 和 Python 3.11 或更新版本。")
    if find_spec("cryptography") is None:
        parser.error("运行包自检需要 Python 的 cryptography。请先在当前 Python 环境准备好该依赖。")
    if not (ROOT / ".git").exists():
        parser.error("需要 Git 检出的分支，请按仓库首页说明使用 git clone。")
    rev = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip()
    if subprocess.run(["git", "diff", "--quiet", rev, "--"], cwd=ROOT).returncode:
        parser.error("发现已跟踪文件的修改。请在干净的检出目录中构建。")
    target = (args.output or ROOT.parent / f"zhan-project-{rev[:8]}.zip").absolute()
    if not target.parent.is_dir() or target.exists() or target.is_symlink():
        parser.error("请指定已有目录下的新文件名。已有文件不会被覆盖。")
    print(f"正在从提交 {rev} 构建本机版", flush=True)
    with TemporaryDirectory(prefix="zhan-v9-build-") as tmp:
        work = Path(tmp) / "src"
        subprocess.run(["git", "clone", "--quiet", "--shared", "--no-checkout",
                        str(ROOT), str(work)], check=True)

        def run(*command, env=None):
            subprocess.run(command, cwd=work, check=True, env=env)

        run("git", "checkout", "--quiet", "--detach", rev)
        run("npm", "ci", "--ignore-scripts", "--no-audit", "--no-fund", "--prefer-offline")
        for crate in CRATES:
            folder = work / "backend" / crate
            # These crates use the standard library and a local path dependency only.
            flags = ["--locked"] if (folder / "Cargo.lock").exists() else []
            run("cargo", "build", "--release", "--offline", *flags, "--manifest-path",
                str(folder / "Cargo.toml"), "--target-dir", str(folder / "target"),
                env=rust_environment(work, crate))
        run("node_modules/.bin/tsc", "--noEmit")
        run("node_modules/.bin/vite", "build", "--config", "vite.stage-e-genui.config.ts")
        run("git", "diff", "--exit-code", "--stat", rev, "--")
        archive = Path(tmp) / "v9.zip"
        run(sys.executable, "-IB", "scripts/zhan_local_kit.py", "--project", "--root",
            str(work), "--output", str(archive))
        run("unzip", "-q", str(archive), "-d", tmp)
        run(sys.executable, "-IB", str(Path(tmp) / "zhan-project" / "start.py"), "check")
        with target.open("xb") as output:
            os.fchmod(output.fileno(), 0o600)
            output.write(archive.read_bytes())
        print(f"已校验并生成 {target}")


if __name__ == "__main__":
    main()
