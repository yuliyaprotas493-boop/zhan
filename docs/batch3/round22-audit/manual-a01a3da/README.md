# 人工集成版 a01a3da

这是人工集成版的独立功能复测，不能计为模型独立完成，未签署。检查对象为解压目录 zhan-v9-a01a3da/zhan-local。每次启动独立演练服务并用真实 Chromium 连接，无用户数据。冻结第五、六题脚本仍按原样执行。

在本目录的上一级执行以下命令，K 指向上述目录的绝对路径。

```bash
python3 -Bu blind5/check.py "$K"
python3 -Bu manual-02e8855/caret.py "$K"
python3 -Bu blind6/check.py "$K"
for width in 320 390 1366; do python3 -Bu filter_focus.py "$K" "$width"; done
```

分别见 check5.log、caret.log、check6.log 和 filter-宽度.log。手机宽度使用 Chromium 的触摸模拟，未使用真机输入法。已撤回讨论按原有的本人分组可见性核查。撤权测试在独立临时授权目录内实施，等待 6.5 秒后检查可见内容。
