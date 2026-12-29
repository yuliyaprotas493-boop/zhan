# 第十七轮 · 本机方案成本独立复算

在 `ea17302` 及本分支的隔离副本，使用 Python 3.12、试用包 `3856157` 中的三件 Rust release 和本机自造数据。12 项新测试、15 项原有独审包测试通过。复核者与施工方属同家族，本次没有签署、签收或对外发起请求。

## 能证明什么

- `verification.review_costs.rebuild` 只依赖标准库，从原件独立解析预算和报价。用 Decimal 的精确整数比换算为分，每个月都重新比较所有方案。逐项核对授权口径，重建 `COSTS.json` 的字节。只比较报价中的三项金额，来源陈述仍需人工核对。
- 手算样本为 2 至 8 月，总预算 53.50 元。A 每月 10.50 元，B 一次性 20 元、每月 5.50 元，退出各 0.50 元。第 2、3 月选 A，第 4 月均为 42.50 元，第 5、6 月选 B，后两个月均超支。A 到第 5 月仍合预算，B 第 6 月恰好用完预算。
- 本机真实建单使用上述三份文件、演练标记及第六轮公开审查信息，未持有私钥。三项 Rust 文件核验后停在未签署，CLI 显示「方案成本比较 · 汇总尚未生成」。更改预算原件后 CLI 拒绝。汇总条款、输入顺序和报告字节另用临时记录验证，未执行真实汇总或交付。
- 只核对唯一计划认领、唯一原始请求及其目标。其他订单、登记冲突、错误口径、补证、退回、附加证明字段和旧汇总条款均拒绝。原有查重和交接规则保留。

## 重跑

已有三件 release、Python 环境和仓库测试资料时，在仓库根运行。独审 CLI 要先停写工作区。输出只显示核对状态和摘要。

```sh
PYTHONPATH=backend python3 -B -m unittest verification.test_review_costs verification.test_review_packet
PYTHONPATH=backend python3 -B -m verification.review_packet --workspace "$WORK" --project "$PROJECT"
```

以下交叉实验只在测试时同时调用两套实现。种子 1701 的 1,000 组模拟输入，授权口径与报告字节全部相同。结果限于这些样本。

```sh
PYTHONPATH=backend python3 -B - <<'PY'
import json, random
from stage_e.costs import parse, render
from verification.review_costs import rebuild
rng = random.Random(1701)

def encode(**fields):
    return (b"\xef\xbb\xbf" if rng.randrange(3)==1 else b"") + json.dumps(fields, ensure_ascii=False).encode()

def money(upper):
    cents = rng.randrange(upper)
    return f"{cents//100}.{cents%100:02d}"

for trial in range(1000):
    m = rng.randint(1,120)
    files={"预算.json":encode(最短月数=m, 最长月数=rng.randint(m,120), 总预算元=money(99999))}
    for i in range(rng.randint(2,32)):
        name=f"合成报价 {i}"
        files[f"{i}.json"]=encode(方案=name, 依据="演练输入", 一次性元=money(50000), 每月元=money(2000), 退出元=money(1000))
    a,b=rebuild(files)
    c=parse(files)
    assert c==a and render(c).encode()==b, trial
print("seed 1701: 1000/1000 equal basis and bytes")
PY
```
