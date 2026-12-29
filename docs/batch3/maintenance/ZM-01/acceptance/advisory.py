"""One pinned CPU-only code review of ZM-01. Never execute or adopt the output."""
from pathlib import Path
import json
import subprocess
import sys
import time

base = Path(__file__).resolve().parent
root = base.parents[4]
sys.path.insert(0, str(root / "backend"))
from stage_e import offline_assets as assets, offline_inference as local
from batch2_protocol import digest

engine = Path("/opt/zhan-history/site-09/alternative")
revision = "f071252ce24d13dbf1a81683ed34e041c99f2ce3"
prior = "ac31bf4d9c38f37b1b25c25167989ae9ff93ceb6"
output = base / "candidate-f071252" / "advisory"
files = ["src/stage-e-genui/v9/" + f for f in ("MemberDirectory.tsx", "membersClient.ts", "styles/members.css")]


def write(name, data):
    with (output / name).open("x") as handle:
        handle.write(json.dumps(data, ensure_ascii=False, indent=2) + "\n")


def git(*args):
    return subprocess.check_output(["git", *args], cwd=root).decode()


if __name__ == "__main__":
    # Refuse changed inputs, wrong model and repeat calls to this review.
    assert git("diff", "--name-only", prior, revision, "--", "src", "backend").splitlines() == files
    fingerprint = assets.verify(engine)["fingerprint"]
    assert fingerprint == assets.CODER_FINGERPRINT
    assert local.CONTEXT == 4096 and local.MAX_OUTPUT >= 550
    output.mkdir(exist_ok=False)
    schema = dict(type="object", properties={k: dict(type="string")
                  for k in ("implementation", "concern", "test")},
                  required=["implementation", "concern", "test"], additionalProperties=False)
    system = ("你是独立的前端代码审查员。只根据原话、判据与源码差异，用中文写 JSON，各字段最多 120 字。"
              "implementation 说明实现范围及证据，concern 给一条最值得查证的具体风险及依据，"
              "证据不足则明确说明。test 给出最小人工复核步骤和预期。不要假设运行过，不代签。")
    user = ("用户原话\n" + (base / "frozen/wish.txt").read_text() +
            "判据\n" + (base / "frozen/criteria.md").read_text() +
            "请核查目标、身份与权限边界、交互回归。以下是完整零上下文差异。\n" +
            git("diff", "--no-ext-diff", "-U0", prior, revision, "--", *files))
    req = local.request(system, user, schema, 550, engine=fingerprint)
    write("request.json", req)
    write("reservation.json", dict(engine=fingerprint, model=assets.MODEL_NAMES[fingerprint],
          base=prior, candidate=revision, localOnly=True, paidLimit=0, calls=1,
          maxTotal=req["context"], maxOutput=req["tokens"], request=digest(req)))
    start = time.monotonic()
    result = local.generate(engine, req, current=lambda: time.monotonic() - start < local.TIMEOUT)
    write("result.json", result)
    assert result["request"] == digest(req) and result["engine"] == fingerprint
    print(result["counts"], local.decode(result["raw"]))
