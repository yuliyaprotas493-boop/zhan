# 第八题独立盲测 g-e8db805a73

封存清单 SHA256 为 fcf68d55cedc98d39639ba76f346bbcd4f09008f46ba5d88f45379b4e7ddd6c1。投递清单为 e8aefd0f0c9e902fef12dc5945f578e857bf3e0b79dfe714984fe9be89122407。八件材料均核对，提交脚本仅存档，勿再次投递。原始题意和判据见 wish.txt、criteria.md。独立使用 check.py 在 87f4447 解压包中另建本地演练，复现输入后点击取消直接关闭，见 independent.log。

基线为 87f4447 的 V9 完整目录。以 cab18fd 的 backend 和上级审计目录为 PYTHONPATH，从本目录离线核对。

```bash
python3 -B ../v24_stopped.py "$WORK/goals/g-e8db805a73/mandate.json" ../reviewer-blind8.json wish.txt g-e8db805a73 36 87f4447
```

七席授权、原文与 36 份原件一致。决策理解了取消确认，却选择列表筛选，因无法确定对应列表停止。仅一笔 302 已结算，无挂账。没有进入架构、工程或生成候选。未签署，未签收。技术停止计未通过，终局核对完成后解封。
