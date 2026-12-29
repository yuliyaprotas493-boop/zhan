"""Pure caption ranking. No model, project tool, browser or route dispatch."""
from unittest import TestCase

from .scene_match import match
from .surface_author import options


def scenes(*labels):
    return [dict(label=v, kind="action") for v in labels]


class SceneMatch(TestCase):
    def test_live_options_and_original_indices(self):
        files = {"demo.jsx": """function Dashboard() {
          return <section>
            <h2>工作区管理</h2>
            <button onClick={save}>保存</button>
            <button onClick={download}>导出 CSV</button>
          </section>;
        }"""}
        wish = "不要动「工作区管理」，请给“导出ＣＳＶ”按钮换个颜色。"
        rows = options(wish, files)
        self.assertGreaterEqual(len(rows),2)
        indices = match(wish,rows)
        self.assertEqual([list(rows.values())[i]["label"] for i in indices],["导出 CSV"])
        reversed_rows = list(reversed(rows.values()))
        self.assertEqual([reversed_rows[i]["label"] for i in match(wish,reversed_rows)],["导出 CSV"])

    def test_quotes_qualifiers_and_negation(self):
        rows = scenes("账户管理","个人设置","导出 CSV","导出","关闭")
        self.assertEqual(match("「账户管理」页面里“个人设置”菜单里的『导出ＣＳＶ』按钮",rows),[2,0,1])
        self.assertEqual(match("别动“关闭”，只改导出 CSV 按钮",rows),[2])
        self.assertEqual(match("把「关闭」改成「导出」",rows),[4])
        self.assertEqual(match("不是导出 CSV，而是关闭",rows),[4])
        self.assertEqual(match("关闭按钮保持不变",rows),[])
        self.assertEqual(match("关闭按钮也别动",rows),[])
        self.assertEqual(match("修改“保持登录”里的“关闭”按钮",scenes("保持登录","关闭")),[1,0])
        self.assertEqual(match("Don’t change Export, edit Import",scenes("Export","Import")),[1])
        self.assertEqual(match('change "Export" button, not "Publish"',scenes("Publish","Export")),[1])
        self.assertEqual(match("Keep 'Save', update `Save As`",scenes("Save","Save As")),[1])

    def test_namesakes_and_ties(self):
        rows = scenes("开启","开启","开启","开启")
        self.assertEqual(match("把开启按钮变大",rows),[])
        self.assertEqual(match("把开启按钮变大",rows[:2]),[0,1])
        self.assertEqual(match("同时修改「发送」和「撤销」",scenes("撤销","发送")),[0,1])
        self.assertEqual(match("更改退款申请记录标题",scenes("申请","退款申请记录")),[1])
        self.assertEqual(match("调整到期借阅的标题",scenes("到期借阅记录","申请记录")),[0])

    def test_non_targets(self):
        for wish in ("配置网络接口", "render a spreadsheet", "修改‘API’面板", "第一行", "搜索引擎优化", "", None):
            self.assertEqual(match(wish,scenes("red","read","APIs","搜索历史","第一份")),[])
        self.assertEqual(match("优化上传", [dict(label="清除",component="上传",path="上传.jsx")]),[])
        self.assertEqual(match("上传", {"上传":{}}),[])
