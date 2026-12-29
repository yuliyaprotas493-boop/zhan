"""Package only the published, pinned rehearsal. Never open the user's workspace."""
import argparse
from base64 import b64encode
from hashlib import sha256
import json
from pathlib import Path

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey


HERE = Path(__file__).resolve().parent
SOURCES = ("交接/方向-副本.md", "交接/访谈.csv", "研发/方向.md", "研发/访谈表.csv", "说明.txt")
PHOTOS = {12: ("home", "explore", "review", "delivery"),
          11: ("paused", "tenure", "directory", "work", "link")}
PACKET = "27f0f031da7161317b9945a86675f6341267f5c4f4008d4eb32899a0e16e5a0c"
GOAL = "dc58960f2676c182452e4b77cafc8d395fe2ccf8e0946f846eeed02866720d7f"
# Covers every included byte and the evidence used only for checks, in read order.
CORPUS = "e17be7711ddd69b87465c66b8c5e2056a7fc01385dab72d8251dbc530be086b8"


def encode(raw):
    return b64encode(raw).decode("ascii")


def digest(raw):
    return sha256(raw).hexdigest()


def require(condition):
    if not condition:
        raise ValueError("样本与已核对的实测记录不符，停止生成")


def collect(repo):
    repo = Path(repo).resolve(strict=True)
    corpus = sha256()

    def read(name, chapter=12):
        path = f"docs/batch3/round{chapter}/evidence/{name}"
        file = repo / path
        require(file.resolve(strict=True) == file and file.is_file() and file.stat().st_size < 100000)
        raw = file.read_bytes()
        corpus.update(path.encode() + b"\0" + sha256(raw).digest())
        return raw

    # The two pinned catalogues are the only sources of variable filenames.
    packet, goal = read("packet.json"), read("goal.json")
    require(digest(packet) == PACKET and digest(goal) == GOAL)
    task = json.loads(goal)
    plan, = json.loads(packet)["goals"]
    reviewer = json.loads(read("review/reviewer.json"))
    public = Ed25519PublicKey.from_public_bytes(bytes.fromhex(reviewer["public_key"]))
    history = {item["unit_id"]: item for item in task["history"]}
    records = []
    for unit in plan["units"]:
        entry = history[unit["unit"]]
        iid = entry["invocation_id"]
        raw = read("receipts/" + iid + ".json")
        receipt = json.loads(raw)
        require(receipt["status"] == "succeeded" and receipt["invocationId"] == iid and entry["settled"])
        for version in unit["versions"]:
            ref = version["request"]
            body = read("review/" + ref + ".json")
            check = json.loads(body)["check"]
            require(digest(body) == ref and check["receipt_sha256"] == digest(raw) == unit["receipt"])
            returned = version["signature"] == "已退回"
            sig = read("review/" + ref + (".return.sig" if returned else ".sig"))
            public.verify(sig, (b"zhan.return.byte-proof.v1\n" if returned else b"") + body)
            records.append(dict(ref=ref, body=encode(body), sig=encode(sig), returned=returned))

    sources = {name: encode(read("input/" + name)) for name in SOURCES}
    output = encode(read("browser/DUPLICATES.json"))
    photos = {}
    for chapter, names in PHOTOS.items():
        for name in names:
            png = read(("browser/" if chapter == 12 else "") + name + ".png", chapter)
            photos[name] = dict(bytes=encode(png), sha=digest(png))
    require(corpus.hexdigest() == CORPUS)
    return dict(quote=task["text"], sources=sources, output=output, photos=photos, records=records)


def render(repo):
    data = json.dumps(collect(repo), ensure_ascii=False, separators=(",", ":")).replace("<", "\\u003c")
    template = (HERE / "replay.html.in").read_text(encoding="utf-8")
    return template.replace("/*APP*/", (HERE / "replay.js").read_text(encoding="utf-8")).replace(
        "/*EVIDENCE*/", data)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="生成《绽》本机实测验收簿")
    parser.add_argument("--repo", type=Path, required=True, help="包含两轮实测样本的 Git 仓库")
    parser.add_argument("--output", type=Path, required=True, help="离线 HTML 输出位置")
    args = parser.parse_args()
    document = render(args.repo)
    args.output.write_text(document, encoding="utf-8")
    print(f"已生成离线验收簿 · SHA-256 {digest(document.encode())}")
