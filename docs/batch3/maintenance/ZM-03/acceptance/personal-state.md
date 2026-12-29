# ZM-03 个人空间保存与重开复测

在 `5c5d2b34`，写入第二条想法时中断，可能让个人空间在下次启动时打不开。SQLite 需要先回滚未完成事务，启动却只允许读。在 `50131608`，启动核对已有讨论分区时允许回滚，仍禁止新建缺失分区。用修复版原地重开修前报错的临时目录，列表与详情均返回 200，仅有已提交的第一条，原文一致、版本为 1、无执行权限。

## 复现与证据

在独立临时目录用真实 `open_space` 和 `dispatch` 创建个人空间，首条保存返回 200。用新的 Python 进程重开后写第二条。仅对子进程本次保存设置 SQLite 的 `cache_size=1` 与 `cache_spill=1`，让很小的测试库也能在提交前写出脏页。在 SQLite 将执行 `COMMIT` 时用 `os._exit(71)` 中断，无手工修改账本。基线再次打开在 `personal_space.py:63` 报 `sqlite3.OperationalError: attempt to write a readonly database`。修后能读回第一条，第二条未出现，重新保存并重开后两条均在。

另两项在两版均通过。

- 保存已返回 200，子进程在交回结果前退出。重开后隐藏预览仍有效，详情保留原文。用同一请求重试不会新增记录，用同一请求改写内容返回 409。
- 修改想法后暂移临时成员库，启动拒绝且没有另建成员库。放回原库，章程、目录、修订详情、首版原文和历史一致。执行式措辞未授权派工，转工单返回 403，工单列表与目标目录为空。

## 运行记录

Linux，Python 3.12.14，SQLite 3.53.1。新增测试提交 `e6556b54`，修复前后测试文件 Git 对象均为 `574bea94c0c0c47d525bc11bba474c078646fb05`。在已安装仓库依赖的工作树根目录运行，临时根目录仅当前用户可访问。

```bash
export PYTHONPATH="$PWD/backend" PYTHONDONTWRITEBYTECODE=1
export TMPDIR="$(mktemp -d)"
nice -n 12 python3 -m unittest -v stage_e.test_personal_state_qa
nice -n 12 python3 -m unittest -v stage_e.test_personal_space
rmdir "$TMPDIR"
```

| 应用版本 | 新增恢复断言 | 既有个人空间测试 |
| --- | --- | --- |
| `5c5d2b34` | 2 通过、1 错误，61.496 秒 | 4 通过，48.694 秒 |
| `50131608` | 3 通过，32.163 秒 | 4 通过，66.545 秒 |

仅验证本机服务层、进程中断及临时 SQLite 文件，耗时不作性能比较。未模拟整机断电或磁盘损坏，未验证浏览器、安装包、真实工单或外部模型。本记录不代表跨家族独审、用户签收或发布批准。
