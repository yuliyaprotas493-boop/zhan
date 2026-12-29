"""Explicitly assemble the offline engine in a new directory. Requires Linux/Python 3.11+."""
import argparse
import hashlib
import http.client
import io
import os
from pathlib import Path
import shutil
import stat
import sys
import tarfile
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, build_opener

HERE = Path(__file__).resolve().parent
KIT_FOLDER = "engine-setup"
PACKAGED = HERE.name == KIT_FOLDER and (HERE.parent / "manifest.json").is_file()
if PACKAGED:
    BASE = HERE.parent
elif HERE.parts[-3:] == ("docs", "batch3", "round22-engine"):
    BASE = HERE.parents[2]
else:
    BASE = HERE
sys.dont_write_bytecode = True
sys.path.insert(0, str(BASE / "backend"))
from stage_e import offline_assets as assets

ARCHIVE_URL = ("https://github.com/ggml-org/llama.cpp/releases/download/b13721/"
               "llama-b13721-bin-ubuntu-x64.tar.gz")
ARCHIVE_SIZE = 24831642
ARCHIVE_SHA = "c88b424a2f51751706c078811b5927c11c2d7d22b720678470d06caf86cad8ac"
MODEL_URL = ("https://huggingface.co/Qwen/Qwen3-4B-GGUF/resolve/"
             "bc640142c66e1fdd12af0bd68f40445458f3869b/Qwen3-4B-Q4_K_M.gguf")
CODER_URL = ("https://huggingface.co/Qwen/Qwen2.5-Coder-7B-Instruct-GGUF/resolve/"
             "13fb94bfda8c8cf22497dc57b78f391a9acb426a/qwen2.5-coder-7b-instruct-q4_k_m.gguf")
# Read the actual payload under each SONAME, never unpack links or arbitrary archive paths.
ORIGINAL = {
    "libggml-base.so.1": "libggml-base.so.1.3.0",
    "libggml.so.1": "libggml.so.1.3.0",
    "libllama.so.1": "libllama.so.1.2.0",
    "libllama-common.so.1": "libllama-common.so.1.2.0",
}


class Redirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        url = urlsplit(newurl)
        if (url.scheme != "https" or url.username is not None or url.port not in (None, 443)
                or url.hostname not in {"github.com", "release-assets.githubusercontent.com",
                                        "huggingface.co", "us.aws.cdn.hf.co", "cas-bridge.xethub.hf.co"}):
            raise ValueError("下载重定向不在官方地址清单内，请改用本地原件。")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def source(path, url):
    if path is None:
        response = build_opener(Redirect).open(url, timeout=90)
        if response.status != 200:
            response.close()
            raise ValueError("未收到完整下载，请改用本地原件。")
        return response
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    if not stat.S_ISREG(os.fstat(fd).st_mode):
        os.close(fd)
        raise ValueError("请提供普通文件。")
    return os.fdopen(fd, "rb")


def unpack(out, raw):
    if len(raw) != ARCHIVE_SIZE or hashlib.sha256(raw).hexdigest() != ARCHIVE_SHA:
        raise ValueError("运行库与指定的 b13721 原件不符。")
    with tarfile.open(fileobj=io.BytesIO(raw), mode="r:gz") as archive:
        for name in assets.FILES:
            if name in (assets.MODEL, "QWEN-LICENSE"):
                continue
            leaf = Path(name).name
            entry = archive.getmember("llama-b13721/" + ORIGINAL.get(leaf, leaf))
            if not entry.isreg():
                raise ValueError("运行库文件类型不符。")
            with archive.extractfile(entry) as src, (out / name).open("xb") as dst:
                shutil.copyfileobj(src, dst)
            (out / name).chmod(0o500 if name == assets.BINARY else 0o400)


def prepare(out, archive, model, *, download=False, coder=False):
    if (archive is None) != download or (model is None) != download:
        raise ValueError("请同时指定 --archive 和 --model，或单独选择 --download。")
    if os.path.lexists(out):
        raise ValueError("目标已存在，请换一个新目录。")
    out = out.absolute()
    if PACKAGED and out.is_relative_to(BASE):
        raise ValueError("引擎需要放在试用包之外，以免改动包内文件。")
    if out.parent.resolve(strict=True) != out.parent or ".." in out.parts:
        raise ValueError("请使用不含链接和上级跳转的目录。")
    with source(archive, ARCHIVE_URL) as src:
        raw = src.read(ARCHIVE_SIZE + 1)
    out.mkdir(mode=0o700)
    created = out.lstat()
    try:
        (out / "bin").mkdir(mode=0o700)
        unpack(out, raw)
        with (out / "QWEN-LICENSE").open("xb") as license_file:
            license_file.write((HERE / ("QWEN-CODER-LICENSE" if coder else "QWEN-LICENSE")).read_bytes())
        (out / "QWEN-LICENSE").chmod(0o400)
        print("正在准备模型并核对全部文件，请稍候。", flush=True)
        with source(model, CODER_URL if coder else MODEL_URL) as src, (out / assets.MODEL).open("xb") as dst:
            remaining = assets.CODER_MODEL_BYTES if coder else assets.MODEL_BYTES
            while remaining:
                block = src.read(min(remaining, 1024 * 1024))
                if not block:
                    raise ValueError("模型文件不完整。")
                dst.write(block)
                remaining -= len(block)
            if src.read(1):
                raise ValueError("模型文件长度不符。")
        (out / assets.MODEL).chmod(0o400)
        result = assets.verify(out)
        if result["fingerprint"] != (assets.CODER_FINGERPRINT if coder else assets.FINGERPRINT):
            raise ValueError("模型版本与所选版本不符。")
        return result
    except BaseException:
        if os.path.samestat(created, out.lstat()):
            shutil.rmtree(out)
        raise


def main():
    parser = argparse.ArgumentParser(allow_abbrev=False, description="准备本机离线模型，需要约 2.6 GB 或 4.8 GB 空闲空间。")
    parser.add_argument("--output", type=Path, required=True, help="尚不存在的新目录")
    parser.add_argument("--archive", type=Path, help="官方 llama.cpp b13721 Ubuntu x64 归档")
    parser.add_argument("--model", type=Path, help="与所选版本匹配的官方 GGUF 单文件原件")
    parser.add_argument("--coder", action="store_true", help="选用 Qwen2.5-Coder-7B-Instruct Q4_K_M，默认 Qwen3-4B Q4_K_M")
    parser.add_argument("--download", action="store_true", help="明确同意联网下载以上两份原件")
    args = parser.parse_args()
    try:
        result = prepare(args.output, args.archive, args.model, download=args.download, coder=args.coder)
    except ValueError as exc:
        parser.error(str(exc))
    except (OSError, http.client.HTTPException, tarfile.TarError, KeyError):
        parser.error("准备失败，请检查原件、目标目录、可用空间和下载条件。")
    print("准备完成。版本指纹", result["fingerprint"])


if __name__ == "__main__":
    main()
