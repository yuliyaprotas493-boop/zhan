# 预算代理关闭接线与回退

本次只增加隔离模块和测试工具。应用仍走原代理。总集成者可以分别选择共享代理、席位代理和全量遍历。所有开关应由受信宿主控制，缺省关。基线为 `7f7d09b013ee5ddc25a57d8e2137379a33bb65b9`，原始研发基线和构建说明见 [REPRODUCE.md](REPRODUCE.md)。实测见 [CLOSE.md](CLOSE.md)。

## 首选接线顺序

1. 先在 `backend/stage_g/budget.py` 的 `UnifiedBudget.__init__` 选择 `performance.wakeup_proxy.WakeBudgetProxy` 或原来的 `BudgetProxy` 工厂。保留全部参数、密钥回调、上游地址、费用限制、步数限制和原有准入逻辑。每本账只允许一个活跃所有者。原构造函数会执行崩溃恢复，不能并行构造两个实例对照同一本账。初始化启动成功之后任何失败都须关闭已创建实例。
2. 再在 `backend/miniswe_adapter/runner.py` 的 `build` 同样选择席位工厂。席位仍经共享代理转发，不能直接绕过组织预算。现有 `main` 正常路径调用 stop，接线时从启动后立即登记清理，覆盖模型构造、执行、续跑和异常。新代理不更换 HTTP 处理逻辑，无新外部服务。真实多进程执行还需验证适配器依赖、沙箱、进程退出和账本导入。
3. 先停生产者，等待调用方完成响应处理与日志写入。各席位停止并排空本地代理，按原顺序归入共享调用日志，核对去重，再关闭共享代理。不能在处理线程、代理锁或账本事务内调用 stop。只使用代理的 start 和 stop，直接调底层 server.shutdown 依赖未使用的 serve_forever 信号，可能挂住。
4. **关闭成功只证明排空完成。** 当前 `OrgRun._finish` 在 `finally: budget.close()` 前计算并保存预算摘要和状态，`wallSec` 也早于关闭。集成时要在最终签收或对外可见之前完成排空，重新取得摘要并核对持久账本。可将幂等 close 提前到最后一次消费记录之后、计算最终摘要之前，保留 finally 兜底。不得只改工厂就把原文件中的 accepted 视作结算凭证。
5. `close_check.check_close` 是同进程双层拓扑的附加核对。它逐笔检查调用、租约、回执、金额字段与用量、未决、步数和资源状态。若存在未关联旧账、未知用量、重复回执、冲突、额度超限、缺失的本地记录或摘要漂移，阻止放行。只有原规则要求已知价格时才因价格缺失拒绝，未知费用仍是空值。这个函数不签收、不改账，也不替代功能验收、权限与独立审查。
6. 真正跨进程时，不能传递代理对象。席位在退出前由受信宿主完成本地排空，父进程等退出后以只读方式重新查本地账本和共享账本。按 invocation 关联共享和本地回执并对照用量，两层账本的 leaseId 可以不同，最终只累计共享账。缺失退出证据或席位含其他执行器时，交原有恢复流程和独立核对，禁止直接套用此同进程检查。

同进程接线片段假定所有任务已经结束，本地日志已完成导入。任何异常都应保留错误与原始账本、阻止对外签收。不要把基准中的临时 patch 带到在线进程。

```python
from performance.close_check import check_close
from performance.wakeup_proxy import WakeBudgetProxy

# At construction, keep all original arguments and register stop immediately.
factory = WakeBudgetProxy if host_opt_in else BudgetProxy

# At the final host boundary, after all local proxy stops and event imports.
budget.close()
summary = budget.summary()
check_close(budget.proxy, summary, local_proxies)
# Continue the original integrity, review and acceptance gates.
```

## 资源、未决和异常语义

- `WakeBudgetProxy` 继承原实现，保持绑定于回环地址的套接字、原请求处理、SQLite WAL 和同步级别 FULL。额外持有一对本地套接字及一个 selector，Linux 常态比原代理多 3 个描述符。用本地写端关闭产生的 EOF 唤醒监听线程，无虚构请求、心跳或周期轮询。没有新增常驻服务。每个活跃代理仍有一个监听线程，每个已接受请求仍有一个处理线程。
- stop 与准入共享互斥。排空开始后禁止新预留。中断尚未预留的空连接或未完成请求体，已预留的请求照常完成原转发、结算和事件保存。监听退出后关闭监听套接字，等待全部非守护处理线程，再读一次持久账本。重复 stop 幂等，处理或资源异常不会在下一次 stop 变成成功。实例一次性使用。
- 上游沿用原超时策略。已记账后的下游写入使用相同超时，断连不能撤销结算。套接字超时不保证整个请求有固定时限。慢上游、慢速连续响应、磁盘阻塞或持锁者可令关闭变慢。禁止把到时返回当作排空。若宿主被迫终止，先隔离旧进程并确认退出，下一次独占启动才沿用原 recover。未解决的调用禁止重发。
- 已知用量沿用原回执结算。缺用量、超时、503 或本实例手工 reserve 未配对 release，均保留全额未决，直到可信回执由原账本幂等对账。真实处理写入失败或其他未识别活动租约将阻止成功关闭。stop 不遍历回收其他所有者的租约。晚到回执会使旧快照过期，须重新核对全套证据。不得通过清空账本、放宽上限或重放调用消除差异。
- 已验证 Linux CPython 3.12 的 ThreadingHTTPServer、ThreadingMixIn 和处理器生命周期。新实现依赖原代理的内部 `_handler`、`_reply`、锁与账本字段。升级 Python、更换处理器、引入长连接或改变关闭协议时重跑专项及接线测试。不能假定不同平台自动兼容。

## 独立全量遍历与回退

`fresh_tree.py` 仅适用于本地、检查期间静止、无外部写者的独占 POSIX 副本。仅供集成者在 org_runner 的两个函数引用处选择 `fresh_hashes` 和 `fresh_revision`。两种排除规则各自保留，目录按组件排序。树清单把链接标记为 symlink，版本只计普通文件，二者每次重新读完整内容。保持 scan.verify、review_material、宿主验收前后两次版本计算及其安全检查独立。读取异常必须停下核对。不能在活动写入、远程目录或未经验证的平台上启用。

回退时先停止新任务。让存量代理按各自原生命周期排空，保留既有租约、未决、账本和事件，随后新任务切回原工厂。仍需确认原代理的调用方已结束，并人工或由宿主复核关闭后的账本。全量遍历可以独立关掉，遇到读错、树差异或候选身份变化则隔离本次结果，从干净副本重新核对，绝不重放外部动作。本次无需数据迁移，也不建议启用基准的 5 毫秒轮询对照。
