"""Export up to 100 private, detached Orca GitHub Issue processing receipts.

python3 -IB scripts/export_issue_intake.py --processed-copy /absolute/copy \
  --output /absolute/private/issues.json [--include-titles]

Supply a separate, owner-only folder containing ONLY copies from processed/.
Never point this tool at an actual queue. No raw webhooks, keys or network.
Repository names are replaced with deterministic tags. Keep the result private.
"""
import argparse
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import stat
import sys

backend = Path(__file__).resolve().parents[1] / "backend"
sys.path[:0] = [str(backend), str(backend / "orca")]
import github_issue_queue as queue


def require(ok):
    if not ok:
        raise ValueError("invalid receipt copy")


def private(path):
    info = path.lstat()
    require(path.is_absolute() and path.resolve() == path and stat.S_ISDIR(info.st_mode)
            and info.st_uid == os.getuid() and not info.st_mode & 0o077)
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_DIRECTORY)
    if not os.path.samestat(info, os.fstat(fd)):
        os.close(fd)
        raise ValueError("changed directory")
    return fd


def project(key, raw, titles):
    record = json.loads(raw)
    require(set(record) <= {"version", "status", "digest", "inbox", "proposalRequest"}
            and type(record["version"]) is int and record["version"] == 1
            and record["status"] == "processed" and queue._valid_digest(record["digest"]))
    summary = record["inbox"]
    require(summary["kind"] in ("issue", "issue_update", "issue_comment", "issue_status")
            and queue._valid_inbox_summary(summary, "github"))
    url = re.fullmatch(r"https://github\.com/([A-Za-z0-9_.-]{1,100}/[A-Za-z0-9_.-]{1,100})/issues/([1-9][0-9]{0,19})",
                       summary["url"])
    require(url and summary["reference"] == "#" + url[2] and
            not any(s in (".", "..") for s in url[1].split("/")))
    if summary["kind"] != "issue_status":
        require(queue._valid_proposal_request(record.get("proposalRequest")))
    stamp = summary["receivedAt"]
    require(stamp is None or 0 <= stamp <= 253402300799)
    item = {name: summary[name] for name in ("kind", "reference", "receivedAt", "ticketStatus") if name in summary}
    item.update(id=key, source="github", queue="github_issues", status="processed",
                repositoryTag=sha256(url[1].lower().encode("ascii")).hexdigest(),
                title=summary["title"] if titles else "")
    return item


def collect(path, titles):
    require(not {".github-issue-inbox", "processed", "pending", "processing", "failed"}.intersection(path.parts))
    require(not any((path.parent / name).exists() for name in ("pending", "processing", "failed", ".queue.lock")))
    # The original validation must use the repository's own console-core.
    require(not queue._rust_disabled() and
            queue._console_core_bin() == backend / "core-rust/target/release/console-core")
    directory = private(path)
    try:
        items = []
        with os.scandir(directory) as entries:
            for entry in entries:
                require(len(items) < 100 and re.fullmatch(r"[0-9a-f]{64}\.json", entry.name))
                info = entry.stat(follow_symlinks=False)
                require(stat.S_ISREG(info.st_mode) and info.st_uid == os.getuid() and
                        not info.st_mode & 0o077 and info.st_nlink == 1 and 0 < info.st_size <= 16384)
                fd = os.open(entry.name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=directory)
                with os.fdopen(fd, "rb") as source:
                    require(os.path.samestat(info, os.fstat(fd)))
                    raw = source.read(16385)
                    require(len(raw) == info.st_size and info.st_ctime_ns == os.fstat(fd).st_ctime_ns)
                items.append(project(entry.name[:-5], raw, titles))
        require(items)
        items.sort(key=lambda i: (i["receivedAt"] or 0, i["id"]), reverse=True)
        return {"enabled": True, "limit": 100, "items": items}
    finally:
        os.close(directory)


def export(path, output, titles=False):
    require(output.suffix == ".json" and path != output.parent)
    data = collect(path, titles)
    raw = json.dumps(data, ensure_ascii=False, allow_nan=False).encode("utf-8")
    directory = private(output.parent)
    try:
        fd = os.open(output.name, os.O_WRONLY | os.O_NOFOLLOW | os.O_CREAT | os.O_EXCL,
                     0o600, dir_fd=directory)
        with os.fdopen(fd, "wb") as target:
            target.write(raw)
            target.flush()
            os.fsync(fd)
        os.fsync(directory)
    finally:
        os.close(directory)
    return len(data["items"])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--processed-copy", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--include-titles", action="store_true", help="仅经允许时附带原标题，标题可能含私密信息")
    args = parser.parse_args()
    try:
        count = export(args.processed_copy, args.output, args.include_titles)
    except (OSError, TypeError, ValueError, AttributeError, KeyError, RecursionError, OverflowError):
        sys.exit("导出未完成。请核对独立私有副本、回执格式、原版校验工具及全新输出位置。")
    print(f"已导出 {count} 条本机处理摘要。只交给获准查看的人。")
