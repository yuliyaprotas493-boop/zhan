"""Check recorded UI facts against frozen bytes. Use aliases when publishing the held-out run."""
from argparse import ArgumentParser
import json
from pathlib import Path
import re

from cases import digest, guide, reserved


def inspect(data, case):
    assert data["verdict"] == "PASS" and data["sourceIntact"] and not data["ownerAccepted"]
    assert data["issued"] == 1 and data["closedPage"]
    assert data["report"] == case.report()
    assert data["revision"] == "f43a604e3300f5685e9badfa049ad6195ccf3464"
    assert data["package"] == "17d131b5b4af0b9c49636907f9abd1391873a8087ab6b71ae337688ee67ea401"
    screen = "".join(data["delivery"])
    assert "没有模型调用或外部费用" in screen and "等待你本人签收" in screen
    assert "未判断语义、版式或程序行为" in screen
    assert f"逐字修订 {sum(case.matches.values())} 处" in screen
    assert data["offline"]["trialArchiveSha256"] == data["downloads"]["trial.zip"]
    assert data["refusedUnrelatedSourceExit"] == data["refusedDamagedProofExit"] == 1
    assert data["offline"]["changedCount"] == len(case.matches)
    assert data["offline"]["sourceCount"] == len(case.originals)
    rows = [data] if "confirmation" in data else [data["first"], data["restart"]]
    if len(rows) > 1:
        assert data["separateOrigins"] and data["previewChanged"]
        assert not data["staleButtonActive"] and data["staleAttempts"] == 0
        assert data["expiredBefore"] == data["expiredAfter"]
        assert "此工作区已关闭" in "".join(data["expiredAfter"])
        assert case.wish not in "".join(data["expiredAfter"])
        assert data["beforeNewConfirmation"] == {"limit": 1, "goals": []}
        assert len(data["completed"]["goals"]) == 1
    for row in rows:
        visible = row["confirmation"]
        assert case.wish in visible
        assert "没有模型调用或外部费用" in "".join(visible)
        assert "外部费用未知" not in "".join(visible)
        hits = [(m.group(1), int(m.group(2))) for line in visible
                if (m := re.fullmatch(r"(.+?)\s+(\d+) 处", line))]
        assert sorted(hits) == sorted(case.matches.items())
        print("Preview matched", len(hits), "files,", sum(case.matches.values()), "occurrences")
    for row in [data, *rows]:
        for dims in row.get("viewport", {}).values():
            assert dims["width"] == dims["contentWidth"]


def publish(raw, case, dest):
    obj = json.loads(raw)
    assert obj["case"] != "guide.json"
    obj["rawSha256"] = digest(raw)
    aliases = {name: "文件" + str(n) for n, name in enumerate(sorted(case.originals), 1)}
    # Raw title, old and new terms and paths stay in the acceptance worktree.
    private = [case.title, case.wish, *re.findall(r'[「“"]([^」”"]+)[」”"]', case.wish)]
    serialized = json.dumps(obj, ensure_ascii=False, indent=2)
    for name, alias in aliases.items():
        serialized = serialized.replace(name, alias)
    for item in sorted(private, key=len, reverse=True):
        serialized = serialized.replace(item, "[留出材料]")
    assert all(value not in serialized for value in [*aliases, *private])
    json.loads(serialized)
    with dest.open("x", encoding="utf-8") as f:
        f.write(serialized + "\n")


if __name__ == "__main__":
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("input", type=Path)
    parser.add_argument("--reserved", type=Path)
    parser.add_argument("--publish", type=Path)
    args = parser.parse_args()
    assert __debug__
    raw = args.input.read_bytes()
    case = reserved(args.reserved) if args.reserved else guide()
    expected = digest(args.reserved.read_bytes()) if args.reserved else "guide.json"
    assert json.loads(raw)["case"] == expected
    inspect(json.loads(raw), case)
    if args.publish:
        publish(raw, case, args.publish)
