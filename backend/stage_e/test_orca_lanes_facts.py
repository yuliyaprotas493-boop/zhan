"""Only text rules and offsets. No simulated author, reviewer, signature or model."""
from hashlib import sha256
import json
from unittest import TestCase

from .orca_lanes_checks import LINES
from .orca_lanes_facts import locate


class OriginalFacts(TestCase):
    def measured(self,kind,question,output):
        digests, rows = locate(kind,question,output)
        self.assertEqual(tuple(rows),tuple(LINES))
        self.assertEqual(digests,dict(input=sha256(question.encode()).hexdigest(),
                                      output=sha256(output.encode()).hexdigest()))
        for row in rows.values():
            self.assertTrue(row["summary"])
            self.assertLessEqual(len(row["marks"]),12)
            for m in row["marks"]:
                text = dict(input=question,output=output)[m["source"]]
                self.assertTrue(0<=m["start"]<m["end"]<=len(text))
                self.assertEqual(m["line"],1+text.count("\n",0,m["start"]))
                self.assertLessEqual(m["end"]-m["start"],96)
        return rows

    def test_owner_document_brief(self):
        brief = "给邻居写一则读书会通知。周六下午三点在社区阅览室举行，提醒每人带一本旧书。60 字以内，直接给出中文通知，不要附加说明。"
        text = "读书会通知\r\n周六下午三点在社区阅览室举行读书会，请每人带一本旧书。"
        rows = self.measured("document",brief,text)
        self.assertIn("上限 60 字",rows["main"]["summary"])
        anchors = rows["research"]["marks"]
        self.assertEqual([text[m["start"]:m["end"]] for m in anchors if m["source"]=="output"],
                         ["周六","下午三点","社区阅览室","旧书"])
        self.assertEqual(sum(m["line"]==2 for m in anchors),4)
        self.assertIn("提醒用语",rows["console"]["summary"])
        self.assertNotIn("社区阅览室",json.dumps(rows,ensure_ascii=False))
        changed = self.measured("document",brief,text.replace("下午三点","15:00"))
        self.assertEqual(sum(m["attention"] for m in changed["research"]["marks"]),1)
        self.assertIn("改写",changed["research"]["summary"])

    def test_global_limit_and_emoji_offsets(self):
        text = "📝甲 乙\n👋丙"
        rows = self.measured("document","限3个字",text)
        m = rows["main"]["marks"][0]
        self.assertTrue(m["attention"])
        self.assertEqual(text[m["start"]:m["end"]],"👋")
        self.assertIn("超过 2 字",rows["main"]["summary"])
        for brief in ("要求每人写一段，限3个字","标题限3字","每条3字以内","请保留“限3字”"):
            self.assertNotIn("上限",self.measured("document",brief,text)["main"]["summary"])

    def test_plan_count_order_and_completion(self):
        rows=self.measured("plan","请排一个校对文稿的行动计划，列三步。",
                           "1. 标记疑点\n3. 核对\n3. 验收，完成标志为无漏项。")
        self.assertIn("要求 3 步，按行首识别 3 项",rows["main"]["summary"])
        self.assertIn("序号未接续 2 处",rows["stream"]["summary"])
        self.assertEqual([m["line"] for m in rows["stream"]["marks"] if m["attention"]],[2,3])
        self.assertIn("完成标志",rows["console"]["summary"])
        for req in ("列两步或三步","每项列三步","至少列三步"):
            self.assertNotIn("要求",self.measured("plan",req,"1. 新增 1.5 米标记")["main"]["summary"])

    def test_risks_and_repeat(self):
        text="一、风险为积水\n二、一旦降雨，采取防滑措施\n二、一旦降雨，采取防滑措施\n【负责人】待确认"
        rows=self.measured("risk_report","请列出三条风险。",text)
        self.assertIn("风险、触发、应对",rows["console"]["summary"])
        self.assertIn("待填标记 2 处",rows["infra"]["summary"])
        self.assertEqual({m["line"] for m in rows["infra"]["marks"] if m["attention"]},{3,4})

    def test_explicit_equations_and_scope(self):
        rows=self.measured("budget","预算120元，每本25元。","总支出：3 * 25 + 25 = 100\n结余：120 - 100 = 20\n未超支")
        self.assertIn("2 个等式数值一致",rows["kernel"]["summary"])
        self.assertIn("支出、余额、超支",rows["console"]["summary"])
        bad=self.measured("budget","预算10元","算式：120 - (3 * 25 + 25) = 30\n含 110 元")
        self.assertTrue(bad["kernel"]["marks"][0]["attention"])
        self.assertTrue(bad["research"]["marks"][0]["attention"])
        self.assertNotIn("110",str(bad["research"]))

    def test_calendar_pairs_and_unknown_format(self):
        rows=self.measured("document","请写一段通知。","2027年2月29日 25:83 到场，见《通知")
        self.assertEqual(sum(m["attention"] for m in rows["kernel"]["marks"]),3)
        clean=self.measured("document","请写一段通知。","2028年2月29日 15:00 到场，见《通知》")
        self.assertFalse(any(m["attention"] for m in clean["kernel"]["marks"]))
        unknown=self.measured("plan","列三点建议","甲乙")
        self.assertIn("未提取",unknown["research"]["summary"])
        self.assertIn("未识别",unknown["kernel"]["summary"])

    def test_bounded_ranges_and_literal_no_raw_private_text(self):
        private="示例编辑批注"
        text="\n".join(f"{private}第{i}行 TODO" for i in range(128))
        rows=self.measured("document",f"请保留“{private}”",text)
        self.assertNotIn(private,json.dumps(rows,ensure_ascii=False))
        self.assertEqual(len(rows["infra"]["marks"]),12)
