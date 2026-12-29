# ZM-10 普通工程筛选调整后的授权复验

**628a07ac 通过原定授权、并发和丢响应恢复判据。** [本轮安装包结果](authority-628a07ac.json)与 [a0a81abd](authority-a0a81abd-2.json)、[a93db02d](authority-a93db02d.json)逐字段核对通过。使用 cacc14ee 的原脚本，SHA-256 为 `38db7cc598498865ab0ce92677024784a43a06aa23023761277cef6d9ab22e2a`。保留[第一轮夹具错误](authority-a0a81abd.partial.json)及[校正说明](README.md)。本轮首次运行退出 0，两次桌面应用也均退出 0。

- 三份通过记录的 17 项拒绝结果一致。普通工程未列入可选目标，直接要求预览返回 409。确认前两个工程都没有工单，文字工程余 1 张。
- 同时确认得到 200 和 409。客户端未读取成功响应体，未兑换切换地址。重新启动后，只有选中的想法关联到 g-b2ce76090f，额度余 0，另一条同文想法没有关联。
- 原关联可以重开同一单。两工程合计 1 单、0 退回、0 复用、0 签收。公开材料、工程原件和独立对照保持一致。

原脚本从公开接口和台账检查权限，没有跟踪源文件读取系统调用。不能据此单独证明普通工程的源文件从未被读取。其他限制沿用原判据，包括任期和桌面同时更新、客户端丢弃响应体而非中断写入。

## 复跑和记录对照

在独验工作树根目录执行。第二条命令可单独核对现有记录，只略去每轮独有的应用版本、包摘要、临时工程与工单编号和启动耗时。

```sh
source /workspace/scratch/envz
export PYTHONPATH="$PWD/backend"
W=/opt/zhan-history/site-09/childwatch.py
D=docs/batch3/maintenance/ZM-10/process-review
APP=/opt/zhan-history/site-10/zhan-project-628a07ac/zhan-project/start.py
nice -n 10 python -B "$W" python -B scripts/test_zhan_commission_authority_qa.py "$APP" \
  628a07ac24ac2558d1f4a119271c91c53af350e4 \
  bfe76dc10b0a4296d933712ff88000e8e7618a3e6014214d5f073bddbb3060ce "$D/repeat-628a07ac.json"
nice -n 10 python -B "$W" python -B - <<'PY'
import json
from pathlib import Path
base = Path("docs/batch3/maintenance/ZM-10/process-review")
def normalized(tag):
    r = json.loads((base/f"authority-{tag}.json").read_bytes())
    assert r["eligibleBefore"]["id"] == r["eligibleAfter"]["id"]
    assert r["application"]["exit"] == r["restart"]["exit"] == 0
    assert len(r["refusals"]) == 17 and r["openStatuses"] == [200,409]
    assert r["recovered"] and not r["successfulBodyConsumed"] and not r["accepted"]
    print(tag, r["goal"], r["beforeOpen"], r["afterReopen"])
    for field in ("revision", "package", "goal"):
        r.pop(field)
    for field in ("application", "restart"):
        r[field].pop("readyMs")
    for field in ("eligibleBefore", "eligibleAfter"):
        r[field].pop("id")
    return r
assert normalized("a0a81abd-2") == normalized("a93db02d") == normalized("628a07ac")
print("PASS")
PY
```
