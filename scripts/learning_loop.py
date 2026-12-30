#!/usr/bin/env python3
"""学习闭环机制（运行制度第九节 9.2/9.6/9.9 的程序接线）。

确定性、零模型。链路：复盘候选 propose（结构化校验+指纹去重）
→ 独立审 review（审查席≠作者，席位按 seat_bindings.SEATS 名册归一，
  中英文别名同席自审拒、杜撰席拒；learning-scan 仅可作 scan 草稿作者）
→ apply 回填专业记忆（仅审过、目标限仓库根内 .md 且 realpath 防符号
  链接越界、幂等绑目标并查归档、200 行上限超限归档移动不删）
→ 失败回归用例 eval-add / eval-import / eval-run（目标限仓库根内相对
  路径；中文键种子多子串以 patterns 列表全含判定；与基线对比新失败
  exit 1，删用例/手改指纹不符同判新失败；写基线须审查席+理由留痕
  并点名被吸收失败）
→ scan 从虚报册与 receipts 扫描生成 pending 候选草稿（不自动落盘记忆；
  execution_loop 迁完成/封驳返工后自动触发，见 execution_loop
  --no-learning-scan 开关）
→ routine 吏部定时回填例程（仅吏部席：approved 候选 apply 回填、
  pending 只列清单不回填、eval-run 全跑对比基线；永不自动写基线，
  基线吸收须他席审查+理由走 eval-run --write-baseline）。

候选区默认 backend/data/learning/（运行态，.gitignore 已覆盖 backend/data/*），
--store 可指隔离目录（自测/演练用）；--at 仅限与 --store 同用的隔离
演练，生产默认 store 下拒绝回填时间。本程序不含定时器：routine 由
宿主 15 分钟巡检 cron 调用（首轮自动运行留痕前不冒充已自动，见 9.9）。

退出码：0 成功；1 业务拦截（校验不过/自审/未审回填/回归新失败等）；
2 用法错误（argparse）。
"""
import argparse
import fcntl
import hashlib
import io
import json
import os
import re
import sys
import tempfile
from contextlib import contextmanager, redirect_stderr, redirect_stdout
from types import SimpleNamespace
from datetime import datetime, timezone
from pathlib import Path

_ROOT = Path(__file__).resolve().parents[1]
_PACKAGED = (_ROOT / "manifest.json").is_file()
if _PACKAGED:
    sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))
try:
    from seat_bindings import SEATS  # 席位名册唯一真相源（slug->组织id,角色）
    from seat_payload import SEAT_SKILLS  # 与名册交叉核对，防两表漂移
except Exception as _seat_err:  # 名册读不到 fail-closed，不退回字符串比较
    SEATS, SEAT_SKILLS = None, None
    _SEAT_IMPORT_ERROR = _seat_err
else:
    _SEAT_IMPORT_ERROR = None

SCHEMA_CANDIDATE = "learning-candidate/v1"
SCHEMA_EVAL = "learning-eval-case/v1"
MAX_MEMORY_LINES = 200  # 制度 9.2 硬上限；调高须用户批，程序拒绝 >200
SCAN_AUTHOR = "learning-scan"  # 专用口径：仅 scan 草稿作者，非登记席位

TRIGGERS = {
    "task_done": "任务收工",
    "review_reject": "审查封驳",
    "false_report": "虚报入册",
    "device_fault": "真机故障",
    "user_correction": "用户纠正",
    "channel_quota": "通道额度异常",
}
TRIGGER_ALIASES = {v: k for k, v in TRIGGERS.items()}
TRIGGER_ALIASES.update({"通道/额度异常": "channel_quota", "额度异常": "channel_quota"})

CHECK_TYPES = ("file_contains", "file_not_contains", "json_field_equals")


class Reject(Exception):
    """业务拦截：打印理由，exit 1，不落盘（或不改目标文件）。"""


# ---------------------------------------------------------------- 席位归一
def _seat_key(raw):
    s = re.sub(r"\s+", "", str(raw or "")).strip().casefold()
    if s.endswith("席") and len(s) > 1:
        s = s[:-1]
    return s


def _seat_alias_map():
    """别名 -> 席位 id（slug）或部门组 id（中书/兵部/工部双席未指明哪席）。

    名册只认 seat_bindings.SEATS，并与 seat_payload.SEAT_SKILLS 交叉
    核对 slug 集一致；不一致即名册漂移，fail-closed 拒绝归一。
    """
    if SEATS is None:
        raise Reject(f"席位名册 seat_bindings/seat_payload 读不到"
                     f"（{_SEAT_IMPORT_ERROR}），拒绝按字符串猜席位")
    if set(SEATS) != set(SEAT_SKILLS or {}):
        raise Reject("席位名册漂移：seat_bindings.SEATS 与 "
                     "seat_payload.SEAT_SKILLS slug 集不一致，拒绝归一")
    role_count = {}
    for _org, role in SEATS.values():
        role_count[role] = role_count.get(role, 0) + 1
    aliases = {}
    groups = set()
    for slug, (org, role) in SEATS.items():
        aliases[_seat_key(slug)] = slug
        aliases[_seat_key(org)] = slug
        if role_count[role] == 1:
            aliases[_seat_key(role)] = slug
        else:
            group = slug.rsplit("-", 1)[0]
            groups.add(group)
            aliases[_seat_key(role)] = group
            aliases[_seat_key(group)] = group
    # 组织 id 前缀与中文编号别名（gongbu-1 = 工部一 = gong.1 同席）
    extra = {"prince": "taizi", "li_personnel": "libu-li",
             "li_ritual": "libu-li2", "hu": "hubu", "xing": "xingbu",
             "gong": "gongbu", "bing": "bingbu"}
    for k, v in extra.items():
        aliases.setdefault(_seat_key(k), v)
    for slug, (_org, role) in SEATS.items():
        m = re.match(r"^(.*)-(\d+)$", slug)
        if m:
            cn = {"1": "一", "2": "二"}.get(m.group(2), m.group(2))
            aliases[_seat_key(f"{role}{m.group(2)}")] = slug
            aliases[_seat_key(f"{role}{cn}")] = slug
    return aliases, groups


def seat_identity(raw, field="席位", allow_scan=False):
    """把作者/审查席写法归一到登记席位；杜撰/未登记直接 Reject。"""
    name = norm(raw)
    if not name:
        raise Reject(f"{field} 为空")
    if _seat_key(name) == _seat_key(SCAN_AUTHOR):
        if allow_scan:
            return {"id": SCAN_AUTHOR, "raw": name, "label": "学习扫描（专用）"}
        raise Reject(f"{field} 不得为 {SCAN_AUTHOR}：它只是 scan 草稿的专用"
                     "作者口径，不是登记席位，不能审查/写基线")
    aliases, _groups = _seat_alias_map()
    seat_id = aliases.get(_seat_key(name))
    if seat_id is None:
        raise Reject(f"{field} 不是登记席位：{name!r}（名册 seat_bindings.SEATS "
                     f"{sorted(SEATS)}，中英文别名均可，杜撰席拒绝）")
    label = SEATS[seat_id][1] if seat_id in SEATS else seat_id
    return {"id": seat_id, "raw": name, "label": label}


def seats_conflict(a_id, b_id):
    """同席或部门组与组内任一席（未指明哪席时保守判同）即冲突。"""
    if a_id == b_id:
        return True
    _aliases, groups = _seat_alias_map()
    for group in groups:
        if (a_id == group and b_id.startswith(group + "-")) or \
           (b_id == group and a_id.startswith(group + "-")):
            return True
    return False


# ---------------------------------------------------------------- 基础工具
def norm(s):
    return re.sub(r"\s+", " ", str(s or "")).strip()


def parse_at(at):
    try:
        dt = datetime.fromisoformat(str(at).strip().replace("Z", "+00:00"))
    except ValueError:
        raise Reject(f"--at 时间不合法：{at!r}（须 ISO 日期/时间）")
    if dt.tzinfo is None:
        dt = dt.astimezone()
    return dt


def now_iso(at=None):
    if at:
        parse_at(at)  # 校验格式，坏时间不落盘
        return str(at).strip()
    return datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")


def check_at(args):
    """--at 只许隔离演练（与 --store 同用），生产默认 store 拒绝倒签。"""
    at = getattr(args, "at", None)
    if at:
        if not getattr(args, "store", None):
            raise Reject("--at 仅限隔离演练（须与 --store 同用）；"
                         "生产默认 store 下拒绝回填/倒签时间")
        parse_at(at)


def check_at_not_before(at, earlier, what):
    if at and earlier:
        try:
            earlier_dt = parse_at(earlier)
        except Reject:
            return  # 历史记录时间坏不因此卡死，格式校验只管本次输入
        if parse_at(at) < earlier_dt:
            raise Reject(f"--at {at} 早于{what} {earlier}，拒绝倒签")


def repo_root_of(args):
    if getattr(args, "repo_root", None):
        return Path(args.repo_root).expanduser().resolve()
    return _ROOT


def outside_kit(path):
    if _PACKAGED and path.resolve().is_relative_to(_ROOT):
        raise Reject("请用 --store 和 --repo-root 将候选区和记忆文件放在安装包外。")


def store_dir_of(args):
    if getattr(args, "store", None):
        store = Path(args.store).expanduser().resolve()
        if store == Path(store.anchor) or store == Path.home().resolve() \
                or store == repo_root_of(args):
            raise Reject(f"--store 不得指根目录/家目录/仓库根：{store}")
        if store.exists() and not store.is_dir():
            raise Reject(f"--store 不是目录：{store}")
    else:
        store = repo_root_of(args) / "backend" / "data" / "learning"
    outside_kit(store)
    return store


def is_within(path, root):
    return path == root or root in path.parents


def checked_repo_path(raw, repo_root, kind, must_md=False,
                      relative_only=False, must_exist=False, allow_dir=False):
    """仓库内路径闸：realpath（含符号链接）后必须落在仓库根内。

    apply 目标另须 .md；eval 目标另须相对路径。拒绝时不建/不改任何文件。
    """
    raw_str = str(raw or "").strip()
    if not raw_str:
        raise Reject(f"{kind} 路径为空")
    p = Path(raw_str).expanduser()
    if relative_only and p.is_absolute():
        raise Reject(f"{kind} 须为仓库根内相对路径，拒绝绝对路径：{raw_str}")
    cand = p if p.is_absolute() else repo_root / p
    resolved = cand.resolve(strict=False)
    if not is_within(resolved, repo_root) or resolved == repo_root:
        raise Reject(f"{kind} 越界仓库根，拒绝：{raw_str}（realpath {resolved}，"
                     f"仓库根 {repo_root}）")
    if must_md and resolved.suffix.lower() != ".md":
        raise Reject(f"{kind} 须为 .md 记忆文件，拒绝：{raw_str}（realpath {resolved}）")
    if resolved.exists() and resolved.is_dir() and not allow_dir:
        raise Reject(f"{kind} 是目录不是文件，拒绝：{raw_str}")
    if must_exist and not resolved.exists():
        raise Reject(f"{kind} 不存在：{raw_str}")
    return resolved


def resolve_existing(raw, repo_root):
    """证据等仓外可保留的既有文件解析（相对先仓库根、再 cwd）。"""
    p = Path(str(raw).strip()).expanduser()
    if p.is_absolute():
        return p.resolve(strict=False)
    cand = repo_root / p
    if cand.exists():
        return cand.resolve(strict=False)
    cwd_cand = Path.cwd() / p
    if cwd_cand.exists():
        return cwd_cand.resolve(strict=False)
    return cand.resolve(strict=False)


def normalize_evidence(raw, repo_root):
    """证据归一：须为已存在文件（非目录）；仓内相对化、仓外绝对规范形。

    ./evidence.md、evidence.md、仓内绝对路径、符号链接同指一文件时
    归一为同一写法，指纹去重不被路径变体绕过。
    """
    if not isinstance(raw, str) or not raw.strip():
        raise Reject(f"证据 evidence 含非路径项：{raw!r}")
    resolved = resolve_existing(raw, repo_root)
    if not resolved.is_file():
        raise Reject(f"证据路径不存在或不是文件：{raw.strip()}")
    if is_within(resolved, repo_root):
        return resolved.relative_to(repo_root).as_posix()
    return str(resolved)


@contextmanager
def file_lock(lock_path):
    outside_kit(lock_path)
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(lock_path, os.O_CREAT | os.O_RDWR, 0o644)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        yield
    finally:
        fcntl.flock(fd, fcntl.LOCK_UN)
        os.close(fd)


@contextmanager
def store_lock(store):
    store.mkdir(parents=True, exist_ok=True)
    with file_lock(store / ".lock"):
        yield


@contextmanager
def memory_lock(memory_path):
    """记忆文件本身加锁（跨 store 生效），防双 store 并发整文件丢更新。"""
    with file_lock(memory_path.parent / f".{memory_path.name}.lock"):
        yield


def _fsync_dir(dir_path):
    try:
        fd = os.open(dir_path, os.O_RDONLY)
    except OSError:
        return
    try:
        os.fsync(fd)
    except OSError:
        pass
    finally:
        os.close(fd)


def _write_atomic(path, write_fn):
    # A custom baseline can be nested inside a store that is an ancestor of the kit.
    outside_kit(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=str(path.parent), suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            write_fn(f)
            f.flush()
            os.fsync(f.fileno())  # 断电耐久：文件先落盘再替换
        os.replace(tmp, path)
        _fsync_dir(path.parent)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def write_jsonl_atomic(path, rows):
    def _w(f):
        for r in rows:
            f.write(json.dumps(r, ensure_ascii=False, sort_keys=True) + "\n")
    _write_atomic(path, _w)


def write_text_atomic(path, text):
    _write_atomic(path, lambda f: f.write(text))


def read_jsonl(path):
    if not path.exists():
        return []
    rows = []
    for i, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        line = line.strip()
        if not line:
            continue
        try:
            row = json.loads(line)
        except json.JSONDecodeError as e:
            raise Reject(f"{path} 第 {i} 行不是合法 JSON（{e}），拒绝运行、不静默跳过")
        if not isinstance(row, dict):
            raise Reject(f"{path} 第 {i} 行不是 JSON 对象，拒绝运行、不静默跳过")
        rows.append(row)
    return rows


def load_json_text(text, where):
    try:
        return json.loads(text)
    except json.JSONDecodeError as e:
        raise Reject(f"{where} 不是合法 JSON（{e}），拒绝运行")


def load_json_file(path, where):
    try:
        text = path.read_text(encoding="utf-8")
    except OSError as e:
        raise Reject(f"{where} 读不了：{path}（{e}）")
    return load_json_text(text, f"{where} {path}")


def parse_data_arg(data, where="--data"):
    raw = load_json_text(data, where)
    if not isinstance(raw, dict):
        raise Reject(f"{where} 须为 JSON 对象，收到 {type(raw).__name__}")
    return raw


def fingerprint(payload):
    canon = json.dumps(payload, ensure_ascii=False, sort_keys=True,
                       separators=(",", ":"))
    return hashlib.sha256(canon.encode("utf-8")).hexdigest()


# ---------------------------------------------------------------- propose
def validate_candidate(raw, repo_root):
    """结构化校验，返回规范化候选字段；不过抛 Reject 并逐项点名。"""
    if not isinstance(raw, dict):
        raise Reject(f"候选须为 JSON 对象，收到 {type(raw).__name__}")
    errors = []
    trigger_raw = norm(raw.get("trigger"))
    trigger = trigger_raw if trigger_raw in TRIGGERS else TRIGGER_ALIASES.get(trigger_raw)
    if not trigger:
        errors.append(
            f"trigger 不在枚举内：{trigger_raw!r}（允许 {sorted(TRIGGERS)} 或中文 {sorted(TRIGGER_ALIASES)}）")
    fields = {}
    for key, label in [
        ("fact", "事实 fact"), ("lesson", "教训 lesson"),
        ("target", "落点 target"), ("scope", "适用范围 scope"),
        ("expiry", "失效条件 expiry"), ("author", "作者席 author"),
    ]:
        fields[key] = norm(raw.get(key))
        if not fields[key]:
            errors.append(f"{label} 为空")
    author_seat = None
    if fields["author"]:
        try:
            author_seat = seat_identity(fields["author"], "作者席 author",
                                        allow_scan=True)
        except Reject as e:
            errors.append(str(e))
    evidence_raw = raw.get("evidence") or []
    if isinstance(evidence_raw, str):
        evidence_raw = [evidence_raw]
    evidence = []
    if not isinstance(evidence_raw, list) or not evidence_raw:
        errors.append("证据 evidence 为空（至少一条真实路径）")
        evidence_raw = evidence_raw if isinstance(evidence_raw, list) else []
    for ev in evidence_raw:
        try:
            evidence.append(normalize_evidence(ev, repo_root))
        except Reject as e:
            errors.append(str(e))
    # 落点若已写明 .md 路径，入册前先过路径闸，不等 apply 才发现越界
    tail = target_tail_path(fields["target"])
    if tail:
        try:
            checked_repo_path(tail, repo_root, "落点 target", must_md=True)
        except Reject as e:
            errors.append(str(e))
    if errors:
        raise Reject("候选校验不过：" + "；".join(errors))
    return {
        "trigger": trigger,
        "trigger_label": TRIGGERS[trigger],
        "fact": fields["fact"],
        "lesson": fields["lesson"],
        "target": fields["target"],
        "scope": fields["scope"],
        "expiry": fields["expiry"],
        "author": fields["author"],
        "author_seat": author_seat["id"],
        "evidence": sorted(set(evidence)),
        "relation": norm(raw.get("relation")) or "新增",
        "source": norm(raw.get("source")),
    }


def target_tail_path(target):
    for sep in (":", "："):
        if sep in str(target or ""):
            tail = str(target).split(sep, 1)[1].strip()
            if tail.lower().endswith(".md"):
                return tail
    return None


def candidate_fingerprint(c):
    # 指纹不含作者/来源：同一教训换作者重投仍算重复（制度 9.1）；
    # evidence 已归一，路径写法变体不绕去重。
    return fingerprint(
        {k: c[k] for k in ("trigger", "fact", "lesson", "target", "scope",
                           "expiry", "evidence")})


def propose_one(raw, store, repo_root, at=None):
    c = validate_candidate(raw, repo_root)
    fp = candidate_fingerprint(c)
    cid = "cand-" + fp[:12]
    path = store / "candidates.jsonl"
    with store_lock(store):
        rows = read_jsonl(path)
        for r in rows:
            if r.get("fingerprint") == fp:
                return {"ok": True, "duplicate": True, "id": r.get("id"),
                        "status": r.get("status"), "fingerprint": fp,
                        "note": "指纹重复，未重复入候选区"}
        rec = {
            "schema": SCHEMA_CANDIDATE, "id": cid, "fingerprint": fp,
            "status": "pending_review", "created_at": now_iso(at),
            **c, "review": None, "applied": None,
        }
        rows.append(rec)
        write_jsonl_atomic(path, rows)
    return {"ok": True, "duplicate": False, "id": cid,
            "status": "pending_review", "fingerprint": fp}


def cmd_propose(args):
    check_at(args)
    repo_root = repo_root_of(args)
    raw = {}
    if args.json_file:
        p = checked_repo_path(args.json_file, repo_root, "--json-file",
                              must_exist=True)
        raw = load_json_file(p, "--json-file")
        if not isinstance(raw, dict):
            raise Reject("--json-file 须为 JSON 对象")
    if args.data:
        raw.update(parse_data_arg(args.data))
    for key in ("trigger", "fact", "lesson", "target", "scope", "expiry",
                "author", "relation", "source"):
        v = getattr(args, key, None)
        if v:
            raw[key] = v
    if args.evidence:
        raw["evidence"] = args.evidence
    out = propose_one(raw, store_dir_of(args), repo_root, at=args.at)
    print(json.dumps(out, ensure_ascii=False))
    return 0


# ---------------------------------------------------------------- review
def cmd_review(args):
    check_at(args)
    store = store_dir_of(args)
    path = store / "candidates.jsonl"
    reviewer = seat_identity(args.reviewer, "审查席 reviewer")
    reason = norm(args.reason)
    if not reason:
        raise Reject("审查理由 reason 为空（通过/驳回都要留理由，驳回尤其）")
    with store_lock(store):
        rows = read_jsonl(path)
        rec = next((r for r in rows if r.get("id") == args.id), None)
        if rec is None:
            raise Reject(f"候选不存在：{args.id}")
        author = seat_identity(rec.get("author_seat") or rec.get("author"),
                               "作者席 author", allow_scan=True)
        if seats_conflict(author["id"], reviewer["id"]):
            raise Reject(f"作者不得自审：作者席 {rec.get('author')}（{author['id']}）"
                         f"与审查席 {reviewer['raw']}（{reviewer['id']}）同席")
        if rec.get("status") != "pending_review":
            raise Reject(f"候选状态为 {rec.get('status')}，只有 pending_review 可审"
                         "（改后重送须新候选并标注改了什么）")
        check_at_not_before(args.at, rec.get("created_at"), "候选创建时间")
        rec["status"] = "approved" if args.decision == "pass" else "rejected"
        rec["review"] = {
            "reviewer": reviewer["raw"], "reviewer_seat": reviewer["id"],
            "decision": args.decision, "reason": reason,
            "at": now_iso(args.at),
        }
        write_jsonl_atomic(path, rows)
    print(json.dumps({"ok": True, "id": args.id, "status": rec["status"],
                      "reviewer": reviewer["raw"],
                      "reviewer_seat": reviewer["id"]}, ensure_ascii=False))
    return 0


# ---------------------------------------------------------------- apply
def memory_path_of(args, rec, repo_root):
    raw = args.memory or target_tail_path(rec.get("target", ""))
    if not raw:
        raise Reject("未指定目标记忆文件：用 --memory <路径>，或候选落点写成"
                     "「专业记忆:<路径>.md」")
    path = checked_repo_path(raw, repo_root, "apply 目标记忆", must_md=True)
    outside_kit(path)
    return path


def entry_block(rec, date_str):
    marker = (f"<!-- learning-candidate:{rec['id']} "
              f"fingerprint:{rec.get('fingerprint', '')} -->")
    review = rec.get("review") or {}
    lines = [
        f"## 学习条目 {date_str} [{rec['id']}]",
        f"- 教训：{rec.get('lesson', '')}",
        f"- 事实：{rec.get('fact', '')}",
        f"- 来源：{rec.get('trigger_label', rec.get('trigger', ''))}；"
        f"作者席 {rec.get('author', '?')}；"
        f"审查席 {review.get('reviewer', '?')}（{review.get('decision', '?')}）；"
        f"证据 {'、'.join(rec.get('evidence') or [])}",
        f"- 适用范围：{rec.get('scope', '')}",
        f"- 失效条件：{rec.get('expiry', '')}",
        marker,
        "",
    ]
    return lines, marker


def split_blocks(lines):
    """学习条目块 [(start,end)]：块尾界为标记行（含其后一空行），
    块后人工笔记不随块移走。无标记的旧块以下一条目为界。"""
    starts = [i for i, l in enumerate(lines) if l.startswith("## 学习条目 ")]
    blocks = []
    for j, s in enumerate(starts):
        limit = starts[j + 1] if j + 1 < len(starts) else len(lines)
        end = limit
        for i in range(s, limit):
            if "<!-- learning-candidate:" in lines[i]:
                end = i + 1
                if end < limit and not lines[end].strip():
                    end += 1
                break
        blocks.append((s, end))
    return blocks


def enforce_line_limit(lines, memory_path, max_lines, date_str, keep_marker):
    """超限归档移动不删：先移最旧学习条目块，不够再移文件头部旧行；
    归档文件追加留存，活跃区留一行索引指针。返回 (新lines, 归档行数)。"""
    archived = []

    def pointer_line():
        return (f"- 归档索引：{memory_path.name}.archive.md"
                f"（learning-archive，超 {max_lines} 行上限移出，只移不删）")

    has_pointer = any("learning-archive" in l for l in lines)
    reserve = 0 if has_pointer else 1
    guard = 0
    while len(lines) + reserve > max_lines:
        guard += 1
        if guard > 100000:
            break
        blocks = split_blocks(lines)
        moved = False
        for s, e in blocks:
            block = lines[s:e]
            if any(keep_marker in l for l in block):
                continue  # 不归档刚回填的这条
            archived.extend(block)
            del lines[s:e]
            moved = True
            break
        if moved:
            continue
        idx = None
        for i, l in enumerate(lines):
            if i == 0 and l.startswith("#"):
                continue
            if "learning-archive" in l or keep_marker in l:
                continue
            if l.startswith("## 学习条目 ") and any(
                    keep_marker in x for x in lines[i:i + 12]):
                break
            idx = i
            break
        if idx is None:
            break  # 只剩刚回填块本身超限：如实保留，由调用方报告行数
        archived.append(lines.pop(idx))
    if archived:
        archive_path = memory_path.with_name(memory_path.name + ".archive.md")
        header = [f"## 归档 {date_str}（自 {memory_path.name} 移出，只移不删）", ""]
        old = archive_path.read_text(encoding="utf-8") if archive_path.exists() else \
            f"# {memory_path.name} 归档区\n\n"
        write_text_atomic(archive_path,
                          old.rstrip("\n") + "\n\n"
                          + "\n".join(header + archived).rstrip("\n") + "\n")
        if not any("learning-archive" in l for l in lines):
            pos = 1 if lines and lines[0].startswith("#") else 0
            lines.insert(pos, pointer_line())
    return lines, len(archived)


def cmd_apply(args):
    check_at(args)
    if args.max_lines > MAX_MEMORY_LINES:
        raise Reject(f"--max-lines {args.max_lines} 超制度硬上限 "
                     f"{MAX_MEMORY_LINES}（调高须用户批并记录）")
    if args.max_lines < 10:
        raise Reject("--max-lines 过小（<10），拒绝")
    store = store_dir_of(args)
    repo_root = repo_root_of(args)
    path = store / "candidates.jsonl"
    with store_lock(store):
        rows = read_jsonl(path)
        rec = next((r for r in rows if r.get("id") == args.id), None)
        if rec is None:
            raise Reject(f"候选不存在：{args.id}")
        if rec.get("status") not in ("approved", "applied"):
            raise Reject(
                f"候选状态为 {rec.get('status')}，只有审查 pass（approved）可回填；"
                "未审/驳回拒绝落盘记忆")
        memory_path = memory_path_of(args, rec, repo_root)
        # 幂等绑目标：已回填候选换目标文件拒绝，不许同一教训多处回填
        applied = rec.get("applied") or {}
        if rec.get("status") == "applied" and applied.get("memory"):
            bound = Path(str(applied["memory"])).resolve(strict=False)
            if bound != memory_path:
                raise Reject(f"候选已回填并绑定目标 {bound}，拒绝换目标 "
                             f"{memory_path} 再回填（幂等绑目标）")
        check_at_not_before(args.at, (rec.get("review") or {}).get("at"),
                            "审查时间")
        date_str = now_iso(args.at)[:10]
        block, marker = entry_block(rec, date_str)
        archive_path = memory_path.with_name(memory_path.name + ".archive.md")
        with memory_lock(memory_path):
            text = memory_path.read_text(encoding="utf-8") \
                if memory_path.exists() else ""
            arch_text = archive_path.read_text(encoding="utf-8") \
                if archive_path.exists() else ""
            marker_key = f"learning-candidate:{rec['id']}"
            in_active, in_archive = marker_key in text, marker_key in arch_text
            if in_active or in_archive:
                # 幂等：活跃区或归档区已有标记都不重复追加
                if rec.get("status") != "applied":
                    rec["status"] = "applied"
                    rec["applied"] = {
                        "memory": str(memory_path),
                        "memory_rel": memory_path.relative_to(repo_root).as_posix(),
                        "at": now_iso(args.at), "idempotent_replay": True,
                        "archived": bool(in_archive and not in_active)}
                    write_jsonl_atomic(path, rows)
                print(json.dumps(
                    {"ok": True, "id": args.id, "status": "applied",
                     "idempotent": True,
                     "archived": bool(in_archive and not in_active),
                     "memory": str(memory_path)}, ensure_ascii=False))
                return 0
            if rec.get("status") == "applied":
                raise Reject(f"候选已标记 applied 但目标 {memory_path} 与归档 "
                             f"{archive_path} 均无标记 {marker}，疑标记被删，"
                             "拒绝静默重加，先人工核对")
            lines = text.splitlines()
            if lines and lines[-1].strip():
                lines.append("")
            lines.extend(block)
            lines, archived = enforce_line_limit(
                lines, memory_path, args.max_lines, date_str, marker)
            write_text_atomic(memory_path,
                              "\n".join(lines).rstrip("\n") + "\n")
            rec["status"] = "applied"
            rec["applied"] = {
                "memory": str(memory_path),
                "memory_rel": memory_path.relative_to(repo_root).as_posix(),
                "at": now_iso(args.at), "archived_lines": archived,
                "memory_lines": len(lines)}
            write_jsonl_atomic(path, rows)
    print(json.dumps({"ok": True, "id": args.id, "status": "applied",
                      "idempotent": False, "memory": str(memory_path),
                      "memory_lines": len(lines), "archived_lines": archived,
                      "over_limit": len(lines) > args.max_lines},
                     ensure_ascii=False))
    return 0


# ---------------------------------------------------------------- eval
_MISSING = object()


def normalize_eval_raw(raw):
    """英文键与吏部种子中文键统一映射；多子串保留为 patterns 列表。

    种子：场景/期望行为/判定类型/来源事件/判定参数{path,contains[],
    not_contains[],field,equals}。contains 须全含、not_contains 须全不含，
    不拆成单子串丢判定强度。同一条同时带 contains+not_contains 时
    单条校验拒绝，eval-import 会拆为两条同源用例。
    """
    if not isinstance(raw, dict):
        raise Reject(f"评测用例须为 JSON 对象，收到 {type(raw).__name__}")
    params = raw.get("判定参数") or raw.get("params") or {}
    if not isinstance(params, dict):
        raise Reject("判定参数 params 须为 JSON 对象")
    check_type = norm(raw.get("check_type") or raw.get("判定类型"))
    contains = raw.get("contains", params.get("contains"))
    not_contains = raw.get("not_contains", params.get("not_contains"))
    patterns = raw.get("patterns", params.get("patterns"))
    if patterns is None and raw.get("pattern") is not None:
        patterns = raw.get("pattern")
    if patterns is None and params.get("pattern") is not None:
        patterns = params.get("pattern")
    if contains is not None and not_contains is not None and patterns is None:
        raise Reject("同一用例同时带 contains 与 not_contains，须拆为两条"
                     "（eval-import 自动拆分，eval-add 请分开添加）")
    if patterns is None:
        patterns = contains if check_type == "file_contains" else \
            not_contains if check_type == "file_not_contains" else None
    json_value = raw.get("json_value", _MISSING)
    if json_value is _MISSING:
        json_value = params.get("equals", params.get("json_value", _MISSING))
    return {
        "id": raw.get("id"),
        "scenario": raw.get("scenario") or raw.get("场景"),
        "expected": raw.get("expected") or raw.get("期望行为") or raw.get("期望"),
        "check_type": check_type,
        "source_event": raw.get("source_event") or raw.get("来源事件"),
        "target_file": (raw.get("target_file") or raw.get("目标文件")
                        or params.get("path") or params.get("target_file")
                        or params.get("路径")),
        "patterns": patterns,
        "json_path": (raw.get("json_path") or params.get("field")
                      or params.get("json_path") or params.get("字段")),
        "json_value": json_value,
        "author": raw.get("author") or raw.get("作者席") or raw.get("作者"),
    }


def expand_eval_raw(raw):
    """导入展开：contains+not_contains 并存拆两条（id 加后缀），其余一条。"""
    if not isinstance(raw, dict):
        raise Reject(f"评测用例须为 JSON 对象，收到 {type(raw).__name__}")
    params = raw.get("判定参数") or raw.get("params") or {}
    if not isinstance(params, dict):
        raise Reject("判定参数 params 须为 JSON 对象")
    contains = raw.get("contains", params.get("contains"))
    not_contains = raw.get("not_contains", params.get("not_contains"))
    if contains is None or not_contains is None:
        return [raw]
    base_id = norm(raw.get("id"))
    out = []
    for suffix, check_type, key, val in (
            ("contains", "file_contains", "contains", contains),
            ("not-contains", "file_not_contains", "not_contains", not_contains)):
        item = dict(raw)
        item_params = {k: v for k, v in params.items()
                       if k not in ("contains", "not_contains")}
        item_params[key] = val
        item["判定参数"] = item_params
        item.pop("contains", None)
        item.pop("not_contains", None)
        item["check_type"] = check_type
        item["判定类型"] = check_type
        if base_id:
            item["id"] = f"{base_id}-{suffix}"
        out.append(item)
    return out


def _clean_patterns(patterns, expected_raw, check_type, errors):
    """pattern 原样保存（不折叠空白、不 strip 内部/首尾），精确子串语义。"""
    if patterns is None:
        patterns = [expected_raw] if expected_raw else []
    if isinstance(patterns, str):
        patterns = [patterns]
    if not isinstance(patterns, list):
        errors.append("pattern/patterns 须为字符串或字符串列表")
        return []
    cleaned = []
    for pat in patterns:
        if not isinstance(pat, str) or not pat.strip():
            errors.append(f"pattern 含空项或非字符串：{pat!r}")
            continue
        if pat not in cleaned:
            cleaned.append(pat)
    if check_type in ("file_contains", "file_not_contains") and not cleaned:
        errors.append("file_contains/file_not_contains 须给 pattern(s)"
                      "（或 expected 作 pattern）")
    return cleaned


def eval_fingerprint(case):
    return fingerprint({
        "scenario": case["scenario"], "expected": case["expected"],
        "check_type": case["check_type"],
        "source_event": case["source_event"],
        "target_file": case["target_file"], "patterns": case["patterns"],
        "json_path": case["json_path"], "json_value": case["json_value"]})


def _legacy_eval_fingerprint(case):
    # 返工前单 pattern 格式指纹：旧用例仍可核，手改 pattern 两式都不符
    return fingerprint({
        "scenario": case.get("scenario"), "expected": case.get("expected"),
        "check_type": case.get("check_type"),
        "source_event": case.get("source_event"),
        "target_file": case.get("target_file"),
        "pattern": case.get("pattern"), "json_path": case.get("json_path"),
        "json_value": case.get("json_value")})


def validate_eval(raw, repo_root, default_author=None):
    raw = normalize_eval_raw(raw)
    errors = []
    scenario, expected = norm(raw["scenario"]), norm(raw["expected"])
    expected_raw = str(raw["expected"] or "").strip()
    check_type = raw["check_type"]
    source_event = norm(raw["source_event"])
    target_raw = str(raw["target_file"] or "").strip()
    json_path = norm(raw["json_path"])
    if not scenario:
        errors.append("场景 scenario 为空")
    if not expected:
        errors.append("期望 expected 为空")
    if check_type not in CHECK_TYPES:
        errors.append(f"判定类型 check_type 不在枚举内：{check_type!r}"
                      f"（允许 {list(CHECK_TYPES)}）")
    if not source_event:
        errors.append("来源事件 source_event 为空（失败即用例，须指明出处）")
    target_file = ""
    if not target_raw:
        errors.append("目标文件 target_file 为空")
    else:
        try:
            resolved = checked_repo_path(target_raw, repo_root,
                                         "eval 目标文件", relative_only=True)
            target_file = resolved.relative_to(repo_root).as_posix()
        except Reject as e:
            errors.append(str(e))
    patterns = _clean_patterns(raw["patterns"], expected_raw,
                               check_type, errors) \
        if check_type != "json_field_equals" else []
    if check_type == "json_field_equals":
        if not json_path:
            errors.append("json_field_equals 须给 json_path（点分路径）")
        if raw["json_value"] is _MISSING or raw["json_value"] is None:
            errors.append("json_field_equals 须给 json_value/equals")
    author_raw = norm(raw["author"]) or norm(default_author)
    author_seat = ""
    if author_raw:
        try:
            author_seat = seat_identity(author_raw, "用例作者席 author")["id"]
        except Reject as e:
            errors.append(str(e))
    case_id = norm(raw["id"])
    if case_id and not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]*", case_id):
        errors.append(f"用例 id 不合法：{case_id!r}（字母数字 . _ -）")
    if errors:
        raise Reject("评测用例校验不过：" + "；".join(errors))
    case = {
        "scenario": scenario, "expected": expected,
        "check_type": check_type, "source_event": source_event,
        "target_file": target_file, "patterns": patterns,
        "pattern": patterns[0] if patterns else "",
        "json_path": json_path,
        "json_value": None if raw["json_value"] is _MISSING
        else raw["json_value"],
        "author": author_raw, "author_seat": author_seat,
    }
    case["fingerprint"] = eval_fingerprint(case)
    case["id"] = case_id or ("eval-" + case["fingerprint"][:12])
    case["schema"] = SCHEMA_EVAL
    return case


def validate_stored_case(case, repo_root):
    """落盘用例复算指纹：手改 pattern/字段、目标越界、缺字段一律点名拦。"""
    cid = norm(case.get("id")) or "<无id>"
    if case.get("check_type") in ("file_contains", "file_not_contains") \
            and not case.get("patterns") and not case.get("pattern"):
        raise Reject(f"用例 {cid} 缺 pattern/patterns（疑手删判定），拒绝运行")
    try:
        normalized = validate_eval(case, repo_root)
    except Reject as e:
        raise Reject(f"用例 {cid} 落盘校验不过：{e}")
    stored_fp = str(case.get("fingerprint") or "")
    if stored_fp not in (eval_fingerprint(normalized),
                         _legacy_eval_fingerprint(case)):
        raise Reject(f"用例 {cid} 指纹不符（疑手改 pattern/字段凑绿），"
                     "拒绝运行；改用例须走审查换新 id")
    normalized["id"] = cid
    normalized["fingerprint"] = stored_fp
    if case.get("created_at"):
        normalized["created_at"] = case["created_at"]
    return normalized


def load_eval_cases(store, repo_root):
    cases = [validate_stored_case(c, repo_root)
             for c in read_jsonl(store / "eval_cases.jsonl")]
    seen_id, seen_fp = set(), set()
    for c in cases:
        if c["id"] in seen_id:
            raise Reject(f"评测集含重复用例 id：{c['id']}，拒绝运行")
        if c["fingerprint"] in seen_fp:
            raise Reject(f"评测集含重复指纹用例：{c['id']}，拒绝运行")
        seen_id.add(c["id"])
        seen_fp.add(c["fingerprint"])
    return cases


def cmd_eval_add(args):
    check_at(args)
    repo_root = repo_root_of(args)
    raw = {}
    if args.data:
        raw.update(parse_data_arg(args.data))
    for key in ("id", "scenario", "expected", "check_type", "source_event",
                "target_file", "pattern", "json_path", "author"):
        v = getattr(args, key, None)
        if v:
            raw[key] = v
    if args.json_value is not None:
        try:
            raw["json_value"] = json.loads(args.json_value)
        except json.JSONDecodeError:
            raw["json_value"] = args.json_value
    case = validate_eval(raw, repo_root)
    store = store_dir_of(args)
    path = store / "eval_cases.jsonl"
    with store_lock(store):
        rows = load_eval_cases(store, repo_root)
        for r in rows:
            if r["fingerprint"] == case["fingerprint"]:
                print(json.dumps({"ok": True, "duplicate": True, "id": r["id"],
                                  "note": "指纹重复，未重复添加"},
                                 ensure_ascii=False))
                return 0
            if r["id"] == case["id"]:
                raise Reject(f"用例 id 已存在且内容不同：{case['id']}"
                             "（不许覆盖/删用例凑绿，换 id 或走基线审查）")
        case["created_at"] = now_iso(args.at)
        rows.append(case)
        write_jsonl_atomic(path, rows)
    print(json.dumps({"ok": True, "duplicate": False, "id": case["id"]},
                     ensure_ascii=False))
    return 0


def cmd_eval_import(args):
    """批量导入吏部种子（中文键）：逐条校验、指纹去重、报告三数。

    任一条拒绝或 id 冲突则整批不导入（原子），报告点名；重跑全去重。
    """
    check_at(args)
    repo_root = repo_root_of(args)
    author = seat_identity(args.author, "导入作者席 author")
    seed_path = checked_repo_path(args.file, repo_root, "eval-import 文件",
                                  must_exist=True)
    doc = load_json_file(seed_path, "eval-import 文件")
    if isinstance(doc, dict):
        schema = doc.get("schema")
        if schema and schema not in ("console-learning-evals/v1", SCHEMA_EVAL):
            raise Reject(f"eval-import 文件 schema 不认：{schema!r}（{seed_path}）")
        seed_cases = doc.get("cases")
    elif isinstance(doc, list):
        seed_cases = doc
    else:
        seed_cases = None
    if not isinstance(seed_cases, list) or not seed_cases:
        raise Reject(f"eval-import 文件无 cases 列表：{seed_path}")
    expanded, rejected = [], []
    for item in seed_cases:
        try:
            for raw in expand_eval_raw(item):
                expanded.append(validate_eval(raw, repo_root,
                                              default_author=author["raw"]))
        except Reject as e:
            rejected.append({"id": norm(item.get("id")) if isinstance(item, dict)
                             else "", "reason": str(e)})
    store = store_dir_of(args)
    imported, duplicates = [], []
    with store_lock(store):
        rows = load_eval_cases(store, repo_root)
        by_fp = {r["fingerprint"]: r for r in rows}
        by_id = {r["id"]: r for r in rows}
        for case in expanded:
            if case["fingerprint"] in by_fp:
                duplicates.append(by_fp[case["fingerprint"]]["id"])
            elif case["id"] in by_id:
                rejected.append({"id": case["id"],
                                 "reason": "id 已存在且内容不同，拒绝覆盖"})
            else:
                case["created_at"] = now_iso(args.at)
                imported.append(case)
                by_fp[case["fingerprint"]] = case
                by_id[case["id"]] = case
        if rejected:
            report = {"ok": False, "file": str(seed_path),
                      "seed_cases": len(seed_cases),
                      "expanded_cases": len(expanded),
                      "imported": [], "imported_count": 0,
                      "duplicates": duplicates,
                      "duplicate_count": len(duplicates),
                      "rejected": rejected, "rejected_count": len(rejected),
                      "note": "有拒绝项，整批未导入（原子）"}
            print(json.dumps(report, ensure_ascii=False))
            print(f"eval-import 拦截：{len(rejected)} 条拒绝，整批未导入",
                  file=sys.stderr)
            return 1
        if imported:
            write_jsonl_atomic(store / "eval_cases.jsonl", rows + imported)
        total = len(rows) + len(imported)
    print(json.dumps(
        {"ok": True, "file": str(seed_path), "seed_cases": len(seed_cases),
         "expanded_cases": len(expanded),
         "imported": [c["id"] for c in imported],
         "imported_count": len(imported), "duplicates": duplicates,
         "duplicate_count": len(duplicates), "rejected": [],
         "rejected_count": 0,
         "patterns_total": sum(len(c["patterns"]) for c in expanded),
         "total_cases_in_store": total}, ensure_ascii=False))
    return 0


def run_case(case, repo_root):
    try:
        target = checked_repo_path(case["target_file"], repo_root,
                                   "eval 目标文件", relative_only=True)
    except Reject as e:
        return False, str(e)
    if not target.is_file():
        return False, f"目标文件不存在：{case['target_file']}"
    try:
        text = target.read_text(encoding="utf-8", errors="replace")
    except OSError as e:
        return False, f"目标文件读不了：{e}"
    ct = case["check_type"]
    if ct == "file_contains":
        missing = [p for p in case["patterns"] if p not in text]
        return (not missing,
                "含全部 patterns" if not missing else f"不含 pattern：{missing!r}")
    if ct == "file_not_contains":
        present = [p for p in case["patterns"] if p in text]
        return (not present,
                "不含全部 patterns" if not present
                else f"仍含 pattern：{present!r}")
    if ct == "json_field_equals":
        try:
            data = json.loads(text)
        except json.JSONDecodeError as e:
            return False, f"目标不是合法 JSON：{e}"
        cur = data
        for part in case["json_path"].split("."):
            if isinstance(cur, dict) and part in cur:
                cur = cur[part]
            elif isinstance(cur, list) and part.isdigit() and int(part) < len(cur):
                cur = cur[int(part)]
            else:
                return False, f"json_path 不存在：{case['json_path']}（卡在 {part}）"
        ok = cur == case["json_value"]
        return ok, (f"{case['json_path']}={cur!r}" if ok
                    else f"{case['json_path']}={cur!r} ≠ 期望 {case['json_value']!r}")
    return False, f"未知判定类型：{ct}"


def baseline_path_of(args, store):
    if not args.baseline:
        return store / "eval_baseline.json"
    p = Path(args.baseline).expanduser()
    cand = p if p.is_absolute() else store / p
    resolved = cand.resolve(strict=False)
    if not is_within(resolved, store) or resolved == store \
            or resolved.suffix.lower() != ".json":
        raise Reject(f"--baseline 须为候选区 store 内 .json 文件，拒绝："
                     f"{args.baseline}（realpath {resolved}，store {store}）")
    return resolved


def load_baseline(path):
    if not path.exists():
        return None
    doc = load_json_file(path, "基线文件")
    if not isinstance(doc, dict) or not isinstance(doc.get("results"), list):
        raise Reject(f"基线文件格式不对（须对象含 results 列表）：{path}")
    seen = set()
    for r in doc["results"]:
        if not isinstance(r, dict) or not norm(r.get("id")) \
                or not isinstance(r.get("pass"), bool):
            raise Reject(f"基线文件 results 条目格式不对：{path}（{r!r}）")
        if r["id"] in seen:
            raise Reject(f"基线文件含重复 id {r['id']}：{path}")
        seen.add(r["id"])
    fps = doc.get("case_fingerprints") or {}
    if not isinstance(fps, dict):
        raise Reject(f"基线文件 case_fingerprints 格式不对：{path}")
    return doc


def _anchor_warnings(cases, repo_root):
    """file_contains 锚点脆弱性警告（只警告，不改 pass/fail 与基线语义）。

    锚点仅剩注释/docstring（实现拆走后靠属实描述撑绿）或目标为巨型
    待拆文件时点名，拆分/精简前提前发现；判定实现见
    eval_anchor_audit.py，校验器不可用明标 audit_unavailable 不假绿。
    """
    try:
        import eval_anchor_audit
        return eval_anchor_audit.audit_cases(cases, repo_root)["warnings"]
    except Exception as e:
        return [{"case_id": None, "target_file": None, "pattern": None,
                 "kind": "audit_unavailable", "occurrences": [],
                 "detail": f"锚点校验器不可用：{e}"}]


def cmd_eval_run(args):
    check_at(args)
    store = store_dir_of(args)
    repo_root = repo_root_of(args)
    baseline_reviewer = None
    baseline_reason = norm(getattr(args, "baseline_reason", None))
    if args.write_baseline:
        if not norm(getattr(args, "baseline_reviewer", None)) \
                or not baseline_reason:
            raise Reject("写基线须带 --baseline-reviewer <审查席> 与 "
                         "--baseline-reason <理由>（基线变更逐条全审，"
                         "失败方不得一键吸收新失败）")
        baseline_reviewer = seat_identity(args.baseline_reviewer,
                                          "基线审查席 baseline-reviewer")
    with store_lock(store):
        cases = load_eval_cases(store, repo_root)
        if not cases:
            # 删至空集先读基线点名被删 id，不许以「评测集为空」掩盖删用例；
            # 无基线（或基线无 id）才报空集未建
            empty_baseline_path = baseline_path_of(args, store)
            empty_baseline = load_baseline(empty_baseline_path)
            deleted_cases = []
            for r in (empty_baseline or {}).get("results", []):
                if r["id"] not in deleted_cases:
                    deleted_cases.append(r["id"])
            for cid in (empty_baseline or {}).get("case_fingerprints") or {}:
                if cid not in deleted_cases:
                    deleted_cases.append(cid)
            if deleted_cases:
                print(json.dumps({
                    "ok": False, "total": 0, "passed": 0, "failing": [],
                    "new_failures": deleted_cases, "known_failures": [],
                    "deleted_cases": deleted_cases, "changed_cases": [],
                    "baseline": str(empty_baseline_path), "results": [],
                    "anchor_warnings": [],
                }, ensure_ascii=False))
                print(f"回归拦截：评测集被删至空集，被删用例 "
                      f"deleted_cases {deleted_cases}，不许删用例凑绿；"
                      "先恢复用例或经审查重建基线", file=sys.stderr)
                return 1
            raise Reject("评测集为空（未建）：先 eval-add/eval-import 沉淀用例，"
                         "不得宣称已防退步")
        if baseline_reviewer:
            for c in cases:
                if c.get("author_seat") and seats_conflict(
                        c["author_seat"], baseline_reviewer["id"]):
                    raise Reject(
                        f"基线审查席 {baseline_reviewer['raw']}"
                        f"（{baseline_reviewer['id']}）与用例 {c['id']} 作者席 "
                        f"{c.get('author')} 同席，拒绝自审吸收基线")
        results = []
        for case in cases:
            ok, detail = run_case(case, repo_root)
            results.append({"id": case["id"], "pass": ok, "detail": detail,
                            "source_event": case.get("source_event", "")})
        baseline_path = baseline_path_of(args, store)
        baseline = load_baseline(baseline_path)
        base_pass = {r["id"]: r["pass"]
                     for r in (baseline or {}).get("results", [])}
        current_ids = {c["id"] for c in cases}
        # 删用例不可见即凑绿：基线有、用例集无判新失败点名
        deleted_cases = [i for i in base_pass if i not in current_ids] \
            if baseline else []
        base_fps = (baseline or {}).get("case_fingerprints") or {}
        changed_cases = [c["id"] for c in cases
                         if c["id"] in base_fps
                         and base_fps[c["id"]] != c["fingerprint"]]
        failing = [r["id"] for r in results if not r["pass"]]
        if baseline is None:
            new_failures = list(failing)  # 无基线失败即拦，不假装对比过
        else:
            new_failures = [i for i in failing if base_pass.get(i) is not False]
        for extra in deleted_cases + changed_cases:
            if extra not in new_failures:
                new_failures.append(extra)
        known_failures = [i for i in failing if i not in new_failures]
        out = {
            "ok": not new_failures, "total": len(results),
            "passed": sum(1 for r in results if r["pass"]),
            "failing": failing, "new_failures": new_failures,
            "known_failures": known_failures,
            "deleted_cases": deleted_cases, "changed_cases": changed_cases,
            "baseline": str(baseline_path) if baseline else None,
            "results": results,
            "anchor_warnings": _anchor_warnings(cases, repo_root),
        }
        if args.write_baseline:
            absorbed = {"absorbed_failures": failing,
                        "absorbed_deleted_cases": deleted_cases,
                        "absorbed_changed_cases": changed_cases}
            write_text_atomic(baseline_path, json.dumps(
                {"schema": "learning-eval-baseline/v1", "at": now_iso(args.at),
                 "reviewer": baseline_reviewer["raw"],
                 "reviewer_seat": baseline_reviewer["id"],
                 "reason": baseline_reason, **absorbed,
                 "case_fingerprints": {c["id"]: c["fingerprint"]
                                       for c in cases},
                 "results": [{"id": r["id"], "pass": r["pass"]}
                             for r in results]},
                ensure_ascii=False, indent=1) + "\n")
            out["baseline_written"] = str(baseline_path)
            out.update(absorbed)
            out["baseline_reviewer"] = baseline_reviewer["raw"]
            out["baseline_reason"] = baseline_reason
            if failing or deleted_cases or changed_cases:
                print(f"基线吸收留痕：审查席 {baseline_reviewer['raw']} "
                      f"理由「{baseline_reason}」吸收失败 {failing}、"
                      f"被删用例 {deleted_cases}、变更用例 {changed_cases}",
                      file=sys.stderr)
    print(json.dumps(out, ensure_ascii=False))
    for w in out.get("anchor_warnings", []):
        if w.get("kind") in ("fragile", "missing", "parse_error",
                             "audit_unavailable"):
            print(f"锚点警告[{w['kind']}] {w.get('case_id')} "
                  f"{w.get('target_file')} pattern={w.get('pattern')!r}："
                  f"{w.get('detail')}", file=sys.stderr)
    if new_failures:
        print(f"回归拦截：新失败 {new_failures}（含被删用例 {deleted_cases}、"
              f"变更用例 {changed_cases}），不许生效，先修或回滚；"
              "不许删用例凑绿", file=sys.stderr)
        return 1
    return 0


# ---------------------------------------------------------------- scan
def scan_candidates(args, store, repo_root):
    """从虚报册条目与 receipts 生成 pending 草稿；只入候选区，不落盘记忆。"""
    author = seat_identity(args.author, "scan 作者席 author", allow_scan=True)
    # 触发来源留痕（execution_loop 收尾自动触发时带任务 id→状态）；
    # source 不入指纹，重复触发仍指纹去重、不重复候选
    tag = norm(getattr(args, "trigger_source", ""))
    suffix = f"|trigger:{tag}" if tag else ""
    drafts, malformed = [], []
    fr_raw = args.false_report or "docs/虚报册.md"
    fr_path = checked_repo_path(fr_raw, repo_root, "scan 虚报册")
    if fr_path.is_file():
        in_register = False
        for line in fr_path.read_text(encoding="utf-8").splitlines():
            if line.startswith("## "):
                in_register = "册子" in line
                continue
            if not in_register or not line.startswith("- "):
                continue
            entry = norm(line[2:])
            if not entry:
                continue
            drafts.append({
                "trigger": "false_report",
                "fact": f"虚报册条目：{entry[:300]}",
                "lesson": "宣称须有可核验证据；同类宣称交付前先跑闸门并附证据路径，"
                          "关闭前沉淀一条回归用例（草稿，待审查定稿）",
                "target": "评测用例/专业记忆（待审查定落点）",
                "scope": "同类宣称与交付回执",
                "expiry": "条目闭环且对应回归用例通过后复审",
                "author": author["raw"],
                "evidence": [fr_path.relative_to(repo_root).as_posix()],
                "source": "scan:false-report" + suffix,
            })
    receipts_raw = args.receipts or "backend/data/receipts"
    receipts_dir = checked_repo_path(receipts_raw, repo_root, "scan receipts",
                                     allow_dir=True)
    if receipts_dir.exists() and not receipts_dir.is_dir():
        raise Reject(f"scan receipts 不是目录：{receipts_raw}")
    if receipts_dir.is_dir():
        for f in sorted(receipts_dir.glob("*.json")):
            try:
                data = json.loads(f.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError):
                malformed.append(f.name)
                continue
            if not isinstance(data, dict):
                malformed.append(f.name)
                continue
            errors = data.get("errors") or []
            if isinstance(errors, str):
                errors = [errors]
            elif not isinstance(errors, list):
                errors = [str(errors)]
            kind = norm(data.get("kind"))
            result = norm(data.get("result")).lower()
            if not errors and kind != "gate_violation" and result not in (
                    "fail", "failed", "reject", "rejected", "封驳", "不通过"):
                continue
            fact_bits = [f"回执 {f.name}"]
            if data.get("task_id"):
                fact_bits.append(f"task={data['task_id']}")
            if kind:
                fact_bits.append(f"kind={kind}")
            if errors:
                fact_bits.append("errors=" + "；".join(norm(e) for e in errors)[:300])
            drafts.append({
                "trigger": "false_report" if "false" in kind else "review_reject",
                "fact": " ".join(fact_bits),
                "lesson": "派活/交付前先过对应闸门并核对回执格式与证据，"
                          "同类拦截关闭前沉淀回归用例（草稿，待审查定稿）",
                "target": "评测用例/专业记忆（待审查定落点）",
                "scope": "同类派活与交付回执",
                "expiry": "对应闸门连续通过且回归用例通过后复审",
                "author": author["raw"],
                "evidence": [f.resolve().relative_to(repo_root).as_posix()],
                "source": "scan:receipts" + suffix,
            })
    created, duplicates, skipped = [], [], []
    for d in drafts:
        try:
            out = propose_one(d, store, repo_root, at=args.at)
        except Reject as e:
            skipped.append(str(e))
            continue
        (duplicates if out["duplicate"] else created).append(out["id"])
    return {"ok": True, "drafts": len(drafts), "created_pending": created,
            "duplicates": duplicates, "skipped": skipped,
            "malformed_receipts": malformed,
            "note": "只产 pending_review 草稿，未自动落盘记忆；须独立审后 apply"}


def cmd_scan(args):
    check_at(args)
    out = scan_candidates(args, store_dir_of(args), repo_root_of(args))
    print(json.dumps(out, ensure_ascii=False))
    return 0


def cmd_list(args):
    store = store_dir_of(args)
    rows = read_jsonl(store / "candidates.jsonl")
    if args.status:
        rows = [r for r in rows if r.get("status") == args.status]
    print(json.dumps({"count": len(rows), "candidates": [
        {"id": r.get("id"), "status": r.get("status"),
         "trigger": r.get("trigger"), "author": r.get("author"),
         "author_seat": r.get("author_seat"),
         "lesson": r.get("lesson")} for r in rows]}, ensure_ascii=False))
    return 0


# ---------------------------------------------------------------- routine
def _capture(fn, ns):
    """在进程内调用 cmd_* 并捕获输出，返回 (code, stdout_json或None, stderr)。"""
    buf, err = io.StringIO(), io.StringIO()
    with redirect_stdout(buf), redirect_stderr(err):
        try:
            code = fn(ns)
        except Reject as e:
            return 1, None, str(e)
        except OSError as e:
            return 1, None, f"文件操作失败（{e}）"
    out = buf.getvalue().strip()
    parsed = None
    if out:
        try:
            parsed = json.loads(out.splitlines()[-1])
        except json.JSONDecodeError:
            parsed = None
    return code, parsed, err.getvalue().strip()


def cmd_routine(args):
    """吏部定时回填例程（确定性、零模型，宿主巡检 cron 调用）。

    口径：仅吏部席（libu-li）可跑；approved 候选逐条 apply 回填
    （落点未定 .md 且未给 --memory 的只列 apply_blocked，不猜落点）；
    pending_review 只列清单、绝不回填；rejected/applied 只计数；
    eval-run 全跑对比基线，新失败 exit 1。永不自动写/吸收基线——
    基线缺失明标 baseline_status=待他席审查吸收，须审查席走
    eval-run --write-baseline --baseline-reviewer --baseline-reason。
    每轮摘要追加 <store>/routine-log.jsonl 留痕（cron 首轮自动运行
    以此为据，手动跑带 caller 区分不冒充无人触发）。
    """
    check_at(args)
    seat = seat_identity(args.seat, "例程席 seat")
    if seat["id"] != "libu-li":
        raise Reject(f"routine 是吏部定时回填例程，仅吏部席（libu-li）可跑，"
                     f"收到 {seat['raw']}（{seat['id']}），拒绝代跑回填")
    if args.max_lines > MAX_MEMORY_LINES or args.max_lines < 10:
        raise Reject(f"--max-lines {args.max_lines} 不合法（10–{MAX_MEMORY_LINES}）")
    store = store_dir_of(args)
    outside_kit(store / "routine-log.jsonl")
    rows = read_jsonl(store / "candidates.jsonl")
    pending = [{"id": r.get("id"), "trigger": r.get("trigger"),
                "author": r.get("author"), "lesson": r.get("lesson")}
               for r in rows if r.get("status") == "pending_review"]
    applied_now, apply_blocked, apply_errors = [], [], []
    for rec in rows:
        if rec.get("status") != "approved":
            continue
        if not args.memory and not target_tail_path(rec.get("target", "")):
            apply_blocked.append({
                "id": rec.get("id"),
                "reason": "候选落点未定 .md 记忆文件，例程不猜落点；"
                          "审查定落点或吏部显式 --memory 后下轮回填"})
            continue
        ns = SimpleNamespace(store=args.store, repo_root=args.repo_root,
                             id=rec.get("id"), memory=args.memory,
                             max_lines=args.max_lines, at=args.at)
        code, out, err = _capture(cmd_apply, ns)
        if code == 0 and out:
            applied_now.append({"id": rec.get("id"),
                                "memory": out.get("memory"),
                                "idempotent": bool(out.get("idempotent"))})
        else:
            apply_errors.append({"id": rec.get("id"),
                                 "error": err or f"apply exit {code}"})
    eval_ns = SimpleNamespace(store=args.store, repo_root=args.repo_root,
                              baseline=args.baseline, write_baseline=False,
                              baseline_reviewer=None, baseline_reason=None,
                              at=args.at)
    eval_code, eval_out, eval_err = _capture(cmd_eval_run, eval_ns)
    if eval_out is None:
        eval_summary = {"ok": False, "error": eval_err or "eval-run 无输出",
                        "new_failures": []}
    else:
        eval_summary = {k: eval_out.get(k) for k in (
            "ok", "total", "passed", "failing", "new_failures",
            "known_failures", "deleted_cases", "changed_cases", "baseline")}
        if eval_err:
            eval_summary["stderr"] = eval_err
    baseline = eval_summary.get("baseline")
    out = {
        "ok": eval_code == 0 and not apply_errors,
        "seat": seat["id"], "caller": norm(args.caller) or "manual",
        "at": now_iso(args.at),
        "pending_review": pending,
        "pending_count": len(pending),
        "applied_now": applied_now,
        "apply_blocked": apply_blocked,
        "apply_errors": apply_errors,
        "rejected_count": sum(1 for r in rows
                              if r.get("status") == "rejected"),
        "already_applied_count": sum(1 for r in rows
                                     if r.get("status") == "applied"),
        "eval": eval_summary,
        "baseline_status": ("已建立（对比中）" if baseline else
                            "待他席审查吸收：基线未写，例程不自批；"
                            "审查席走 eval-run --write-baseline"),
        "note": "未审只列清单不回填；已审回填走 apply 幂等绑目标；"
                "eval 新失败 exit 1 报警，不删用例凑绿",
    }
    with store_lock(store):
        with open(store / "routine-log.jsonl", "a", encoding="utf-8") as f:
            f.write(json.dumps(
                {k: out[k] for k in ("at", "caller", "ok", "pending_count",
                                     "applied_now", "apply_blocked",
                                     "apply_errors", "baseline_status")}
                | {"eval_ok": eval_summary.get("ok"),
                   "eval_total": eval_summary.get("total"),
                   "eval_new_failures": eval_summary.get("new_failures")},
                ensure_ascii=False) + "\n")
            f.flush()
            os.fsync(f.fileno())
    print(json.dumps(out, ensure_ascii=False))
    if apply_errors:
        print(f"例程报警：{len(apply_errors)} 条已审候选回填失败 "
              f"{[e['id'] for e in apply_errors]}，下轮重试前先核落点/权限",
              file=sys.stderr)
    return 0 if out["ok"] else 1


# ---------------------------------------------------------------- selftest
def cmd_selftest(_args):
    import io
    from contextlib import redirect_stderr, redirect_stdout

    checks = []

    def check(name, cond, detail=""):
        checks.append((name, bool(cond), detail))
        print(f"{'PASS' if cond else 'FAIL'} {name}"
              + (f" {detail}" if detail and not cond else ""))

    def run(argv):
        buf, err = io.StringIO(), io.StringIO()
        with redirect_stdout(buf), redirect_stderr(err):
            try:
                code = main(argv)
            except Reject as e:
                return 1, buf.getvalue(), str(e)
            except SystemExit as e:
                code = e.code if isinstance(e.code, int) else 2
        return code, buf.getvalue(), err.getvalue()

    with tempfile.TemporaryDirectory() as td:
        root = Path(td)
        store = root / "store"
        (root / "evidence.md").write_text("证据\n", encoding="utf-8")
        base = ["--store", str(store), "--repo-root", str(root)]

        def propose(**kw):
            d = {"trigger": "review_reject", "fact": "封驳：无证据报完成",
                 "lesson": "报完成前先核证据落盘", "target": "专业记忆:MEMORY.md",
                 "scope": "全部交付", "expiry": "闸门程序化后复审",
                 "author": "gongbu", "evidence": ["evidence.md"]}
            d.update(kw)
            return run(base + ["propose", "--data",
                               json.dumps(d, ensure_ascii=False)])

        code, out, _ = propose()
        cid = json.loads(out)["id"] if code == 0 else ""
        check("propose 入候选 pending",
              code == 0 and json.loads(out)["status"] == "pending_review")
        code, out, _ = propose()
        check("指纹去重不重复入册", code == 0
              and json.loads(out)["duplicate"] is True
              and len(read_jsonl(store / "candidates.jsonl")) == 1)
        dup_variants = all(
            json.loads(propose(evidence=[ev])[1]).get("duplicate") is True
            for ev in ("./evidence.md", str(root / "evidence.md")))
        check("证据路径变体归一去重", dup_variants
              and len(read_jsonl(store / "candidates.jsonl")) == 1)
        code, _, err = propose(trigger="瞎编触发")
        check("trigger 枚举外拒绝", code == 1 and "枚举" in err)
        code, _, err = propose(evidence=["不存在.md"], fact="另一事实")
        check("证据路径不存在拒绝", code == 1 and "不存在" in err)
        code, _, err = propose(evidence=["."], fact="目录证据")
        check("证据为目录拒绝", code == 1)
        code, _, err = propose(author="nobody-xyz", fact="杜撰作者")
        check("杜撰作者席拒绝", code == 1 and "登记席位" in err)
        code, _, err = run(["--repo-root", str(root), "propose", "--data",
                            json.dumps({"trigger": "review_reject",
                                        "fact": "倒签", "lesson": "x",
                                        "target": "专业记忆:MEMORY.md",
                                        "scope": "s", "expiry": "e",
                                        "author": "gongbu",
                                        "evidence": ["evidence.md"]},
                                       ensure_ascii=False),
                            "--at", "2000-01-01T00:00:00+08:00"])
        check("--at 无 --store 拒绝倒签", code == 1 and "隔离" in err
              and not (root / "backend").exists())
        code, _, err = run(base + ["apply", "--id", cid])
        check("未审拒绝回填", code == 1 and "只有审查 pass" in err
              and not (root / "MEMORY.md").exists())
        alias_rejects = all(
            run(base + ["review", "--id", cid, "--reviewer", who,
                        "--decision", "pass", "--reason", "自审试试"])[0] == 1
            for who in ("gongbu", "工部", "gongbu-1", "nobody-xyz",
                        "learning-scan"))
        check("自审/别名同席/杜撰席/扫描口径审查全拒", alias_rejects)
        code, _, _ = run(base + ["review", "--id", cid, "--reviewer", "刑部",
                                 "--decision", "pass", "--reason", "证据成立"])
        check("独立审 pass（中文席名归一）", code == 0)

        # 封驳1：apply 路径穿越五例，目标哈希不变、不建归档
        outside = root.parent / f"{root.name}-outside.py"
        outside.write_text("\n".join(f"code{i}" for i in range(250)) + "\n",
                           encoding="utf-8")
        outside_hash = hashlib.sha256(outside.read_bytes()).hexdigest()
        escape_name = f"escape-{root.name}.md"
        (root / "code.py").write_text("x=1\n", encoding="utf-8")
        link = root / "link.md"
        try:
            link.symlink_to(outside)
            has_link = True
        except OSError:
            has_link = False
        trav = [str(outside), f"../{escape_name}", "code.py"]
        if has_link:
            trav.append("link.md")
        trav_ok = all(run(base + ["apply", "--id", cid, "--memory", t])[0] == 1
                      for t in trav)
        check("apply 仓外/../非.md/符号链接越界全拒且不改文件",
              trav_ok
              and hashlib.sha256(outside.read_bytes()).hexdigest() == outside_hash
              and not (root.parent / escape_name).exists()
              and not Path(str(outside) + ".archive.md").exists()
              and (root / "code.py").read_text(encoding="utf-8") == "x=1\n")
        outside.unlink(missing_ok=True)

        code, out, _ = run(base + ["apply", "--id", cid])
        mem = (root / "MEMORY.md").read_text(encoding="utf-8") \
            if (root / "MEMORY.md").exists() else ""
        check("apply 回填带来源/范围/失效/标记",
              code == 0 and "报完成前先核证据落盘" in mem
              and "适用范围" in mem and "失效条件" in mem
              and f"learning-candidate:{cid}" in mem)
        code, out, _ = run(base + ["apply", "--id", cid])
        check("apply 幂等不重复追加", code == 0
              and json.loads(out)["idempotent"] is True
              and (root / "MEMORY.md").read_text(encoding="utf-8")
              .count(f"learning-candidate:{cid}") == 1)
        code, _, err = run(base + ["apply", "--id", cid,
                                   "--memory", "OTHER.md"])
        check("apply 幂等绑目标换文件拒绝", code == 1 and "绑定目标" in err
              and not (root / "OTHER.md").exists())

        code, out, _ = propose(fact="另一件事实", lesson="另一条教训")
        cid2 = json.loads(out)["id"]
        code, _, _ = run(base + ["review", "--id", cid2, "--reviewer", "xingbu",
                                 "--decision", "reject", "--reason", ""])
        check("驳回无理由拒绝", code == 1)
        code, _, _ = run(base + ["review", "--id", cid2, "--reviewer", "xingbu",
                                 "--decision", "reject", "--reason", "证据不足"])
        rec2 = [r for r in read_jsonl(store / "candidates.jsonl")
                if r["id"] == cid2][0]
        check("驳回留理由落盘", code == 0 and rec2["status"] == "rejected"
              and rec2["review"]["reason"] == "证据不足")
        code, _, _ = run(base + ["apply", "--id", cid2])
        check("驳回拒绝回填", code == 1)

        # 超限归档：块尾标记为界，块后人工笔记保留活跃区
        big = root / "BIG.md"
        big_lines = ["# 记忆"] + [f"填充行{i}" for i in range(190)] + [
            "## 学习条目 2026-01-01 [cand-old]", "- 教训：旧教训勿删",
            "<!-- learning-candidate:cand-old fingerprint:x -->", "",
            "人工笔记：块后保留"]
        big.write_text("\n".join(big_lines) + "\n", encoding="utf-8")
        code, out, _ = propose(fact="超限事实", lesson="超限时归档不删",
                               target="专业记忆:BIG.md")
        cid3 = json.loads(out)["id"]
        run(base + ["review", "--id", cid3, "--reviewer", "xingbu",
                    "--decision", "pass", "--reason", "成立"])
        code, out, _ = run(base + ["apply", "--id", cid3])
        big_text = big.read_text(encoding="utf-8")
        archive = root / "BIG.md.archive.md"
        arch_text = archive.read_text(encoding="utf-8") if archive.exists() else ""
        check("超 200 行归档移动不删+指针+块后人工行保留",
              code == 0 and len(big_text.splitlines()) <= 200
              and "旧教训勿删" in arch_text and "learning-archive" in big_text
              and "超限时归档不删" in big_text
              and "人工笔记：块后保留" in big_text,
              f"lines={len(big_text.splitlines())}")

        # 标记已归档后重 apply 不回活跃区
        code, out, _ = propose(fact="归档幂等事实", lesson="归档后不重加",
                               target="专业记忆:MEM2.md")
        cid4 = json.loads(out)["id"]
        run(base + ["review", "--id", cid4, "--reviewer", "xingbu",
                    "--decision", "pass", "--reason", "成立"])
        run(base + ["apply", "--id", cid4])
        mem2 = root / "MEM2.md"
        kept = [l for l in mem2.read_text(encoding="utf-8").splitlines()
                if cid4 not in l and "归档后不重加" not in l]
        mem2.write_text("\n".join(kept) + "\n", encoding="utf-8")
        (root / "MEM2.md.archive.md").write_text(
            f"# 归档\n\n<!-- learning-candidate:{cid4} fingerprint:x -->\n",
            encoding="utf-8")
        code, out, _ = run(base + ["apply", "--id", cid4])
        check("标记在归档区重 apply 幂等不回活跃区",
              code == 0 and json.loads(out)["archived"] is True
              and cid4 not in mem2.read_text(encoding="utf-8"))

        # 双 store 同记忆顺序回填都落盘（并发在单测）
        store2 = root / "store2"
        base2 = ["--store", str(store2), "--repo-root", str(root)]
        d = {"trigger": "review_reject", "fact": "第二路事实",
             "lesson": "第二路教训", "target": "专业记忆:MEMORY.md",
             "scope": "全部交付", "expiry": "复审", "author": "bingbu-1",
             "evidence": ["evidence.md"]}
        code, out, _ = run(base2 + ["propose", "--data",
                                    json.dumps(d, ensure_ascii=False)])
        cid5 = json.loads(out)["id"]
        run(base2 + ["review", "--id", cid5, "--reviewer", "xingbu",
                     "--decision", "pass", "--reason", "成立"])
        code, _, _ = run(base2 + ["apply", "--id", cid5])
        mem_now = (root / "MEMORY.md").read_text(encoding="utf-8")
        check("双 store 同记忆回填都落盘",
              code == 0 and cid in mem_now and cid5 in mem_now)

        # 回归用例：三判定 + pattern 空白 + 基线闸
        (root / "doc.md").write_text("含关键词甲\n", encoding="utf-8")
        (root / "doc2.md").write_text("a  b\n", encoding="utf-8")
        (root / "state.json").write_text(json.dumps({"a": {"b": 3}}),
                                        encoding="utf-8")
        for argv in [
            ["eval-add", "--scenario", "文档含甲", "--expected", "含甲",
             "--check-type", "file_contains", "--target-file", "doc.md",
             "--pattern", "关键词甲", "--source-event", "虚报册条目X",
             "--author", "gongbu"],
            ["eval-add", "--scenario", "文档不含乙", "--expected", "不含乙",
             "--check-type", "file_not_contains", "--target-file", "doc.md",
             "--pattern", "关键词乙", "--source-event", "封驳Y",
             "--author", "gongbu"],
            ["eval-add", "--scenario", "状态 b=3", "--expected", "b 为 3",
             "--check-type", "json_field_equals", "--target-file", "state.json",
             "--json-path", "a.b", "--json-value", "3",
             "--source-event", "真机故障Z", "--author", "gongbu"],
            ["eval-add", "--scenario", "双空格", "--expected", "双空格",
             "--check-type", "file_contains", "--target-file", "doc2.md",
             "--pattern", "a  b", "--source-event", "封驳W",
             "--author", "gongbu"],
        ]:
            code, _, err = run(base + argv)
            if code != 0:
                check(f"eval-add {argv[2]}", False, err)
        stored = read_jsonl(store / "eval_cases.jsonl")
        check("pattern 双空格原样存储不折叠",
              any(c.get("patterns") == ["a  b"] for c in stored))
        code, _, err = run(base + ["eval-add", "--scenario", "仓外",
                                   "--expected", "x", "--check-type",
                                   "file_contains", "--target-file",
                                   "/etc/hostname", "--pattern", "x",
                                   "--source-event", "封驳"])
        code2, _, _ = run(base + ["eval-add", "--scenario", "绝对仓内",
                                  "--expected", "x", "--check-type",
                                  "file_contains", "--target-file",
                                  str(root / "doc.md"), "--pattern", "x",
                                  "--source-event", "封驳"])
        check("eval 仓外/绝对路径目标全拒", code == 1 and code2 == 1)
        code, _, err = run(base + ["eval-run", "--write-baseline"])
        check("无审查席/理由写基线拒绝", code == 1 and "baseline-reviewer" in err)
        code, _, err = run(base + ["eval-run", "--write-baseline",
                                   "--baseline-reviewer", "工部",
                                   "--baseline-reason", "自审吸收"])
        check("基线审查席与用例作者同席拒绝", code == 1 and "同席" in err)
        code, out, _ = run(base + ["eval-run", "--write-baseline",
                                   "--baseline-reviewer", "xingbu",
                                   "--baseline-reason", "首批基线逐条审过"])
        base_doc = json.loads((store / "eval_baseline.json")
                              .read_text(encoding="utf-8"))
        check("eval-run 全过写基线带审查留痕",
              code == 0 and json.loads(out)["passed"] == 4
              and base_doc["reviewer_seat"] == "xingbu"
              and base_doc["reason"] == "首批基线逐条审过"
              and base_doc["absorbed_failures"] == [])
        (root / "doc.md").write_text("关键词没了\n", encoding="utf-8")
        code, out, _ = run(base + ["eval-run"])
        failing_id = json.loads(out)["new_failures"][0] \
            if code == 1 and json.loads(out)["new_failures"] else ""
        check("回归新失败 exit1 拦下", code == 1 and bool(failing_id))
        check("失败不删用例凑绿",
              len(read_jsonl(store / "eval_cases.jsonl")) == 4)
        code, out, err = run(base + ["eval-run", "--write-baseline",
                                     "--baseline-reviewer", "刑部",
                                     "--baseline-reason", "吸收已知失败待修"])
        base_doc = json.loads((store / "eval_baseline.json")
                              .read_text(encoding="utf-8"))
        check("吸收新失败须审查留痕并点名清单",
              code == 1 and base_doc["absorbed_failures"] == [failing_id]
              and failing_id in err)
        code, out, _ = run(base + ["eval-run"])
        check("吸收后同批失败转 known 明标",
              code == 0 and json.loads(out)["known_failures"] == [failing_id])
        (root / "doc.md").write_text("含关键词甲\n", encoding="utf-8")
        code, _, _ = run(base + ["eval-run"])
        check("修复后回归恢复绿", code == 0)

        cases_path = store / "eval_cases.jsonl"
        cases_text = cases_path.read_text(encoding="utf-8")
        rows = read_jsonl(cases_path)
        deleted_id = next(c["id"] for c in rows
                          if c["check_type"] == "file_not_contains")
        write_jsonl_atomic(cases_path,
                           [c for c in rows if c["id"] != deleted_id])
        code, out, _ = run(base + ["eval-run"])
        check("删用例判新失败点名被删 id",
              code == 1 and json.loads(out)["deleted_cases"] == [deleted_id])
        # 删至空集：先读基线按 deleted_cases 点名全部被删 id，不报空集未建
        all_ids = [c["id"] for c in rows]
        cases_path.write_text("", encoding="utf-8")
        code, out, err = run(base + ["eval-run"])
        empty_out = json.loads(out) if out.strip() else {}
        check("删至空集点名基线全部被删 id",
              code == 1 and empty_out.get("deleted_cases") == all_ids
              and empty_out.get("new_failures") == all_ids
              and all(i in err for i in all_ids))
        cases_path.write_text(cases_text, encoding="utf-8")
        rows = read_jsonl(cases_path)
        for c in rows:
            if c.get("patterns") == ["关键词甲"]:
                c["patterns"] = ["关键词"]
                c["pattern"] = "关键词"
        write_jsonl_atomic(cases_path, rows)
        code, _, err = run(base + ["eval-run"])
        check("手改 pattern 指纹不符拦截", code == 1 and "指纹不符" in err)
        cases_path.write_text(cases_text, encoding="utf-8")
        baseline_path = store / "eval_baseline.json"
        baseline_text = baseline_path.read_text(encoding="utf-8")
        baseline_path.write_text("{坏基线", encoding="utf-8")
        code, _, err = run(base + ["eval-run"])
        check("坏基线 Reject 点名无 traceback",
              code == 1 and "eval_baseline.json" in err
              and "Traceback" not in err)
        baseline_path.write_text(baseline_text, encoding="utf-8")

        # eval-import：中文键种子、多子串全含、混合拆分、去重报告
        seed = {"schema": "console-learning-evals/v1", "cases": [
            {"id": "LEARN-T1", "场景": "含甲", "期望行为": "含甲与含",
             "判定类型": "file_contains", "来源事件": "封驳T1",
             "判定参数": {"path": "doc.md", "contains": ["关键词甲", "含"]}},
            {"id": "LEARN-T2", "场景": "不含乙", "期望行为": "不含乙",
             "判定类型": "file_not_contains", "来源事件": "封驳T2",
             "判定参数": {"path": "doc.md", "not_contains": ["关键词乙"]}},
            {"id": "LEARN-T3", "场景": "b=3", "期望行为": "b 为 3",
             "判定类型": "json_field_equals", "来源事件": "故障T3",
             "判定参数": {"path": "state.json", "field": "a.b", "equals": 3}},
            {"id": "LEARN-T4", "场景": "混合", "期望行为": "含甲不含乙",
             "判定类型": "file_contains", "来源事件": "封驳T4",
             "判定参数": {"path": "doc.md", "contains": ["关键词甲"],
                          "not_contains": ["关键词乙"]}},
        ]}
        (root / "seed.json").write_text(json.dumps(seed, ensure_ascii=False),
                                        encoding="utf-8")
        code, out, err = run(base + ["eval-import", "--file", "seed.json"])
        imp = json.loads(out) if out.strip() else {}
        check("eval-import 中文键导入报告对账",
              code == 0 and imp.get("seed_cases") == 4
              and imp.get("expanded_cases") == 5
              and imp.get("imported_count") == 5
              and imp.get("patterns_total") == 5, err)
        code, out, _ = run(base + ["eval-import", "--file", "seed.json"])
        imp = json.loads(out) if out.strip() else {}
        check("eval-import 重跑去重不重复",
              code == 0 and imp.get("imported_count") == 0
              and imp.get("duplicate_count") == 5)
        code, out, _ = run(base + ["eval-run"])
        check("导入后 eval-run 全过",
              code == 0 and json.loads(out)["passed"] == 9)
        (root / "state.json").write_text(json.dumps({"a": {"b": 4}}),
                                        encoding="utf-8")
        code, out, _ = run(base + ["eval-run"])
        check("改坏锚点对应新失败 exit1",
              code == 1 and "LEARN-T3" in json.loads(out)["new_failures"])
        (root / "state.json").write_text(json.dumps({"a": {"b": 3}}),
                                        encoding="utf-8")

        # scan 草稿：虚报册 + receipts，只 pending 不落盘记忆
        (root / "docs").mkdir()
        (root / "docs" / "虚报册.md").write_text(
            "# 虚报册\n\n## 机制\n\n- 机制行不算条目\n\n## 册子\n\n"
            "- 2026-12-19 [工部] 示例虚报条目，闭环。\n", encoding="utf-8")
        rc = root / "receipts"
        rc.mkdir()
        (rc / "gate-violation-x.json").write_text(json.dumps(
            {"kind": "gate_violation", "task_id": "T1", "errors": ["缺审查"]},
            ensure_ascii=False), encoding="utf-8")
        (rc / "bad.json").write_text("[1,2]", encoding="utf-8")
        before = (root / "MEMORY.md").read_text(encoding="utf-8")
        code, out, _ = run(base + ["scan", "--false-report", "docs/虚报册.md",
                                   "--receipts", "receipts"])
        scan_out = json.loads(out) if code == 0 else {}
        rows = read_jsonl(store / "candidates.jsonl")
        drafts = [r for r in rows if str(r.get("source", "")).startswith("scan:")]
        check("scan 生成 pending 草稿不落盘记忆+坏回执点名",
              code == 0 and len(scan_out.get("created_pending", [])) == 2
              and scan_out.get("malformed_receipts") == ["bad.json"]
              and all(r["status"] == "pending_review" for r in drafts)
              and all(r["author_seat"] == "learning-scan" for r in drafts)
              and (root / "MEMORY.md").read_text(encoding="utf-8") == before)
        code, out, _ = run(base + ["scan", "--false-report", "docs/虚报册.md",
                                   "--receipts", "receipts"])
        check("scan 重跑指纹去重", code == 0
              and len(json.loads(out)["created_pending"]) == 0
              and len(json.loads(out)["duplicates"]) == 2)

        # routine 吏部例程：未审只列清单不回填、已审回填、非吏部拒跑
        code, out, _ = propose(fact="例程未审事实", lesson="例程不得回填未审")
        cid_pending = json.loads(out)["id"]
        code, out, _ = propose(fact="例程已审事实", lesson="例程回填已审条目")
        cid_approved = json.loads(out)["id"]
        run(base + ["review", "--id", cid_approved, "--reviewer", "xingbu",
                    "--decision", "pass", "--reason", "证据成立"])
        code, out, err = run(base + ["routine", "--seat", "gongbu-1"])
        check("routine 非吏部席拒绝代跑", code == 1 and "吏部" in err)
        code, out, err = run(base + ["routine", "--caller", "selftest"])
        rout = json.loads(out) if out.strip() else {}
        mem = (root / "MEMORY.md").read_text(encoding="utf-8")
        check("routine 已审回填+未审只列清单不回填",
              code == 0
              and [a["id"] for a in rout.get("applied_now", [])] == [cid_approved]
              and cid_pending in [p["id"] for p in rout.get("pending_review", [])]
              and "例程回填已审条目" in mem
              and "例程不得回填未审" not in mem
              and rout.get("eval", {}).get("ok") is True
              and (store / "routine-log.jsonl").is_file(), err)
        code, out, _ = run(base + ["routine", "--caller", "selftest"])
        rout = json.loads(out) if out.strip() else {}
        check("routine 重跑幂等不重复回填",
              code == 0 and rout.get("applied_now") == []
              and (root / "MEMORY.md").read_text(encoding="utf-8")
              .count(f"learning-candidate:{cid_approved}") == 1)
        # 基线新失败：改坏锚点后 routine eval 全跑 exit 1 点名
        (root / "state.json").write_text(json.dumps({"a": {"b": 4}}),
                                        encoding="utf-8")
        code, out, _ = run(base + ["routine", "--caller", "selftest"])
        rout = json.loads(out) if out.strip() else {}
        check("routine 基线新失败 exit1 点名",
              code == 1 and rout.get("ok") is False
              and "LEARN-T3" in rout.get("eval", {}).get("new_failures", []))
        (root / "state.json").write_text(json.dumps({"a": {"b": 3}}),
                                        encoding="utf-8")

    failed = [c for c in checks if not c[1]]
    print(f"selftest {len(checks) - len(failed)}/{len(checks)} PASS")
    return 1 if failed else 0


# ---------------------------------------------------------------- main
def build_parser():
    p = argparse.ArgumentParser(description="学习闭环：候选→独立审→记忆回填→回归用例")
    p.add_argument("--store", help="候选区目录，默认在仓库根下的 backend/data/learning。安装版请指定包外目录")
    p.add_argument("--repo-root", help="证据和记忆的相对路径基准。安装版回填时请指定安装包外的仓库根")
    sub = p.add_subparsers(dest="cmd", required=True)

    sp = sub.add_parser("propose", help="提交复盘候选（校验+去重，入 pending_review）")
    sp.add_argument("--data", help="候选 JSON 字符串")
    sp.add_argument("--json-file", help="候选 JSON 文件（仓库根内）")
    for k in ("trigger", "fact", "lesson", "target", "scope", "expiry",
              "author", "relation", "source"):
        sp.add_argument("--" + k.replace("_", "-"))
    sp.add_argument("--evidence", action="append",
                    help="证据路径（可重复，须为已存在文件）")
    sp.add_argument("--at", help="隔离演练时间（须与 --store 同用）")
    sp.set_defaults(fn=cmd_propose)

    sp = sub.add_parser("review", help="独立审（审查席≠作者，名册归一）")
    sp.add_argument("--id", required=True)
    sp.add_argument("--reviewer", required=True)
    sp.add_argument("--decision", required=True, choices=("pass", "reject"))
    sp.add_argument("--reason", required=True)
    sp.add_argument("--at")
    sp.set_defaults(fn=cmd_review)

    sp = sub.add_parser("apply", help="审过候选回填目标记忆（仓库内 .md、幂等绑目标、超限归档不删）")
    sp.add_argument("--id", required=True)
    sp.add_argument("--memory", help="目标记忆文件（缺省取候选落点冒号后 .md 路径）")
    sp.add_argument("--max-lines", type=int, default=MAX_MEMORY_LINES)
    sp.add_argument("--at")
    sp.set_defaults(fn=cmd_apply)

    sp = sub.add_parser("eval-add", help="沉淀失败回归用例（目标仓库内相对路径）")
    sp.add_argument("--data")
    for k in ("id", "scenario", "expected", "source_event", "target_file",
              "pattern", "json_path", "author"):
        sp.add_argument("--" + k.replace("_", "-"))
    sp.add_argument("--check-type", choices=CHECK_TYPES)
    sp.add_argument("--json-value")
    sp.add_argument("--at")
    sp.set_defaults(fn=cmd_eval_add)

    sp = sub.add_parser("eval-import",
                        help="批量导入种子用例（中文键/多子串全含/去重报告）")
    sp.add_argument("--file", required=True, help="种子 JSON（仓库根内）")
    sp.add_argument("--author", default="libu-li",
                    help="导入作者席（默认吏部 libu-li）")
    sp.add_argument("--at")
    sp.set_defaults(fn=cmd_eval_import)

    sp = sub.add_parser("eval-run", help="跑回归用例并与基线对比（新失败 exit 1）")
    sp.add_argument("--baseline", help="基线文件（默认 <store>/eval_baseline.json，须在 store 内）")
    sp.add_argument("--write-baseline", action="store_true",
                    help="把本次结果写为新基线（须审查席+理由留痕）")
    sp.add_argument("--baseline-reviewer", help="基线审查席（不得为用例作者）")
    sp.add_argument("--baseline-reason", help="基线变更理由（留痕入基线）")
    sp.add_argument("--at")
    sp.set_defaults(fn=cmd_eval_run)

    sp = sub.add_parser("scan", help="扫描虚报册+receipts 生成 pending 草稿")
    sp.add_argument("--false-report", help="虚报册路径（默认 docs/虚报册.md）")
    sp.add_argument("--receipts", help="receipts 目录（默认 backend/data/receipts）")
    sp.add_argument("--author", default=SCAN_AUTHOR)
    sp.add_argument("--trigger-source",
                    help="触发来源留痕（如 execution:<id>→完成），不入指纹去重")
    sp.add_argument("--at")
    sp.set_defaults(fn=cmd_scan)

    sp = sub.add_parser("routine",
                        help="吏部定时回填例程：已审 apply/未审列清单/eval 全跑")
    sp.add_argument("--seat", default="libu-li",
                    help="例程席（仅吏部 libu-li，默认）")
    sp.add_argument("--caller", default="manual",
                    help="调用来源留痕（cron 传 watchdog-cron，手动默认 manual）")
    sp.add_argument("--memory",
                    help="已审候选缺省回填目标（仓内 .md；不给则只回填落点已定者）")
    sp.add_argument("--max-lines", type=int, default=MAX_MEMORY_LINES)
    sp.add_argument("--baseline", help="基线文件（默认 <store>/eval_baseline.json）")
    sp.add_argument("--at")
    sp.set_defaults(fn=cmd_routine)

    sp = sub.add_parser("list", help="列候选")
    sp.add_argument("--status")
    sp.set_defaults(fn=cmd_list)

    sp = sub.add_parser("selftest", help="隔离自测全覆盖")
    sp.set_defaults(fn=cmd_selftest)
    return p


def main(argv=None):
    args = build_parser().parse_args(argv)
    try:
        return args.fn(args)
    except Reject as e:
        print(f"拦截：{e}", file=sys.stderr)
        return 1
    except OSError as e:
        print(f"拦截：文件操作失败（{e}），拒绝运行", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
