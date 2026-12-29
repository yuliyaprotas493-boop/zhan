"""Verify a pinned Qwen / llama.cpp b13721 tree. Never download or run it."""
from contextlib import ExitStack
from hashlib import file_digest, sha256
import os
from pathlib import Path
import stat
from threading import Lock


BINARY = "bin/llama-completion"
MODEL = "offline.gguf"
MODEL_BYTES = 2497280256
CODER_MODEL_BYTES = 4683073536
# Flat SONAMEs are regular copies of the official archive members, not links.
FILES = {
    "LICENSE": "94f29bbed6a22c35b992c5c6ebf0e7c92f13b836b90f36f461c9cf2f0f1d010d",
    "QWEN-LICENSE": "05cab46843576551502bfdf712f84e93e6e9590d9997306ed4f6635ef82811d9",
    "bin/libggml-base.so.1": "6fa10137720ec6c0bc5c750f7f2fd4a2fceb7df82f5779157d850fad65176e07",
    "bin/libggml-cpu-alderlake.so": "5e83865747933b942cd13cb049b3f92739ca065d9700d4136501ae909ade4521",
    "bin/libggml-cpu-cannonlake.so": "0feae37217eedbb30902732fcf39db400b99d3a985d0bd2cb85e1ebf82196613",
    "bin/libggml-cpu-cascadelake.so": "1dcd2dc125580b26c3dbefa7b50aebade64b51b73329735d53ce150b211f65bb",
    "bin/libggml-cpu-cooperlake.so": "b4eacd68d5cf135a2a784a239a349f9b9de2bc3c6d4a6c7191ca66e0d0d8f172",
    "bin/libggml-cpu-haswell.so": "c4d03a1f7fc5223afeca669b86320504923b66f3772925a1566ef55397bfd88a",
    "bin/libggml-cpu-icelake.so": "02416eb901da2d430a435796b23d59ec43e237bde3390376892777f6a6df643b",
    "bin/libggml-cpu-ivybridge.so": "8d138e106819bc387fe129ab637a739a85fbe35fbaab29539c805b7264ab879c",
    "bin/libggml-cpu-piledriver.so": "d50d3a5004a693f265ea293e8bd3bfad0340d3bbbb4d60ce638d9296ae0cc09b",
    "bin/libggml-cpu-sandybridge.so": "4506805ef34a1613b3e10d03d1054d57487f43d22e6c024a2cc82bf7de24ded9",
    "bin/libggml-cpu-sapphirerapids.so": "f5963389df00a85cdcb4b535b0dc86ca558fd9b8e8e6a3ba9b5f190d98af5c33",
    "bin/libggml-cpu-skylakex.so": "befcc2e81f70fdd2b36b3e51cc5348e02c58280b1eb4c2ee0350b7481379abf7",
    "bin/libggml-cpu-sse42.so": "ca793b9f549d4f29b94e9c68cb62131a09e1080e07f5c4f3cdd32d8b4071019b",
    "bin/libggml-cpu-x64.so": "277858608e8805d2eb5296f1684c82b1cab775e31e6971f2ffb5e542e3eb02f5",
    "bin/libggml-cpu-zen4.so": "6a0a0c6aa0998fd2e3bf2420b88c4753596bf2ff049205e46297e97038a7e2eb",
    "bin/libggml.so.1": "3ea7cba36f5470e63480fd1ee5c41bb6694bda73606eda50ca5a223110076223",
    "bin/libllama-common.so.1": "0290a4333f4682c0e33f04aecc1e7c55816666e9224d02c64e0d8811788ea967",
    "bin/libllama-completion-impl.so": "9dc0296e9adff105301b50c1c5e326eb0f3589c7f06c7d1cd624dc5b19c89aa5",
    "bin/libllama.so.1": "bcca69dc2bd3a9dbcc244dcba9ce5482a07913f92398e7f22030de8cdf0d5805",
    "bin/llama-completion": "3b6bb9bc57d086af53a81d1a54bd1c1adc63b72a4cdc70811b2f5cf2c3d88a8a",
    "offline.gguf": "7485fe6f11af29433bc51cab58009521f205840f5b4ae3a32fa7f92e8534fdf5",
}
CODER_FILES = {
    **FILES,
    "QWEN-LICENSE": "832dd9e00a68dd83b3c3fb9f5588dad7dcf337a0db50f7d9483f310cd292e92e",
    MODEL: "509287f78cb4d4cf6b3843734733b914b2c158e43e22a7f4bf5e963800894d3c",
}


def _fingerprint(files):
    manifest = "".join(f"{digest}  {name}\n" for name, digest in sorted(files.items()))
    return sha256(manifest.encode("ascii")).hexdigest()


FINGERPRINT = _fingerprint(FILES)
CODER_FINGERPRINT = _fingerprint(CODER_FILES)
MODEL_NAMES = {FINGERPRINT: "Qwen3-4B-Q4_K_M", CODER_FINGERPRINT: "Qwen2.5-Coder-7B-Instruct-Q4_K_M"}
_pins = {}
_lock = Lock()


def _check(condition):
    if not condition:
        raise ValueError("本机模型目录不完整、已变动或与核对版本不符，请重新准备并重启。")


def _stamp(info):
    return (info.st_dev, info.st_ino, info.st_mode, info.st_uid, info.st_nlink,
            info.st_size, info.st_mtime_ns, info.st_ctime_ns)


def _measure(root, *, full):
    flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_DIRECTORY
    with ExitStack() as stack:
        def directory(name, parent=None):
            fd = os.open(name, flags, dir_fd=parent)
            stack.callback(os.close, fd)
            return fd

        base = directory("/")
        for part in root.parts[1:]:
            base = directory(part, base)
        folders = {"": base, "bin": directory("bin", base)}
        # Size selects the candidate manifest only. Its weights, matching
        # license and every runtime file must pass the same full hash checks.
        size = os.stat(MODEL, dir_fd=base, follow_symlinks=False).st_size
        if size == CODER_MODEL_BYTES:
            manifest, fingerprint = CODER_FILES, CODER_FINGERPRINT
        else:
            _check(size == MODEL_BYTES)
            manifest, fingerprint = FILES, FINGERPRINT
        stamps = {}
        for folder, fd in folders.items():
            info = os.fstat(fd)
            _check(info.st_uid == os.geteuid() and not info.st_mode & 0o022)
            stamps[folder] = _stamp(info)
            expected = {os.path.basename(k) for k in manifest if os.path.dirname(k) == folder}
            if not folder:
                expected.add("bin")
            _check(set(os.listdir(fd)) == expected)

        for name, digest in manifest.items():
            parent, leaf = os.path.split(name)
            folder = folders[parent]
            info = os.stat(leaf, dir_fd=folder, follow_symlinks=False)
            _check(stat.S_ISREG(info.st_mode) and info.st_nlink == 1
                   and info.st_uid == os.geteuid() and not info.st_mode & 0o7022)
            if name == BINARY:
                _check(os.access(leaf, os.X_OK, dir_fd=folder))
            if name == MODEL:
                _check(info.st_size == size)
            stamps[name] = _stamp(info)
            if full:
                fd = os.open(leaf, os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW, dir_fd=folder)
                with os.fdopen(fd, "rb") as stream:
                    _check(stamps[name] == _stamp(os.fstat(fd)))
                    _check(file_digest(stream, "sha256").hexdigest() == digest)
                    _check(stamps[name] == _stamp(os.fstat(fd)))
        return fingerprint, stamps


def verify(root: Path) -> dict:
    """Hash once per absolute root per process. Re-open and compare before and after use."""
    root = Path(root).absolute()
    _check(root.anchor == "/" and ".." not in root.parts)
    try:
        with _lock:
            initial = _pins.get(root)
            if initial is None:
                initial = _measure(root, full=True)
            _check(_measure(root, full=False) == initial)
            _pins[root] = initial
    except OSError:
        raise ValueError("无法安全读取本机模型目录，请检查路径、文件和权限。") from None
    return dict(binary=str(root / BINARY), model=str(root / MODEL), fingerprint=initial[0])
