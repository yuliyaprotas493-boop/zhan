# 第十九轮 · 自己改一份报价，看看何时值得换方案

下载单文件 zhan-costs.html，用近期版本的 Chrome 或 Edge 打开。拖动月份、点报价查看费用构成和依据。切换“用自己的报价”可在本机修改 2 至 32 个方案、1 至 120 个月的期限、预算及依据。刷新会清空草稿。选择“下载报价文件”保存，下一次可打开同一份 ZIP，或把其内容交给独立的本机演练。请自行保管文件，ZIP 没有加密。

**范围**　冻结演练取自[第十七轮](../round17/README.md)，场景价格虚构。原件由浏览器逐字节核对，重算费用，复核 9 份 Ed25519 签名及 5 条回执。未由所有者签收。独立审查由同模型家族的另一工位完成。公钥及证据摘要依赖经用户核对的 HTML 原件，修改整个应用后不能靠应用自证。个人草稿没有签署、核验、执行、购买或经验升格效力。

**实现**　77a666c 接入公开样例验签，a7c0f3b 复用 V9 成本面板与整数分计算。只恢复自身导出的标准 ZIP，按规范重建并校验全文件，既不解压外部文件也不解析路径。ecbed98 修复长数字被输入框截成有效值。5a1213f 修复载入失败和上次成功并列。df35858 保留重复打开同一文件之前的个人编辑。未修改 V9 主页。回退可取 integration/b3-r18，诊断资料保留在本分支。

**验收**　SHA-256 为 6eb269d4fe7b65af421e7f921d208e241dd90fbc43ca56540fec7a9bc40bf5de，两次构建的 333,593 字节一致。React 等第三方许可在文件底部。Chromium 156 的 320、390、768、1366 宽度覆盖月数、预算超限、下载、重开、撤销和损坏。分别改变报价、签名、数据格式，均只显示空白试算和错误。没有外部请求。托管环境禁止 file URL，使用浏览器内存拦截同一 HTML，未验证双击或其他浏览器。

- [桌面样例](evidence/1366-start.png)、[手机试算](evidence/390-draft.png)、[小屏样例](evidence/320-start.png)、[浏览器原始记录](evidence/browser.log)、[类型与文件核对](evidence/tests.log)、[独立复验](../round19-audit/README.md)。
- [本机包实测](evidence/trial.log) 用 ecbed98 包读取预算 1,000.05 元、4 份报价。关页时零回执，保持服务运行后 4 人提交 5 条真实回执，重启仍为一单、5 项待审、无汇总报告、零签收。只读比对首次使用独立请求上下文时未成功，改为页面自身的同源读取后验证。该草稿 ZIP 的字节与最终构建导出相同。延迟只是一轮本机观测。
- 试算的原始数据只在当前页面内存，用户下载的明文文件自己保留。金额不包含未录入的假设，如保修、折旧、税费或服务价值。浏览器与后端所用的 Unicode 版本可能不同，正式受理以本机服务的输入校验为准。

在仓库根目录使用 Node 24、锁定版本的依赖、PYTHONPATH=backend、Playwright 和 Chromium。KIT 为自己构建的受信任试用包，SHA 为其已核对摘要。输出为新目录，切勿传入实际业务材料。

```sh
node docs/batch3/round19/build.mjs "$OUT/costs.html"
node src/stage-e-genui/testQuoteProof.ts
node src/stage-e-genui/testMaterialArchive.ts
python -B docs/batch3/round19/browser.py "$OUT/costs.html" "$OUT/shots"
python -B docs/batch3/round19/bridge.py "$KIT" "$SHA" "$OUT/shots/draft.zip" "$OUT/trial"
```
