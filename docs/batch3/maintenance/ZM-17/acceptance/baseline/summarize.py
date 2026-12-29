"""Regenerate public-facing totals solely from the four measured browser runs."""
from pathlib import Path
import json
from hashlib import sha256
from audit import BASE,main,digest
def write():
    main()
    data=json.loads((BASE/'baseline.json').read_text())
    cases=data['cases']
    def stats(c):
        name='新建' if c['case']=='new' else '已有'
        path=c['dir']
        return (f"| [{name} {c['width']} × {c['height']}]({path}/result.json) | {c['navigation']} | "
                f"{c['confirmations']} | {c['buttonsFromSavedIdea']} | {c['buttonsFromHome']} | "
                f"{c['fields']} | {c['choices']} | [`{c['goal']}`]({path}/06-after-inspect.png) |")
    results='\n'.join(stats(c) for c in cases)
    assert all(c['visibleReview'] for c in cases)
    assert all(c['actions']==next(row['actions'] for row in cases if row['case']==c['case']) for c in cases)
    def path(name):
        row=next(c for c in cases if c['case']==name)
        return ' → '.join(row['actions'])
    content=f"""# ZM-17 旧版独立浏览器实测

版本 `{data['revision']}`，Linux Chromium {data['browser']}。ZIP 的 SHA-256 为 `{data['archiveSha256']}`。见[冻结条件](criteria.md)、[方法、边界和故障](baseline-method.md)及[逐案统计](baseline.json)。

| 入口 / 像素 | 导航选择 | 执行确认 | 从已保存 | 从首页 | 另填表 | 另选文件 | 独审领件后个人页 |
|---|---:|---:|---:|---:|---:|---:|---|
{results}

“从已保存”合计含执行确认，终点是明确允许接收后返回个人空间。“从首页”再加“说说我的想法”和“仅讨论”，另有一次原话输入。已有工程的开项准备不计入交办。手机宽度为触摸模拟。

- 已有工程依次点 {path('existing')}。
- 新建工程依次点 {path('new')}。

四次各自使用新个人目录及两份不同的测试身份。预览时都看到原话、两份文件及两人的公开身份，接收范围和退出后的行为在交办后的[返回确认](baseline-existing-390/04-grant.png)另行显示。每个工程的 4 张额度使用了 1 张。独审分别从独立原件领到作者交回的同一批两份文件，标题已从月报改为周报，英文说明未动。原单与开项原件摘要保持一致。全部停在等待独审的第一轮，无独审裁决和用户签收。

四个正式用例使用相同脚本 `{cases[0]['scriptSha256']}`。早期调试记录 probe01、probe02 和 probe03 全部保留，未重复计入正式对照。probe01 的个人页即时截图曾滞后，probe02 在开项前被测试代码误拦，probe03 在修正守卫前走完新建桌面路径。四案复算可在本目录运行 `python3 -B audit.py`，目录完整性用 `sha256sum -c baseline.sha256`。维护项目自身的验收与实际用户签收仍由各自的负责人决定。
"""
    (BASE/'baseline.md').write_text(content)
    flat=['criteria.md','criteria.sha256','route.py','run.sh','baseline-method.md','baseline.json','baseline.md','audit.py','summarize.py']
    items=[BASE/f for f in flat]
    for folder in [*(c['dir'] for c in cases),'probe01','probe02','probe03']:
        items.extend(sorted((BASE/folder).glob('*')))
    (BASE/'baseline.sha256').write_text(''.join(f'{digest(p)}  {p.relative_to(BASE).as_posix()}\n' for p in items))
if __name__=='__main__':write()
