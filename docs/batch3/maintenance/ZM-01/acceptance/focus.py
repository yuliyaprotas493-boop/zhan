"""Read-only narrow review. No model call without an explicit execution argument."""
import json
import os
import sys
import time

import advisory
from advisory import assets, local, base, engine, revision, git, files, digest

previous = advisory.output


def prepare():
    raw = git("show", revision + ":" + files[1])
    match = raw[raw.index("export function filterDirectory"):raw.index("export type Activity")]
    view = git("show", revision + ":" + files[0])
    dispatch = view[view.index("  const showProfile"):view.index("  const section")]
    prompt = (base / "frozen/wish.txt").read_text() + "\n" + match + dispatch
    return local.request("只审这段代码。用中文给出一条验证同名不同编号档案是否正确的具体反例测试及预期，限60字。",
                         prompt, {"type": "object", "properties": {"test": {"type": "string"}},
                                  "required": ["test"], "additionalProperties": False},
                         155, engine=assets.CODER_FINGERPRINT)


def run(req):
    if len(os.sched_getaffinity(0)) > 2 or os.getpriority(os.PRIO_PROCESS, 0) < 10:
        raise RuntimeError("require at most two logical CPUs, nice >= 10")
    assert (previous / "timeout.txt").exists()
    assert json.loads((previous / "focus-preview.json").read_text()) == req
    fingerprint = assets.verify(engine)["fingerprint"]
    assert fingerprint == assets.CODER_FINGERPRINT and req["context"] == 4096
    advisory.output = previous / "focus"
    advisory.output.mkdir(exist_ok=False)
    advisory.write("request.json", req)
    advisory.write("reservation.json", dict(engine=fingerprint, model=assets.MODEL_NAMES[fingerprint],
                   candidate=revision, localOnly=True, paidLimit=0, calls=1, maxTotal=req["context"],
                   maxOutput=req["tokens"], request=digest(req), cpus=sorted(os.sched_getaffinity(0)),
                   nice=os.getpriority(os.PRIO_PROCESS, 0)))
    start = time.monotonic()
    result = local.generate(engine, req, current=lambda: time.monotonic() - start < local.TIMEOUT)
    advisory.write("result.json", result)
    assert result["request"] == digest(req) and result["engine"] == fingerprint
    print(result["counts"], local.decode(result["raw"]))


if __name__ == "__main__":
    if sys.argv[1:] == ["--run-once"]:
        run(prepare())
    else:
        print(json.dumps(prepare(), ensure_ascii=False, indent=2))
