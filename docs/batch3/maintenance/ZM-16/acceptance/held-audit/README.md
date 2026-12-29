# ZM-16 个人空间原委托进度独立复核

复核范围为 19a8a6ea07859cf8454976e295d7a1bb14889bf8 到 091478f5cea0417f85e23cc1cbd8c94aa8dfc18c 的 backend/stage_e。差异摘要见 endpoint.txt 第一行。检查只涉及读取进度。临时身份、签名和推理返回均来自隔离测试夹具，推理用存根。未用浏览器、真实模型或真实项目数据。本文不签发独审决议，不验收筛选功能。

## 结论与依据

符合原目标。在独审结束且有合法存疑回件时，个人空间仍显示同一单和正确状态。未发现本次改动绕过验证、追加调用、记账或放行施工。

- review_context.pending_review 先核对中断通知、核账记录或存疑意见。review_addendum.status 验签并核对委托、原账和新增材料后返回 opinion。verify 限定其字段为 checks、report、logs、additional。旧方法索引不存在的 protocol。新方法只在签名中断通知匹配时返回 reviewUnresolved，其余经验证的存疑记录返回 reviewHeld。回件校验仍在分类之前。
- check.py 通过已有个人空间夹具启动 127.0.0.1 回环服务。每次两读 follow-ups?view=progress，去掉 progress 后要求完整响应等于初始普通列表，含唯一项目、话题、原链接和 recorded 阶段。轮次均为 1。快照逐个比较工程文件内容摘要与修改时间，禁止读取时签名，检查无决议、施工、签收或第二单，推理存根调用次数不变。
- 3 项接口测试通过。未领取为 review，已领取未交回为 reviewClaimed。有效存疑与超长存疑核账均为 reviewHeld，计 1 次。补审仍存疑保持 reviewHeld，累计 2 次、1000 个模拟令牌。超时后签名确认中断为 reviewUnresolved，用量未知。
- 缺少补审回件但领取记录有效时仍为 reviewClaimed。损坏存疑回件、中断通知或补审回件，缺少补审委托、原核账或原委托，以及撤销开发或治理权限时均返回空列表且 blocked=1。恢复后回到原单。
- 4 项仓库聚焦测试通过，覆盖重启、用量、不可重发及分段存疑。分段用例后半段另行授权夹具联合审阅产生模拟通过，和读取存疑进度分开。

- 1 项同单对照通过。baseline.py 仅在内存中临时换入基线的 Site._review_step，同一份已验证补审存疑回件在旧方法下 items 为空且 blocked=1，在候选方法下切换前后均显示原单 reviewHeld。对照范围为该方法，未另行启动整套旧版本。

## 复算

在具备仓库测试依赖的 Linux 环境，从候选仓库根执行。将 D 指向本证据目录的父目录，预先创建私有临时目录。若使用原机 Python 环境，先执行 source /workspace/scratch/envz。

```bash
umask 077
D=/workspace/scratch/zm16-held-audit
mkdir -p "$D/private"
(cd "$D/public" && sha256sum -c SHA256SUMS)
bash "$D/public/run.sh"
bash "$D/public/fixture.sh"
bash "$D/public/baseline.sh"
```

实测另用原机 childwatch.py 包裹脚本以回收子进程。各脚本使用单独的 TMPDIR。运行时长会变化。首次搭建补审夹具时引用了补丁内的标题行，协议正确拒绝，后续增加独立样式文件作新依据，未放宽校验。
