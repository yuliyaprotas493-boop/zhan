"""Offline comparison to each R20 pre-approval record. Reads review_packet JSON from a file."""
from hashlib import sha256
from pathlib import Path
import json
import sys


def compare(packet):
    records = {}
    for label in ("first", "index", "history"):
        lines = Path(__file__).with_name(label + ".log").read_text().splitlines()
        for line in lines:
            if not line.endswith(" unsigned"):
                continue
            unit, request, receipt, output, count, _ = line.split()
            assert request not in records and int(count) == (5 if label == "first" else 6)
            records[request] = (unit, receipt, output, label != "first")
    assert len(records) == 11
    raw = packet.read_bytes()
    data = json.loads(raw)
    assert data["recomputed"] is True and data["rehearsal"] is True
    goal, = data["goals"]
    assert goal["goal"] == "g-7bc245b101" and goal["report"] == "方案成本比较"
    assert len(goal["units"]) == 6
    for row in goal["units"]:
        assert sum(v["current"] for v in row["versions"]) == 1
        for version in row["versions"]:
            assert version["signature"] == "现有签名有效"
            assert records.pop(version["request"]) == (
                row["unit"], row["receipt"], row["sha256"], version["current"])
    assert records == {}
    print("Matched 11 versions, 6 current signatures, 6 receipts and 6 outputs.")
    print("Packet bytes and SHA-256", len(raw), sha256(raw).hexdigest())


if __name__ == "__main__" and __debug__:
    compare(Path(sys.argv[1]))
