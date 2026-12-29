# ZM-09 最终候选交付详情核验

**39d0c97c 实包通过两次完整交付、来源显示与冷启动复核。** [真实 Chromium 156.0.8078.79 的原始输出](candidate-39d0c97c.json)保留了两个交付对话框的可见文本。原脚本未改，SHA-256 为 `c56d99ddd1c6192078f2f3df1e746a63ba3b82beb1ff3ffe4f4174bc52ece850`。真实浏览器运行和下方详情核验均退出 0。

- 首单 g-accfca17f8 显示“本单第 1 版”，没有续修来源或原单提示。首版只改动第 5 行。
- 续修单 g-0931accdcd 明确显示“本单第 1 版”。第二份详情的来源行与首单号和来源工程逐字一致。

> 续修自「隔离测试账户 · 第一次打开时的常见疑问」的签收版。原单　g-accfca17f8

只交办第二句，交付同时保留第 5 行及第 11 行修改。两单的完整试用包、逐文件核验报告和续修正反补丁 SHA-256 与 [e3d4bec0](../acceptance/candidate-e3d4bec0.json) 对应结果相同。两次试用各有独立核验回件。修改前后包内的说明含每次试用标识，独审包也绑定本次真实工单和岗位。它们的包级摘要与前一轮不同，均以本轮公开身份核对通过。离线还原和回退后的字节分别匹配累计版和首版。

新工程创建时未下单。本人操作的模拟仅限本轮临时隔离账户首单核验后的一次样本签收。续修单保持未签收，双方均未授权复用，无真实用户工单。冷启动时原工程余 1 张，续修工程余 0 张。原件及首单的派工、试用、决定、核验与签收摘要均不变。本次未重做中断与并发故障测试，它们在 e3d4bec0 上另有记录。

## 复跑

在 39d0c97c 对应的仓库根目录执行。实包运行需全新输出名。下方第二条命令可独立核验已保存的原始输出，不会重启应用。

```sh
source /workspace/scratch/envz
export PYTHONPATH="$PWD/backend"
W=/opt/zhan-history/site-09/childwatch.py
APP=/opt/zhan-history/site-10/zhan-project-39d0c97c/zhan-project/start.py
D=docs/batch3/maintenance/ZM-09/process-review
nice -n 8 python -B "$W" python -B scripts/test_zhan_version_candidate_qa.py "$APP" \
  39d0c97c33a2d5033ca0545a297ff7af0f3c7ed4 \
  01b54762c989b5686dd950932459e89715ceea88486dbab1a76b4271c0b65f1d "$D/repeat-39d0c97c.json"
nice -n 8 python -B "$W" python -B - <<'PY'
import json
from pathlib import Path
base = Path("docs/batch3/maintenance/ZM-09")
old = json.loads((base/"acceptance/candidate-e3d4bec0.json").read_bytes())
new = json.loads((base/"process-review/candidate-39d0c97c.json").read_bytes())
a, b, source = new["first"], new["second"], new["basedOn"]
assert new["revision"] == "39d0c97c33a2d5033ca0545a297ff7af0f3c7ed4"
assert new["package"] == "01b54762c989b5686dd950932459e89715ceea88486dbab1a76b4271c0b65f1d"
assert source["goal"] == a["goal"] != b["goal"]
assert source["title"] == new["fixture"]
label = f'续修自「{source["title"]}」的签收版。原单　{source["goal"]}'
assert b["delivery"].count(label) == 1
assert not any("续修自" in s or "原单" in s for s in a["delivery"])
for k in ("first", "second"):
    now, was = new[k], old[k]
    assert any(s.startswith("本单第 1 版") for s in now["delivery"])
    assert now["report"] == was["report"] and now["receiptCount"] == was["receiptCount"] > 0
    assert now["downloads"]["trial.zip"] == was["downloads"]["trial.zip"]
    assert now["offline"]["trialArchiveSha256"] == now["downloads"]["trial.zip"]
    assert now["offline"]["trial"] != was["offline"]["trial"]
assert new["patches"] == old["patches"] and new["rollbackEqualFirst"]
assert new["remaining"] == old["remaining"] == {"parent":1, "child":0}
assert new["childOperations"] == old["childOperations"]
assert a["report"]["results"] == b["report"]["sources"]
assert new["originalsIntact"] and not new["realUserAccepted"] and not new["secondAccepted"]
assert new["fixtureReceipts"] == 1 and not new["liveDispatch"]
print("PASS", label, new["remaining"])
PY
```
