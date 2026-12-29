"""One independent reviewer's narrow, opt-in rehearsal mandate. No execution or private keys."""
from pathlib import Path
import os
import re
import stat
import time

from .review_sources import (COSTS, DUPLICATES, HANDOVER, INVENTORY, HEX, checksum,
                             digest, directory, parse, read, require)

OBJECTIVES = dict(inventory=INVENTORY, duplicates=DUPLICATES, handover=HANDOVER, costs=COSTS,
                  questions=DUPLICATES)
FAMILY = "zhan.local.recompute.v1"
QUESTION_FAMILY = FAMILY + ".questions"
QUESTION_SCOPE = "whole-batch-read-only-duplicates-v1"
_LIMIT = 1024 * 1024


def declared_objective(trust):
    """A narrower public offer cannot authorize or promise a reviewer is online."""
    family = trust.get("family", "")
    if not isinstance(family, str) or not family.startswith(FAMILY):
        return None
    choices = {FAMILY + "." + kind: name for kind, name in OBJECTIVES.items()}
    require(family in choices, "未识别的本机独审范围")
    return choices[family]


def _root(folder):
    root = directory(folder)
    require(root.parent != root and root != Path.home() and not any(p.startswith(".") for p in root.parts)
            and not any(root.is_relative_to(p) for p in ("/proc", "/sys", "/dev")), "请单独准备本机演练材料")
    return root


def _sealed(data):
    """Only a registered samples copy can be inside a private XDG dot-directory."""
    data = directory(data, private=True)
    root = directory(data/"samples", private=True)
    require(root != Path.home() and not data.name.startswith(".")
            and not any(root.is_relative_to(p) for p in ("/proc", "/sys", "/dev")))
    seal = data/"project.json"
    version = _stamp(seal.stat(follow_symlinks=False))
    expected = parse(read(seal, 16384))["sources"]
    require(isinstance(expected, str) and HEX.fullmatch(expected))
    require(version == _stamp(seal.stat(follow_symlinks=False)))
    return root, expected, version


def reference(folder):
    """Freeze a reviewer-supplied, independent catalogue before the workbench exists."""
    return _catalogue(_root(folder))[0]


def sealed_project_reference(data):
    root, expected, version = _sealed(data)
    rows, _ = _catalogue(root)
    require(digest({row["path"]:row["sha256"] for row in rows}) == expected
            and _sealed(data) == (root, expected, version), "项目原件已改变。")
    return rows


def verified_contents(folder, inventory, *, sealed):
    """Return exactly the bytes hashed in this check. Never retain trust across checks."""
    require(inventory is None or (isinstance(inventory, dict) and 1 <= len(inventory) <= 99))
    if sealed:
        root, expected, version = _sealed(folder.parent)
        require(root == folder and (inventory is None or digest(inventory) == expected), "项目原件已改变。")
    else:
        root = _root(folder)
    rows, files = _catalogue(root, inventory, contents=True)
    if inventory is not None:
        require(files.keys() == inventory.keys(), "材料与工单封存的版本不符。")
    if sealed:
        require(digest({row["path"]:row["sha256"] for row in rows}) == expected
                and _sealed(folder.parent) == (root, expected, version), "项目原件已改变。")
    return files


def _stamp(info):
    return (info.st_dev, info.st_ino, info.st_uid, info.st_mode, info.st_nlink,
            info.st_size, info.st_ctime_ns, info.st_mtime_ns)


def _catalogue(root, inventory=None, *, contents=False):
    # Pin parents by fd. A late rewrite of an earlier sibling must also invalidate
    # the read, so recheck the whole tree's identities after collecting the bytes.
    rows, files, stamps = [], {}, {}
    total = folders = 0
    flags = os.O_RDONLY | os.O_NOFOLLOW
    owner = os.getuid()
    file_limit, limit = (2, 4) if contents else (24, 96)

    def walk(fd, prefix, parent, verify):
        nonlocal folders, total
        require(parent.st_uid == owner and _stamp(os.fstat(fd)) == _stamp(parent), "参考目录发生变动")
        if not verify:
            folders += 1
            require(folders <= 512, "参考材料目录过多")
        with os.scandir(fd) as children:
            for item in children:
                name = prefix + item.name
                info = item.stat(follow_symlinks=False)
                if verify:
                    require(stamps.pop(name, None) == _stamp(info), "参考材料发生变动")
                else:
                    require(len(name) <= 240 and item.name not in ("target", "node_modules", "__pycache__")
                            and not item.name.startswith(".") and info.st_dev == parent.st_dev and info.st_uid == owner
                            and not re.search(r"[\\\x00-\x1f\x7f-\x9f]", name), "参考材料路径不合要求")
                    stamps[name] = _stamp(info)
                if stat.S_ISDIR(info.st_mode):
                    child = os.open(item.name, flags | os.O_DIRECTORY, dir_fd=fd)
                    try:
                        walk(child, name + "/", info, verify)
                    finally:
                        os.close(child)
                elif not verify:
                    require(stat.S_ISREG(info.st_mode) and info.st_nlink == 1 and len(rows) < 99,
                            "只接受最多 99 份普通参考文件")
                    require(inventory is None or name in inventory, "材料与工单封存的版本不符。")
                    total += info.st_size
                    require(info.st_size <= file_limit*_LIMIT and total <= limit*_LIMIT, "参考材料超过大小限制")
                    with os.fdopen(os.open(item.name, flags | os.O_NONBLOCK, dir_fd=fd), "rb") as stream:
                        require(_stamp(os.fstat(stream.fileno())) == stamps[name])
                        raw = stream.read(info.st_size + 1)
                        require(len(raw) == info.st_size and _stamp(os.fstat(stream.fileno())) == stamps[name])
                    sha = checksum(raw)
                    if inventory is not None:
                        require(sha == inventory[name], "材料与工单封存的版本不符。")
                    if contents:
                        files[name] = raw
                    rows.append((name, sha))
        require(_stamp(parent) == _stamp(os.fstat(fd)), "参考目录发生变动")

    initial = root.stat(follow_symlinks=False)
    fd = os.open(root, flags | os.O_DIRECTORY)
    try:
        walk(fd, "", initial, False)
        require(rows, "参考材料为空")
        walk(fd, "", initial, True)
        require(not stamps and _stamp(directory(root).stat()) == _stamp(initial), "参考目录发生变动")
    finally:
        os.close(fd)
    return [dict(path=name, sha256=sha) for name, sha in sorted(rows)], files


def appointment(data, originals, reviewer, kind, expires):
    permit = dict(version=1, rehearsal=True, objective=OBJECTIVES[kind], project=digest(str(data)),
                source=digest(str(data/"samples")), projectId="p-"+digest([str(data/"samples"),str(data/"work")])[:24],
                originals=originals, reviewer=reviewer, expires=expires)
    if kind == "questions":
        require(reviewer["family"] == QUESTION_FAMILY, "需由独审员单独授权整批只读查重问法")
        permit["wording"] = QUESTION_SCOPE
    return permit


def select(packet, mandate, previous=None):
    """Exact by default. Only the opt-in question mandate may accept a rechecked paraphrase."""
    grant = packet["authorization"]
    require(mandate["version"] == 1 and time.time() < mandate["expires"] and
            packet["scope"]["project_root_digest"] == mandate["source"] and
            packet["scope"]["project_id"] == mandate["projectId"], "任期已过或演练路径不匹配")
    require(packet["recomputed"] is True and packet["rehearsal"] is True and mandate["rehearsal"] is True
            and len(packet["goals"])==1, "只允许一张本机演练订单")
    goal, = packet["goals"]
    gid, plan = goal["goal"],goal["plan"]
    if "wording" in mandate or "wording" in grant or mandate["reviewer"]["family"] == QUESTION_FAMILY:
        require(mandate["reviewer"]["family"] == QUESTION_FAMILY
                and mandate["objective"] == DUPLICATES and type(goal["paraphrased"]) is bool
                and mandate.get("wording") == grant.get("wording") == QUESTION_SCOPE,
                "原话不在本次整批只读查重授权内")
    else:
        require(goal["paraphrased"] is False, "目标与独审员预先指定的原话不符")
    require(grant["objectives"][plan] == mandate["objective"],
            "目标与独审员预先指定的原话不符")
    require(grant["inventory"] == mandate["originals"] and grant["files"] == len(mandate["originals"]) > 0,
            "原件集合与独审员预先核准的材料不符")
    require(packet["reviewerFingerprint"] == checksum(bytes.fromhex(mandate["reviewer"]["public_key"])),
            "接收人不是本次独审员")
    binding = dict(goal=gid, original=goal["original"], plan=plan, order=grant["order"],
                   scope=packet["scope"], appointment=digest(mandate))
    require(previous is None or binding==previous, "目标、原话、计划或任期已经变化")
    money, units = packet["settlement"],goal["units"]
    require(money["steps"]==money["settled"]==len(units)==len(money["entries"])
            and money["tokens"]==money["unknown"]==money["conflicts"]==0, "执行结算未完成")
    matches = {(e["goal"],e["unit"],e["receipt"]) for e in money["entries"]}
    require(len(matches)==len(units) and matches=={(gid,u["unit"],u["receipt"]) for u in units},
            "结算与执行回执没有一一对应")
    return binding, *wave(units, grant["files"])


def wave(units, count):
    """Resolve exactly one dependency step from the verified request history.

    The summary can be reviewed only after all original file signatures. The
    host cannot request the last recheck until it has applied that summary.
    No earlier signature can stand in for a current one.
    """
    expected = {"file-"+str(n+1) for n in range(count)}
    names = {u["unit"] for u in units}
    require(len(names)==len(units) and names in (expected, expected|{"index"}), "缺少执行回执")
    seen, outstanding, refreshed = set(), [], []
    indexed = "index" in names
    summary = None
    for unit in units:
        versions = unit["versions"]
        by_wave = {}
        for v in versions:
            require(v["signature"] in ("未签署","现有签名有效"), "需要独审员另行处理退回")
            require(HEX.fullmatch(v["request"]) and v["request"] not in seen and v["wave"] not in by_wave,
                    "独审请求重复")
            seen.add(v["request"])
            by_wave[v["wave"]] = v
        if unit["unit"] == "index":
            require(set(by_wave)=={"汇总"} and by_wave["汇总"]["current"] is True, "汇总请求不是当前版本")
            summary = by_wave["汇总"]
        else:
            require(set(by_wave) in ({"文件初审"}, {"文件初审","历史更新"}), "缺少文件初审")
            initial = by_wave["文件初审"]
            require(initial["current"] is (not indexed), "参与历史不符")
            if indexed:
                require(initial["signature"]=="现有签名有效", "汇总前必须完成全部初审")
                if "历史更新" in by_wave:
                    require(by_wave["历史更新"]["current"] is True, "历史更新不是当前版本")
                    refreshed.append(by_wave["历史更新"])
            else:
                require(len(by_wave)==1, "汇总前不能重核历史")
                outstanding.append(initial)
    if summary is not None:
        if summary["signature"]=="未签署":
            require(not refreshed, "汇总签署前出现历史重核")
            outstanding.append(summary)
        elif len(refreshed)!=count:
            return [], False
        else:
            outstanding = refreshed
    return sorted(v["request"] for v in outstanding if v["signature"]=="未签署"), bool(refreshed)


def payload(inbox, ref, mandate, binding):
    """Return exactly the request bytes independently recomputed by live_packet."""
    require(HEX.fullmatch(ref))
    raw = read(inbox/(ref+".json"), 256*1024)
    require(checksum(raw)==ref, "请求原件变化")
    request = parse(raw)
    trust = mandate["reviewer"]
    require(request["protocol"]=="zhan.inventory.approval.v1" and "supplement" not in request
            and request["plan_ref"]==binding["plan"] and request["scope"]==binding["scope"]
            and request["check"]["key"]["goal_id"]==binding["goal"]
            and request["public_key"]==trust["public_key"]
            and request["reviewer"]=={k:trust[k] for k in ("member","instance","family")},
            "请求超出独审范围")
    return raw
