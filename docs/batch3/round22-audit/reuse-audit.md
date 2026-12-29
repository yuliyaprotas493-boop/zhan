# 已授权入口比较的独审范围

独立复算限定于第 22 轮原项目的字数案例。检查单文件原件、提案调用与账目、两次不同性质的判断、原交付签名、演练接受记录、当前任命、经验候选和当前项目显式开关。重算入口编号 14 对应的真实文件、行段、控件与绑定。使用原版本的本机格式化与控件解析，无推理和外发。未经专门签授权限不得把脚本结果当作确认；真实提交须先再次复核现场，且任何新工作仍需单独授权。

在已安装 cryptography 的本机仓库执行。BACKEND 指向 8cbac55 的独立可信归档 backend，归档内使用 TypeScript 5.9.3 的固定预检文件。PUBLIC 为另行取得的受信审查员公钥身份，WORK 为该演练 work 目录。脚本只读原现场，SQLite 在隔离副本复核。

```sh
D=docs/batch3/round22-audit
RID=5c46fb1d9619284cd131e4e58483319354a603751e333cf36793b3dc6cfacd7c
PYTHONPATH="$BACKEND:$D" python3 -B "$D/reuse_audit.py" "$WORK/private/reuse-requests/$RID.json" "$PUBLIC"
```

旧 combined 演练的该次独审应以非零退出。首笔粗判断为「从选项中选择」，第二笔真实控件比较正确对应愿望输入框。当前开关已停用，不能允许后续复用。旧身份未取得此类专门签署能力，未签确认或拒绝。报告见 reuse-disabled.log。
