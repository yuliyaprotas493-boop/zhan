"""Recalculate visible groups and discrepancy totals from a recorded public roster."""
from hashlib import sha256
import json
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent


def read(path):
    return json.loads(path.read_bytes())


def recompute(path):
    result = read(path)
    original = read(HERE / "baseline/result.json")
    assert result["criteria"] == sha256((HERE / "criteria.md").read_bytes()).hexdigest()
    assert result["wish"] == sha256((HERE / "wish.txt").read_bytes()).hexdigest()
    assert [(s["width"], s["height"]) for s in result["sessions"]] == [(1280, 844), (320, 568)]
    for session in result["sessions"]:
        assert not session["errors"] and session["writes"] == ["/api/stage-e/launch"]
        assert session["exit"] == session["operatorReceipts"] == 0
        assert session["before"] == session["after"] == dict(personalSpace="discussion-only", goals=[], limit=0)
        assert session["frozenNameCheck"]["thirdIdentity"]
        book = session["source"]
        assert book == original["sessions"][0]["source"]
        hidden = []
        for group, contents in book.items():
            stored = session["roster"][group]
            assert len(stored) == len(contents)
            for member, row in zip(contents, stored):
                assert member["name"] == row["name"] and not row["overflow"]
                if member["purpose"] not in row["text"]:
                    hidden.append(member["name"])
        assert hidden == session.get("missingPurpose", [])
        missing = set()
        examples = []
        for q in session["queries"]:
            field, text = q["kind"], q["text"]
            assert not q["duringFilter"], q
            expected = {g: [x["name"] for x in rows if text in x[field]] for g, rows in book.items()}
            if q["actual"] != expected:
                assert field == "purpose"
                missing.add(text)
            if field == "purpose" and text:
                examples.append((text, sum(map(len, expected.values())), sum(map(len, q["actual"].values()))))
        assert [x[0] for x in examples] == ["预算", "统一架构", "履历", "验收", "复核", "授权项目", "椰林降雪"]
        assert missing == {d.get("query") for d in session["defects"] if d["reason"] == "result mismatch"}
        assert all(p["profileMatched"] and p["focusAndRowsRestored"] for p in session["profiles"])
        print(session["width"], "missing descriptions", len(hidden), "query, expected, observed", examples)
        if result["revision"] == original["revision"]:
            assert len(hidden) == 26 and len(missing) == 6
        else:
            assert not missing and not hidden and not session["defects"]
            assert len([x for x in session["profiles"] if x["kind"] == "purpose"]) == 9


if __name__ == "__main__":
    assert not sys.flags.optimize
    recompute(Path(sys.argv[1]))
