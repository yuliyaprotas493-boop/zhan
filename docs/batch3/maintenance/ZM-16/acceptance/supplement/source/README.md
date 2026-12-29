# 核对入口

安装 ZIP 实测 SHA-256 40cff836f64dcd1c0bcae1e731d395bb2f968bce74db19d3235900a433efc2ca。启动器 check 给出的 revision 为 2abf4460caca1088297203e62bcee0c49f9887f8。实测安装包界面 assets/stage-e-genui-DRKsEeK2.js 摘要 6e68a0a2df2fe8c2a6a5cb28886b48cecd02a3a1ca01a864d58ef9946524161a。

同版本源码只读摘录，数字是原行号。前端由该提交中 src/stage-e-genui/v9 下两份源文件提取，后端由受测包 backend/stage_e 直接提取。以下 SHA-256 对应完整源文件。摘录文件本身的摘要列在上级的 SHA256SUMS。

- Wishes.tsx　9573d4f6ee451320c907c2977c556cb40fc2554bb82385dfe5d3ff0ea6e3c65c。第 229–241 行对应视图切换、关键词和可见性；第 249–266 行对应筛选生效条件、按想法标识映射和计数；第 282–283、306–308 行对应开关、读取提示和行分组。
- IdeaOrders.tsx　ea5c169c81e7f316fee9257b103cbb81f31f79fc99dd9f1f782dce27e315e34f。第 78–109 行对应读请求生命周期、当前想法及版本比对、回件分组；第 124–152 行对应不完整读取、重试、过期读响应处理和快照选择。
- personal_intake.py　2f6d91153f5495a4ac52745d45bebf29fd1115565012c2bf02b264e6b9527cc3。第 57–60 行对应开放和隐藏预览要求。
- project_follow_up.py　457fe53ea7f41fd6efd1d1afef1eca60eab1d7e7c7444a39163399f7d5543833。第 22–56 行对应可见想法版本及工单结论；第 153–159 行是逐工程交办记录；第 173–183 行是未能查全的记录处理。

这些行号供定位现场相关逻辑，未由此推断其他状态的实测结论。
