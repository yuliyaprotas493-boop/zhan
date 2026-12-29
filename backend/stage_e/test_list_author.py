"""Generated transformations on invented lists, without a model or a reviewer."""
from unittest import TestCase
from unittest.mock import Mock, patch

from . import list_author as author
from .local_author import propose
from .test_list_structure import SHELVES, STOCK


def replies(action,subject):
    count = action==author._COUNT
    scope = "只显示这份列表的条目总数" if count else "仅根据条目本身显示的文字筛选，清空恢复"
    return [
        dict(operation=action,subject=subject,understanding="只看我想找的条目" if not count else "看有多少个"),
        dict(locations=scope,rationale="这份清单只显示已列出的标题",acceptance=["能看结果","原记录不变"]),
        dict(edits=dict(label="一共有") if count else dict(label="查找书名",match="包含这几个字"))
    ]


class ListEdits(TestCase):
    def test_same_function_with_a_different_label_cannot_go_back_to_review(self):
        phrase = "希望借阅书目可以按输入内容搜索"
        files = {"shelf.tsx":SHELVES}
        initial = propose(phrase,files,Mock(side_effect=replies(author._FILTER,"书目")),version=23)
        change = replies(author._FILTER,"借阅书目")
        change[2]["edits"]["label"]="搜一搜"
        with patch("stage_e.list_author._render",side_effect=AssertionError("unchanged effect")):
            with self.assertRaises(author.RepeatedBehavior):
                propose(phrase,files,Mock(side_effect=change),version=23,previous=initial,feedback="操作范围不对。")
        change[2]["edits"]["match"]="以输入内容开头"
        revised = propose(phrase,files,Mock(side_effect=change),version=23,previous=initial,feedback="只看开头。")
        self.assertIn(".startsWith(",revised["edits"][-1]["new"])
        legacy = propose(phrase,files,Mock(side_effect=replies(author._FILTER,"书目")),version=22)
        self.assertNotIn("effect",legacy["selection"])

    def test_one_list_uses_only_the_visible_title(self):
        phrase = "我想给借阅书目加个搜索框，能按书名找书。"
        book = SHELVES.replace("\n","\r\n")
        infer = Mock(side_effect=replies(author._FILTER,"借阅书目"))
        result = propose(phrase,{"shelf.tsx":book},infer,version=22)
        self.assertEqual(infer.call_count,3)
        self.assertEqual(result["preflight"],"clean")
        self.assertEqual(result["selection"]["collection"]["field"],"title")
        for edit in result["edits"]:
            self.assertIn(edit["old"],book)
            book=book.replace(edit["old"],edit["new"])
        self.assertNotIn("\n",book.replace("\r\n",""))
        self.assertEqual(book.count("<input"),1)
        self.assertIn('= state("");',book)
        self.assertIn("item.title.toLowerCase().includes(listNeedle)",book)
        self.assertNotIn("item.ordinal",book)
        self.assertIn("choose(b.ordinal)",book)
        self.assertIn(": books).map(b =>",book)
        self.assertIn('type="search"',book)

    def test_count_and_filter_preserve_short_view_and_order(self):
        files={"items.jsx":STOCK, "shell.jsx":"const page=<><Inventory /><Inventory complete={false}/></>"}
        row,=author.targets(files)
        only,=author._render(row,files,author._COUNT,dict(label="件数"))
        self.assertIn("complete && <output",only["new"])
        self.assertIn("pair[1].length",only["new"])
        self.assertNotIn("filter(",only["new"])
        self.assertEqual(author._validate([only],files),"clean")
        for mode in author._MATCH:
            init,body=author._render(row,files,author._FILTER,dict(label="查询",match=mode))
            self.assertIn("= complete ? listSearch.trim()",init["new"])
            self.assertIn("complete && <input",body["new"])
            self.assertNotIn("as const",body["new"])
            self.assertIn("item.description",body["new"])
            self.assertNotIn("barcode",body["new"])
            self.assertEqual(author._validate([init,body],files),"clean")

    def test_ambiguous_or_unverified_location_does_not_pick_the_first(self):
        files={"shelf.tsx":SHELVES}
        target,=author.targets(files)
        for wish,rows in (("给借阅书目加搜索",[target,target]),("想筛选别的东西",[target])):
            self.assertRaises(ValueError,author._evidence,wish,rows)
        for bad in ("{eval()}",'"><span','\n\n'):
            self.assertRaises(ValueError,author._render,target,files,author._COUNT,dict(label=bad))
        self.assertRaises(ValueError,author._render,dict(target,column=1),files,author._COUNT,dict(label="合计"))
        for version in (21,22):
            infer=Mock(side_effect=replies(author._FILTER,"借阅书目"))
            with patch("stage_e.list_author.targets",return_value=[]) as scan:
                with patch("stage_e.guided_author.generic",return_value={"notAScan":True}):
                    self.assertEqual(propose("找借阅书目",files,infer,version=version),{"notAScan":True})
            self.assertEqual(scan.call_count,int(version==22))
            infer.assert_not_called()
