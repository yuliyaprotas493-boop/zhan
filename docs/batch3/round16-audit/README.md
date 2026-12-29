# 第十六轮独立 HTTP 复核

判据冻结于 e80ba2c，测试首稿 43c4344。基线 0c0d1b6 尚无提醒字段，新事件返回冲突，九项均未通过，摘要见 baseline.log。42c8513 独立归档的九项通过，详见 42c8513.log。另重复五轮并发，详见 concurrent.log。仅使用临时项目和本机回环服务，未发起施工、模型请求或签署。

* 只有本人明确保存的反馈可匹配。来源和目标状态、改口、本人停用、分区隔离和授权撤回均按冻结判据生效。目标题只呈现指定的八个字段，反馈仍标记为未核实，原建议、选择、复议状态、历史及版本均不变。
* 同键并发重投仅增一版。两条同版的不同停用请求只有一条成功。停用后重放旧保存请求未恢复提醒。
* 另在旧版服务创建两个讨论、两条反馈和一个待选项，在同一私有目录重启新版。原数据未自动启用提醒。显式启用后在目标题选择，检查选择历史未写入来源反馈。暂停来源时停用提醒，恢复和重启后重放目标题选择，同一事件的响应中仍无已停用反馈。详见 upgrade.log。
* 每轮检查原件不变，未见工作目标、成员任命、租约、预算使用、运行回执、签名或模型调用记录。测试未覆盖前端展示、外部模型和多机竞争。

## 复跑

在含独立测试的仓库根目录运行。临时目录分别导出两个被测版本。静态入口指向归档中的 HTML，仅满足 API 服务启动条件。

```sh
set -e
tmp=$(mktemp -d)
for rev in 0c0d1b6 42c8513; do
  mkdir "$tmp/$rev"
  git archive "$rev" | tar -x -C "$tmp/$rev"
done
export TEST_STAGE_E_STATIC="$tmp/42c8513"
export PYTHONPATH="$PWD/backend/stage_e:$tmp/42c8513/backend"
python3 -B -m unittest -v test_reminder_blackbox
python3 -B docs/batch3/round16-audit/upgrade.py "$tmp/0c0d1b6" "$tmp/42c8513"
```
