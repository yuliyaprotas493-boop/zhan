# 第十八轮 · 离线报价试算

基于 `ae1f718` 的纯 TypeScript 函数。仅处理传入的数据，不读写工作区、不联网、不下单、不签署。试算沿用报告的计算字段，方便同一视图展示，不能据此认定报价或结果已通过独审。页面应明确标明“本地试算，未经独审”。

- `fromReport` 只取预算、期限、方案名、依据和三种费用，形成独立副本。金额显示两位小数，不继承原结果与审核状态。
- `evaluate` 逐月比较所有方案。总成本含一次性费用、月费和退出费，全部使用整数分。最多 32 个方案、120 个月，单项最高 999999999.99 元。连同两笔固定费用，最高总额仍在 JavaScript 安全整数范围内。保留同价并列月份和全部超预算的空名单。
- `materials` 按编辑行顺序生成 `预算.json` 和 `方案01.json` 至 `方案32.json` 中实际用到的文件名，名称不会直接成为路径。返回的中文 JSON 文本采用两空格缩进和末尾换行，保存时请用 UTF-8。只导出输入，不附带结果、审批、授权或用户签收。

输入格式遵守[试用包所列约束](../round12-kit/README.md)。月份输入为无前导零的十进制整数字符串。方案名按 Unicode 码位排序，重名检查先做 NFKC，再按字符折叠大小写并合并空白。浏览器和 Python 的 Unicode 数据版本可能不同，极少数新收录的字符可能出现不同的重名判断。导入时仍以服务端检查为准。

## 本机复验

在仓库根使用已有的 Node 24、TypeScript 和 Python 3.11 以上执行

```sh
./node_modules/.bin/tsc -p tsconfig.json --noEmit --incremental false
./node_modules/.bin/tsc --noEmit --strict --skipLibCheck --allowImportingTsExtensions --moduleResolution bundler --module esnext --target es2022 src/stage-e-genui/whatIf.ts src/stage-e-genui/testWhatIf.ts
node src/stage-e-genui/testWhatIf.ts
python3 -B docs/batch3/round18-editor/check.py
```

全项目类型检查、两文件严格类型检查及本地用例通过。含第 6 个月打平、超预算、零元、0.29 元分界、最大整数分、超长与重名、非法金额、控制字符和报告副本隔离。最后一条命令固定种子生成 512 组输入，逐项比对材料字段，交由已有 `stage_e.costs.parse` 与 `evaluate` 复算。逐月计算与后端按交点分段的全部字段一致，重新编辑再试算结果一致。这些检查未覆盖浏览器界面或真实独审。

## 把试算材料带到本机试用

`archive(input)` 返回 `application/zip` 的 Blob。解压到一个新的、独立的本机练习目录，确认顶层是 `预算.json` 和 `方案01.json` 等方案。请只用非敏感练习材料。按[本机试用说明](../round12-kit/README.md)新建演练，传入 `--compare-costs`、新的 `--data` 和指向解压目录的 `--sample-dir`。文件里只有预算与报价，导入后仍需独立办理和审核。

使用标准 ZIP32 单卷存储，中文文件名标记 UTF-8。所有成员都是普通文件，文件名固定且不含路径。正文直接取自 `materials`。固定日期和文件顺序使同一输入生成相同字节。ZIP 未加密，CRC 用于检测损坏，不能证明来源或签署。

```sh
node src/stage-e-genui/testMaterialArchive.ts
python3 -B docs/batch3/round18-editor/check_archive.py
```

本地测试覆盖文件名隔离、无效材料、字节一致性和可重复生成。另用 Python `zipfile` 在内存中读取 512 个实际生成的 ZIP，独立复核成员顺序、文件名、存储方法、属性、CRC 和原始字节。全部成员直接交给 `stage_e.costs.parse`，计算结果与编辑器一致。单字节破损触发 CRC 错误。未测试各操作系统的图形解压工具。
