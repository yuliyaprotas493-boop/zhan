"""Compare the stopped-server packet with the pre-approval record. No product imports."""
from hashlib import sha256
import json
from pathlib import Path
import sys


def digest(raw):
    return sha256(raw).hexdigest()


def check(packet):
    raw = packet.read_bytes()
    data = json.loads(raw)
    assert data["recomputed"] is True and data["rehearsal"] is True
    goal, = data["goals"]
    assert goal["goal"] == "g-121a0e3192" and goal["report"] == "方案成本比较"
    source = Path(__file__).with_name("independent.log").read_text()
    rows = {}
    for line in source.splitlines():
        if line.startswith(("file-", "index ")):
            unit, request, invocation, receipt, output = line.split()
            rows[request] = (unit, receipt, output)
    assert len(rows) == 9
    seen = set()
    for row in goal["units"]:
        assert sum(v["current"] for v in row["versions"]) == 1
        for version in row["versions"]:
            request = version["request"]
            assert request not in seen
            seen.add(request)
            assert version["signature"] == "现有签名有效"
            assert rows[request] == (row["unit"], row["receipt"], row["sha256"])
    assert seen == set(rows) and len(goal["units"]) == 5
    print("Matched 9 request versions, 5 receipts and 5 outputs.", len(raw), digest(raw))


if __name__ == "__main__" and __debug__:
    check(Path(sys.argv[1]))
