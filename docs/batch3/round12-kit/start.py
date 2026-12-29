"""绽 · 仅限本人本机试用。"""
import os
import sys

if __name__ == "__main__" and not sys.flags.isolated:
    os.execv(sys.executable, [sys.executable, "-I", "-B", __file__, *sys.argv[1:]])

sys.dont_write_bytecode = True

import argparse
import errno
from contextlib import contextmanager
import fcntl
from hashlib import sha256
import json
from pathlib import Path
import platform
import re
import stat

ROOT = Path(__file__).resolve().parent
SAMPLES = {"活动计划.txt": "周六上午去公园看花。\n", "计划副本.txt": "周六上午去公园看花。\n",
           "出行清单.txt": "带水壶、遮阳帽和相机。\n"}


def cost_examples():
    docs = {"预算.json": {"最短月数": 3, "最长月数": 12, "总预算元": "5000.00"}}
    for name, once, monthly, exit_fee, source in (
        ("租用", "0", "500", "100", "演练报价甲"),
        ("购入", "2400", "100", "100", "演练报价乙"),
        ("定制", "5300", "60", "0", "演练报价丙"),
    ):
        docs[name + ".json"] = {"方案": name, "一次性元": once, "每月元": monthly, "退出元": exit_fee, "依据": source}
    return {k: (json.dumps(v, ensure_ascii=False, indent=2) + "\n").encode() for k, v in docs.items()}


def cost_basis(files):
    from stage_e.costs import parse
    try:
        return parse(files)
    except ValueError:
        raise SystemExit("成本材料不合要求。请按说明核对预算.json、2 至 32 份方案、月份和金额格式。") from None


def check_sources(values):
    from stage_e.project_sources import MAX_TEXT
    check(sum(map(len, values.values())) <= 4 * 1024 * 1024
          and all(len(v) <= MAX_TEXT and b"\0" not in v for v in values.values()),
          "研发只接收不含空字节的 UTF-8 源码，每份至多 2 MiB，共至多 4 MiB。")
    try:
        for value in values.values():
            text = value.decode("utf-8")
            check("\r" not in text.replace("\r\n", ""), "源码换行仅支持 LF 或 CRLF。")
    except UnicodeError:
        raise SystemExit("研发只接收 UTF-8 源码。") from None


def check(ok, message):
    if not ok:
        raise SystemExit(message)


def verify():
    check(sys.version_info >= (3, 11) and sys.platform == "linux" and platform.machine() == "x86_64",
          "此包需要 Linux x86_64 和 Python 3.11 或更新版本。")
    libc, version = platform.libc_ver()
    check(libc == "glibc" and tuple(map(int, version.split(".")[:2])) >= (2, 39), "此包需要 glibc 2.39 或更新版本。")
    original = (ROOT / "manifest.json").read_bytes()
    manifest = json.loads(original)
    files = {path for path in ROOT.rglob("*") if not path.is_dir() or path.is_symlink()}
    check(files == {ROOT / name for name in (*manifest["sha256"], "manifest.json")}
          and not any(p.is_symlink() or not p.is_file() or p.stat().st_nlink != 1 for p in files),
          "解压目录与清单不符，请重新解压到空目录。")
    binaries = []
    for name, expected in manifest["sha256"].items():
        path = ROOT / name
        check(path.is_relative_to(ROOT) and path.resolve() == path and path.is_file()
              and sha256(path.read_bytes()).hexdigest() == expected, "包内文件变化或缺失，请重新解压。")
        if name in manifest["binaries"] and not os.access(path, os.X_OK):
            binaries.append(path)
    return binaries, original


DIR = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
MAX_TOTAL = 96 * 1024 * 1024
CHANGED = "样例内容或目录已变化，请保留原演练，另用新的 --data。"
INVALID = "样例仅限本人本机的非敏感普通文件，不能含隐藏项、链接、特殊文件或挂载子目录。"
AUTH = "原演练的授权或封存记录不完整，请保留原目录核对。"


@contextmanager
def directory(path):
    """Pin each component before descending. Never resolve a sample symlink."""
    fd = os.open("/", DIR)
    try:
        for part in path.parts[1:]:
            child = os.open(part, DIR, dir_fd=fd)
            os.close(fd)
            fd = child
        yield fd
    finally:
        os.close(fd)


def signature(st):
    return st.st_dev, st.st_ino, st.st_size, st.st_ctime_ns, st.st_mtime_ns


def regular(name, limit, *, parent=None, expected=None):
    info = os.stat(name, dir_fd=parent, follow_symlinks=False)
    check(stat.S_ISREG(info.st_mode) and info.st_nlink == 1 and info.st_size <= limit, INVALID)
    check(expected is None or expected == signature(info), CHANGED)
    fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_NOCTTY, dir_fd=parent)
    with os.fdopen(fd, "rb") as stream:
        check(signature(os.fstat(fd)) == signature(info), CHANGED)
        value = stream.read(info.st_size + 1)
        check(len(value) == info.st_size and signature(os.fstat(fd)) == signature(info), CHANGED)
        return value


def materials(folder, expected=None, *, costs=False):
    """Preflight the entire tree before reading. Keep at most one bounded batch in memory."""
    from batch2_protocol import Refusal
    from stage_e.project_sources import MAX_BINARY, safe_path
    from stage_e.costs import MAX_QUOTE

    files, dirs, result = {}, {}, {}
    file_limit = MAX_QUOTE if costs else MAX_BINARY
    total = 0

    def visit(fd, prefix, copying):
        nonlocal total
        here = os.fstat(fd)
        check(here.st_uid == os.getuid() and here.st_dev == device, INVALID)
        if copying:
            check(dirs.get(prefix) == signature(here), CHANGED)
        else:
            check(len(dirs) < 512, "样例目录过多，请简化层级。")
            dirs[prefix] = signature(here)
        with os.scandir(fd) as entries:
            for item in entries:
                rel = safe_path(prefix + item.name)
                rel.encode("utf-8")
                info = os.stat(item.name, dir_fd=fd, follow_symlinks=False)
                check(info.st_uid == os.getuid() and info.st_dev == device, INVALID)
                if stat.S_ISDIR(info.st_mode):
                    check(not costs, "请将预算和方案 JSON 放在同一层，不要放入子目录。")
                    child = os.open(item.name, DIR, dir_fd=fd)
                    try:
                        check(signature(os.fstat(child)) == signature(info), CHANGED)
                        visit(child, rel + "/", copying)
                    finally:
                        os.close(child)
                elif copying:
                    check(rel in files, CHANGED)
                    value = regular(item.name, file_limit, parent=fd, expected=files[rel])
                    if expected is not None:
                        check(sha256(value).hexdigest() == expected[rel], CHANGED)
                    if expected is None or costs:
                        result[rel] = value
                else:
                    check(stat.S_ISREG(info.st_mode) and info.st_nlink == 1, INVALID)
                    if costs:
                        check(len(files) < 33 and info.st_size <= file_limit, "成本样例含预算最多 33 份，每份最多 8192 字节。")
                    else:
                        check(len(files) < 99 and info.st_size <= file_limit, "最多 99 份样例，每份不超过 24 MiB。")
                    total += info.st_size
                    check(total <= MAX_TOTAL, "样例总量不得超过 96 MiB。")
                    files[rel] = signature(info)
        check(signature(os.fstat(fd)) == signature(here), CHANGED)

    try:
        with directory(folder) as root:
            device = os.fstat(root).st_dev
            visit(root, "", False)
            check(files, "样例目录为空，请选择至少一份非敏感样例。")
            if expected is not None:
                check(files.keys() == expected.keys(), CHANGED)
                check(all(any(name.startswith(prefix) for name in expected) for prefix in dirs), CHANGED)
            visit(root, "", True)
    except (OSError, UnicodeError, Refusal):
        raise SystemExit(INVALID + " 请检查目录、相对路径和读取权限。") from None
    return result


def identity(path, *, strict=False):
    if strict:
        check(path.name != ".owner", "请提供独审员的公开身份，不能使用个人连接凭据。")
    try:
        with directory(path.absolute().parent) as parent:
            raw = regular(path.name, 4096, parent=parent)
        if strict:
            from stage_e.continuity.trial import unique
            trust = json.loads(raw, object_pairs_hook=unique)
        else:
            trust = json.loads(raw)
    except (OSError, ValueError, SystemExit, RecursionError):
        raise SystemExit("请检查 --reviewer 的独审公开身份 JSON。只提供公开信息，请勿提供私钥。") from None
    check(isinstance(trust, dict) and set(trust) == {"member", "instance", "family", "public_key"}
          and all(isinstance(v, str) and v.strip() for v in trust.values())
          and re.fullmatch("[a-f0-9]{64}", trust["public_key"]), "请核对审查员公开身份字段，不要提供私钥。")
    return trust


def fingerprint(value):
    return sha256(json.dumps(value, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def existing(workspace, trust, seal, defaults, compare_costs, development):
    check(not os.path.lexists(workspace / "REVOKED"), "原演练授权已撤回。")
    authority = json.loads(regular(workspace / "authority.json", 32 * 1024))
    ref = json.loads(regular(workspace / "order.json", 128))
    check(isinstance(ref, str) and re.fullmatch("[a-f0-9]{64}", ref), AUTH)
    with directory(workspace / "records") as records:
        raw = regular(ref, 256 * 1024, parent=records)
    check(sha256(raw).hexdigest() == ref, AUTH)
    kind, plan = json.loads(raw)
    scope = {k: plan[k] for k in ("org_id", "project_id", "project_root_digest")}
    costs = plan.get("report") == "costs"
    check(costs or not compare_costs, "已有演练不能增加成本比较，请另用新的 --data。")
    check(plan.get("development") == development, "重开研发演练需要同一引擎和调用上限，其他演练不能切换为研发。")
    if development:
        from stage_e.development import OBJECTIVE
        check(plan["objective"] == OBJECTIVE and not {"report", "costBasis", "duplicates_ref", "handover_ref"} & plan.keys()
              and authority.get("development") == dict(scope=scope, policy=development)
              and "deliberations" in authority and os.path.lexists(seal), AUTH)
    elif costs:
        check(plan["objective"] == "按预算比较方案总成本" and "costBasis" in plan
              and "duplicates_ref" not in plan and "handover_ref" not in plan, AUTH)
    else:
        check("duplicates_ref" in plan and "report" not in plan and "costBasis" not in plan, AUTH)
    check(kind == "plan" and authority["rehearsal"] is True
          and authority["reviewer"] == trust and authority["manageSeats"] == scope
          and authority.get("deliberations", scope) == scope, AUTH)
    hashes = {entry["path"]: entry["sha256"] for entry in plan["inventory"]}
    check(len(hashes) == len(plan["inventory"]), AUTH)
    if costs:
        check(os.path.lexists(seal) and regular(seal, 64) == fingerprint({"costs": hashes}).encode(), AUTH)
    elif os.path.lexists(seal):
        check(regular(seal, 64) == fingerprint(hashes).encode(), AUTH)
    else:
        check(hashes == {k: sha256(v).hexdigest() for k, v in defaults.items()}, AUTH)
    return hashes, "deliberations" in authority, plan


def engine_config(engine, trust, calls):
    from stage_e.development import configuration, validate_config
    try:
        development = configuration(engine, trust, calls)
        validate_config(development)
        return development
    except (OSError, ValueError, RuntimeError):
        raise SystemExit("本机研发引擎或模型未通过核验。请按 engine-setup/README.md 核对完整的引擎目录和版本。") from None


def prepare(data, reviewer, sample_dir=None, compare_costs=False, binaries=(), *,
            engine=None, calls=None, checking=False):
    project, workspace = data / "samples", data / "work"
    pinned, seal = data / "trial-reviewer.json", data / "trial-samples.sha256"
    default = ROOT / "reviewer6.json"
    new = not os.path.lexists(data)
    check(new or sample_dir is None, "--sample-dir 只可在新演练首次使用。重开时去掉 --sample-dir 和它的值，保留原来的 --data 和其他参数。")
    if not new:
        check(data.is_dir() and data.stat().st_uid == os.getuid() and not data.stat().st_mode & 0o077
              and all(not path.is_symlink() for path in (project, workspace, data / "organization",
                                                          data / ".running", pinned))
              and all(not p.is_symlink() and p.is_file() and p.stat().st_nlink == 1 for p in
                      (pinned, workspace / ".owner", workspace / "order.json", workspace / "authority.json",
                       data / "organization/organization.json")),
              "请指定完整的原演练目录或新路径。")
        if checking and engine:
            check(not any(os.path.lexists(workspace / marker)
                          for marker in ("REVOKED", "GOVERNANCE_REVOKED", "DEVELOPMENT_REVOKED")),
                  "原研发或成员管理授权已撤回，本次检查不能重新授权。")
        lock = data / ".running"
        check(not lock.exists() or (lock.is_file() and lock.stat().st_nlink == 1), AUTH)
    trust = identity(reviewer or (default if new else pinned), strict=checking)
    from verification.review_mandate import declared_objective, OBJECTIVES
    try:
        assigned = declared_objective(trust)
    except ValueError:
        raise SystemExit("未识别的独审范围。") from None
    if assigned:
        check(not engine and (not new or (sample_dir and compare_costs == (assigned == OBJECTIVES["costs"]))),
              "请按独审员约定的类型和样例另开本机演练，不能使用该身份试改软件。")
        print(f"本轮只办理「{assigned}」。公开身份无法证明独审员在线，须等签名核实后才能交付。", file=sys.stderr)
    development = None
    if engine:
        check(not new or (sample_dir is not None and reviewer is not None),
              "首次研发需要用 --sample-dir 指定授权源码副本，--reviewer 指定独审公开身份。")
        check(trust["public_key"] != identity(default)["public_key"]
              and not trust["family"].strip().casefold().startswith(("qwen", "rust")),
              "研发需要独立审查员公开身份，不可使用默认演练公钥或执行方家族。")
        if checking:
            from cryptography.exceptions import UnsupportedAlgorithm
            from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
            try:
                key = bytes.fromhex(trust["public_key"])
                check(any(key), "请提供独立审查员的有效公钥。")
                Ed25519PublicKey.from_public_bytes(key)
            except (UnsupportedAlgorithm, ValueError):
                raise SystemExit("无法解析独审公钥，请核对 Ed25519 公钥与 cryptography 支持。") from None
            print("已核对独审身份字段、家族区别和公钥格式。公钥不代表有人接单，请另行约好审查员。")
        # In check mode validate small inputs before hashing a large model.
        if not checking or not new:
            development = engine_config(engine, trust, calls)
    defaults = {name: text.encode() for name, text in SAMPLES.items()}
    if new:
        values = cost_examples() if compare_costs else defaults
        if sample_dir is not None:
            source = Path(sample_dir).expanduser().absolute()
            check(sample_dir.strip() and source != Path.home() and source.anchor == "/"
                  and all(not part.startswith(".") for part in source.parts[1:])
                  and all(not p.is_relative_to(source) and not source.is_relative_to(p)
                          for p in (ROOT, data, Path("/proc"), Path("/sys"), Path("/dev"))),
                  "请单独准备普通本机样例目录，不可选主目录、隐藏路径、系统设备、演练目录或解压目录。")
            check(not engine or not (engine.is_relative_to(source) or source.is_relative_to(engine)),
                  "授权源码与研发引擎需要放在独立目录。")
            values = materials(source, costs=compare_costs)
            if engine:
                check_sources(values)
        if compare_costs:
            cost_basis(values)
        discussions, handover = True, not compare_costs and not development
    else:
        check(identity(pinned) == trust, "需要原审查员。另开演练请用 --data 指定新路径。")
        hashes, discussions, plan = existing(workspace, trust, seal, defaults, compare_costs, development)
        handover = "handover_ref" in plan
        compare_costs = plan.get("report") == "costs"
        values = materials(project, hashes, costs=compare_costs)
        if compare_costs:
            check(fingerprint(cost_basis(values)) == fingerprint(plan["costBasis"]), AUTH)
    if checking:
        if new:
            parent = next((p for p in data.parents if p.exists()), None)
            check(parent and parent.is_dir() and os.access(parent, os.W_OK | os.X_OK),
                  "请为 --data 选择可写目录下的新路径。")
        count = len(values) if new else len(hashes)
        if engine:
            from stage_e.offline_assets import MODEL_NAMES
            print(f"已检查 {count} 份源码。整个演练的调用上限为 {calls} 次，不代表剩余额度。", flush=True)
            if new:
                development = engine_config(engine, trust, calls)
            print(f"已核对 {MODEL_NAMES[development['engine']]} 和运行库文件，未试运行模型。")
        else:
            mode = "按预算比较方案总成本" if compare_costs else "查重和校验清单"
            print(f"已检查 {count} 份演练材料。本轮材料用于{mode}。")
            if trust == identity(default):
                print("默认没有签署人，任务会停在等待独审。")
        return
    for path in binaries:
        path.chmod(0o700)  # Some ZIP readers discard executable bits.
        check(os.access(path, os.X_OK), "请重新解压到允许执行程序的位置。")
    if new:
        data.mkdir(mode=0o700, parents=True)
        project.mkdir(mode=0o700)
        hashes = {}
        for name, value in values.items():
            dest = project / name
            dest.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
            with dest.open("xb") as copied:
                copied.write(value)
            hashes[name] = sha256(value).hexdigest()
        if sample_dir is not None or compare_costs:
            seal.write_text(fingerprint({"costs": hashes} if compare_costs else hashes), encoding="ascii")
        pinned.write_text(json.dumps(trust, ensure_ascii=False), encoding="utf-8")
        del values
        materials(project, hashes, costs=compare_costs)
    if compare_costs:
        print("只按所给报价核算成本，不核实报价、不购买、不外联。", file=sys.stderr)
    print(f"仅作本机演练，使用 {len(hashes)} 份封存样例。", file=sys.stderr)
    no_signer = trust == identity(default)
    if no_signer:
        print("默认公钥没有可用签署人，任务将停在等待独审。", file=sys.stderr)
    mode = ["--compare-costs" if compare_costs else "--duplicates"]
    if development:
        mode = ["--develop", str(engine), "--proposal-calls", str(calls)]
        print(f"本机研发演练已启用，允许在授权副本上提出改动，整个目录最多调用本机模型 {calls} 次。", file=sys.stderr)
    return [*(["--deliberations"] if discussions else []), *(["--handover-check"] if handover else []),
            *mode, *(["--trial-no-signer"] if no_signer else []),
            "--workspace", str(workspace), "--organization", str(data / "organization"),
            "--project", str(project), "--reviewer", str(pinned), "--manage-seats", "--rehearsal"]


def preflight_notice():
    """Probe the installed tool with a known parse error, without reading project data."""
    from stage_e.ts_preflight import check as inspect
    result = inspect({"probe.ts": "}"})
    if result["status"] == "invalid" and any(d["code"] == "TS1128" for d in result["diagnostics"]):
        print("本机 TypeScript 语法预检工具可用。这里只检查工具，尚未验证任何改动。", file=sys.stderr)
    else:
        print("本机语法工具不可用，TS/JS 改动未预检。请检查受信任的 Node.js 环境。", file=sys.stderr)


def main():
    args = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    modes = args.add_mutually_exclusive_group()
    modes.add_argument("--develop", type=Path, metavar="ENGINE", help="使用独立本机引擎在授权源码副本上研发，需自备独审公钥")
    args.add_argument("--proposal-calls", type=int, help="研发演练允许的总模型调用次数，1 到 64，默认 12")
    modes.add_argument("--compare-costs", action="store_true", help="用独立的 --data 比较方案总成本，不购买、不外联")
    args.add_argument("--sample-dir", help="仅限首次指定新 --data，复制本人准备的非敏感本机样例")
    args.add_argument("--data", type=Path, help="新的私有目录或原演练目录")
    args.add_argument("--reviewer", type=Path, help="新演练的独立审查员公开身份 JSON")
    args.add_argument("--port", type=int, default=8797, help="本机端口。0 表示自动选择")
    args.add_argument("--check", action="store_true", help="只读检查试用条件，不启动、不改数据、不调用模型")
    args.add_argument("--browser", action="store_true", help="打开本机浏览器")
    opts = args.parse_args()
    check(0 <= opts.port <= 65535, "端口范围为 0 到 65535。")
    os.umask(0o077)
    binaries, original = verify()
    check(not opts.compare_costs or opts.data is not None, "--compare-costs 需要显式指定 --data 目录。")
    check(opts.sample_dir is None or opts.data is not None, "--sample-dir 需要显式指定新的 --data 目录。")
    sys.path.insert(0, str(ROOT / "backend"))
    from stage_e.continuity.trial import TrialSeal
    if opts.check:
        print("只读检查。未启动服务，未派工，未更改文件或授权。", flush=True)
        try:
            import sqlite3
        except (ImportError, OSError):
            raise SystemExit("请使用带 SQLite 的 Python 3.11 或更新版本。") from None
        if binaries:
            print("包内文件摘要相符。部分程序缺少执行权限，正常启动时会尝试恢复。")
        else:
            TrialSeal(ROOT, original)
            print("本机基础环境和试用包清单已核对。")
        if not opts.develop and not opts.data and opts.proposal_calls is None:
            print("可以先用 python3 start.py 试试讨论、查重和校验清单。默认没有独审签署人。")
            print("自动改代码另需支持验签的 cryptography、--develop 本机引擎、--data 新目录、--sample-dir 源码副本和 --reviewer 独审公钥。")
            if opts.reviewer:
                identity(opts.reviewer, strict=True)
            return
    data = (opts.data or Path.home() / ".local/share/zhan-trial").expanduser().absolute()
    check(data.resolve() == data and not data.is_relative_to(ROOT) and not ROOT.is_relative_to(data),
          "请在解压目录外使用独立私有目录，路径不可含链接。")
    try:
        from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
    except (ImportError, OSError):
        check(not opts.develop, "研发需先在系统 Python 中提供支持 Ed25519 的 cryptography。")
        print("系统缺少可用的 cryptography，无法验签，独审要求仍然有效。", file=sys.stderr)
    engine = opts.develop and opts.develop.expanduser().absolute()
    check(opts.proposal_calls is None or engine and 1 <= opts.proposal_calls <= 64,
          "--proposal-calls 仅用于研发，取值 1 到 64。")
    if engine:
        check(opts.data and engine == engine.resolve()
              and all(not engine.is_relative_to(p) and not p.is_relative_to(engine) for p in (ROOT, data)),
              "研发需显式指定 --data 和独立的 --develop 引擎目录，不能与解压目录重叠或使用链接。")
        if opts.check:
            print("将用内存样例检查本机 Node.js 和 TypeScript 编译器。", flush=True)
            preflight_notice()
    params = prepare(data, opts.reviewer, opts.sample_dir, opts.compare_costs, binaries,
                     engine=engine, calls=opts.proposal_calls or 12, checking=opts.check)
    if opts.check:
        print("需要启动时，去掉 --check 再运行。启动时会重新核对，未检查实际运行和审查结果。")
        return
    trial = TrialSeal(ROOT, original)
    if opts.browser:
        params.append("--open-browser")
    else:
        if sys.stdout.isatty():
            params.append("--link")
        print("在浏览器打开下方本机地址。下次可加 --browser 自动打开。按 Ctrl+C 停止。", file=sys.stderr)
    with (data / ".running").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        for key in list(os.environ):
            if key.startswith(("STAGE_", "CONSOLE_", "GENAI_", "ZHAN_")):
                del os.environ[key]
        os.environ.update(ORG_RUST_CHECK="1", CONSOLE_DATA_DIR="/dev/null", GENAI_SPANS_DB=str(data / "spans.sqlite3"),
                          CONSOLE_CORE_BIN=str(ROOT / "backend/core-rust/target/release/console-core"),
                          STAGE_E_MODEL_ALLOW_PAID="0", STAGE_E_MODEL_ROUTE_FILE="")
        if engine:
            preflight_notice()
            print("已绑定独审身份。是否有审查者在线，需要另行确认。\n"
                  "独审先检查功能，再核对每份实际改动。收到有效结果会自动继续。\n"
                  "数据目录下的请求分别在 work/private/trial-requests 和 work/private/review-requests。\n"
                  f"重开请用同一份数据、引擎和调用上限 --proposal-calls {opts.proposal_calls or 12}。",
                  file=sys.stderr)
        sys.argv = ["stage_e.project_server", *params, "--port", str(opts.port)]
        from stage_e.project_server import main as serve
        try:
            serve(trial=trial)
        except OSError as err:
            if err.errno != errno.EADDRINUSE or not opts.port:
                raise
            # The workspace is already sealed when project_server binds its port.
            keep = "，并加上原来的 --data 参数" if opts.data else ""
            if engine:
                keep += f"、--develop 参数和 --proposal-calls {opts.proposal_calls or 12}"
            omit = "无需再指定 --sample-dir。" if opts.sample_dir else ""
            raise SystemExit(f"本机端口 {opts.port} 已被占用。演练数据已保留。\n"
                             f"重开请用 python3 start.py --port 0{keep}。{omit}") from None


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        print("已停止本次演练。")
    except BlockingIOError:
        sys.exit("演练正在运行，请回到原窗口。")
    except (OSError, ValueError, ImportError, KeyError, TypeError, RuntimeError) as err:
        if "--check" in sys.argv[1:]:
            sys.exit("检查未完成。请核对包内清单、系统环境和已有目录的封存记录。")
        sys.exit(f"未能启动（{type(err).__name__}）。请核对目录、端口、审查员和运行环境。")
