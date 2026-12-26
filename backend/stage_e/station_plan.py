"""Stage E · 工位派发：按 (participant, 角色/被复核作者) 拆分工位，修复多复核工位无法激活的边界缺陷。

Round 4 writing 任务失败根因：同一参与者既承担普通写作又承担跨作者复核（或多个 reviews 指向不同作者）时，
derive_stations 把该参与者整体派成 xing.1 复核工位；而当它复核的作者本身也是 xing.1 复核工位时，
正式席位规则不允许 xing.1 复核 xing.1（formal-seat-does-not-permit），整份工位提案被拒，之后该单元
找不到可激活工位（station not activatable）。

修复：
- 每个参与者的「普通工作」单独成工位（key = 参与者，gong.1 / build）；
- 复核单元按被复核单元的作者分组，每组一个独立复核工位（key = 参与者::review::作者，xing.1 / verify，reviewOf = 作者工位）；
- 只承担单一作者复核、且自身没有普通工作的参与者保持原 key（兼容既有行为）。
"""
from __future__ import annotations

SEP = "::review::"


def _units(proposal: dict) -> list[dict]:
    us = proposal.get("units") if isinstance(proposal.get("units"), list) else []
    return [u for u in us if isinstance(u, dict)]


def review_groups(proposal: dict) -> dict[str, dict[str, list[dict]]]:
    units = _units(proposal)
    by_id = {u.get("id"): u for u in units if u.get("id")}
    groups: dict[str, dict[str, list[dict]]] = {}
    for u in units:
        if u.get("reviews"):
            pid = str(u.get("participant"))
            author = str((by_id.get(u["reviews"]) or {}).get("participant"))
            groups.setdefault(pid, {}).setdefault(author, []).append(u)
    return groups


def station_key_for_unit(proposal: dict, unit: dict) -> str:
    pid = str(unit.get("participant"))
    if not unit.get("reviews"):
        return pid
    groups = review_groups(proposal).get(pid, {})
    by_id = {u.get("id"): u for u in _units(proposal)}
    author = str((by_id.get(unit["reviews"]) or {}).get("participant"))
    has_work = any(str(u.get("participant")) == pid and not u.get("reviews") for u in _units(proposal))
    if not has_work and len(groups) <= 1:
        return pid
    return pid + SEP + author


def derive_stations(proposal: dict, gid: str) -> list[dict]:
    units = _units(proposal)
    parts = proposal.get("participants", []) if isinstance(proposal.get("participants"), list) else []
    groups = review_groups(proposal)
    out = []
    for p in parts:
        pid = str(p.get("id") if isinstance(p, dict) else p)
        work = [u for u in units if str(u.get("participant")) == pid and not u.get("reviews")]
        revs = groups.get(pid, {})
        if work or not revs:
            owns = sorted({o for u in work for o in (u.get("run") or {}).get("outputs", []) if isinstance(o, str)})
            out.append({"key": pid, "seat": "gong.1", "actions": ["build"], "owns": owns})
        for author, rus in revs.items():
            owns = sorted({o for u in rus for o in (u.get("run") or {}).get("outputs", []) if isinstance(o, str)})
            key = pid if (not work and len(revs) <= 1) else pid + SEP + author
            st = {"key": key, "seat": "xing.1", "actions": ["verify"], "owns": owns}
            if author and author != pid and author != "None":
                st["reviewOf"] = author
            out.append(st)
    return out


def delegated_layout(planned: dict) -> dict:
    """Split independent experiments of one temporary role into exact file owners.

    Preserve formal permissions. Do not split review authors or widen ownership.
    Other plans retain their explicit roles. The consuming unit defines the
    subteam's shared result and lifetime, without creating another goal.
    """
    proposal = planned["proposal"]
    units = _units(proposal)
    groups = {}
    by_id = {u["id"]: u for u in units}
    for join in units:
        deps = join.get("dependsOn", [])
        if len(deps) < 2 or any(d not in by_id for d in deps):
            continue
        children = [by_id[d] for d in deps]
        if any(u.get("run", {}).get("kind") == "decision" for u in children):
            continue
        if any(set(u.get("dependsOn", [])) & set(deps) for u in children):
            continue
        for d in deps:
            groups.setdefault(d, join["id"])
    for spec in list(planned["stations"]):
        pid = spec["key"]
        children = [u for u in units if u.get("participant") == pid]
        if (len(children) < 2 or any(u["id"] not in groups or u.get("kind") != "experiment"
                                    or u.get("reviews") for u in children)
                or any(s.get("reviewOf") == pid for s in planned["stations"])):
            continue
        participant = next((p for p in proposal["participants"] if isinstance(p, dict)
                            and p.get("id") == pid and p.get("form") == "temporary_executor"), None)
        if not participant or any(pid in (r.get("from"), r.get("to")) for r in proposal.get("relations", [])):
            continue
        scopes = [u["run"]["outputs"] for u in children]
        if not all(any(o == p or o.startswith(p + "/") for p in spec["owns"]) for xs in scopes for o in xs):
            continue
        spec["owns"] = scopes[0]
        for i, u in enumerate(children[1:], 1):
            key = f"{pid}-{i}"
            proposal["participants"].append(dict(participant, id=key))
            planned["stations"].append(dict(spec, key=key, owns=scopes[i]))
            u["participant"] = key
    mode = "subswarm" if groups else ("team" if len(planned["stations"]) > 1 else "solo")
    return {"mode": mode, "groups": groups, "history": [], "pending": {}}
