"""Join the independent audit, download bytes and real-browser records offline."""
from hashlib import sha256
import json
from pathlib import Path
import runpy

BASE = Path(__file__).resolve().parent
ARCHIVE = "eb065d4cb2eafcd45f0099b4e393ad40f411cbf4ce202695d7acc95bf2aafe9e"
CASES = ("explore", "unsure", "order", "private", "count", "extra")


def read(path):
    return json.loads(path.read_bytes())


def check():
    if not __debug__:
        raise SystemExit("Enable assertions")
    audit = BASE.parent / "round26-audit"
    runpy.run_path(str(audit/"verify.py"))["verify"](audit/"evidence.json")
    signed = read(audit/"evidence.json")
    gid, = {r["goal"] for r in signed["settlement"]["entries"]}
    batch = BASE/"ask26"
    view = read(batch/"submit390/browser.json")
    event = read(batch/"event.json")
    assert gid == view["goal"] == event["goal"] and event["verdict"]=="PASS"
    assert event["automatic"] is True and event["accepted"] is False
    assert view["title"] == signed["text"] and view["external"]==0 and not view["dialogs"]
    assert view["posts"] == ["/api/stage-e/intent-preview", "/api/stage-e/goals"]
    assert view["clickNs"] < view["closedNs"] < event["reportNs"]
    assert [r["checked"] for r in view["responsibility"]["checkers"]] == [1,1,1]
    assert not view["responsibility"]["summary"]["done"]
    for w in (390,1366):
        out = batch/f"download{w}"
        row = read(out/"browser.json")
        raw = (out/"DUPLICATES.json").read_bytes()
        assert row["goal"]==gid and row["title"]==signed["text"] and row["width"]==w
        assert not row["dialogs"] and not row["external"] and not row["posts"]
        assert raw == signed["report"].encode() and row["artifacts"]=={"DUPLICATES.json":sha256(raw).hexdigest()}
        assert row["phase"].endswith("100%") and "原件 3/3" in row["roles"] and "由你查看" in row["roles"]
    images = read(BASE/"screens.json")
    assert set(images) == {str(p.relative_to(BASE)) for folder in (batch, BASE/"first") for p in folder.rglob("*.png")}
    for name, expected in images.items():
        assert sha256((BASE/name).read_bytes()).hexdigest() == expected
    for w in (320,390,1366):
        for case in CASES:
            row = read(BASE/f"first/{case}{w}/result.json")
            assert row["case"]==case and row["viewport"]==[w,844] and row["archiveSha256"]==ARCHIVE
            assert not row["pageErrors"] and not row["dialogs"] and not row["externalRequests"]
            assert row["ownerAcceptance"] is False
            assert (row["goals"], row["receipts"])==((1,3) if case=="order" else (0,0))
            if case == "order":
                assert row["posts"] == ["intent-preview", "goals"] and "停在待审" in row["status"]
            elif case == "private":
                assert row["posts"]==["deliberations"]
            else:
                assert row["posts"][:2]==["intent-preview", "deliberations"] and "goals" not in row["posts"]
            if case=="explore":
                assert row["sampleBrowsingPosts"]==0 and len(set(row["questions"]))==3 and row["kept"]
                assert len(row["constraints"])==2
    return dict(goal=gid, firstMs=view["firstMs"], elapsedMs=round((event["reportNs"]-view["clickNs"])/1e6,2),
                closedMs=round((event["reportNs"]-view["closedNs"])/1e6,2), checks=len(CASES)*3)


if __name__ == "__main__":
    print(check())
