from unittest import TestCase

from .dialogue_totals import contradictions, cross_check, free_terms, requested_unit, supplied_items


class DiscussionTotals(TestCase):
    def test_explicit_counter_conflict_is_for_review_not_automatic_correction(self):
        q="有十二张展签，平均分成三组。每组几张？只说数字和单位。"
        self.assertEqual(requested_unit(q),"张")
        self.assertIn("核对单位",contradictions(q,"4组。")[0])
        self.assertFalse(contradictions(q,"4 张。"))
        self.assertFalse(contradictions(q,"三组，每组四张。"))
        self.assertTrue(contradictions("纸装订好后一共多少本？","十二页"))
        for question in ("一共几本，几页？", "那几张展签怎么办？", "翻译“几张？”", "每组几页？请换算成张"):
            self.assertIsNone(requested_unit(question))
            self.assertFalse(contradictions(question,"4组。"))

    def test_purchase_advice_for_newly_free_items(self):
        question="沿用刚才的预算，书架免费。先做哪件事？不超过三十字。"
        self.assertEqual(supplied_items(question),["书架"])
        self.assertIn("建议购买",contradictions(question,"预算建议：先买书架。书架免费，优先确保书籍存放基础。")[0])
        self.assertTrue(contradictions("投影仪已免费提供。请重新安排。","优先采购一台投影仪。"))
        for reply in ("不必买书架。","先买书架配件。","先买书。", "之前建议买书架，现在不用了。", "请问是否购买书架？"):
            self.assertFalse(contradictions(question,reply))
        for text in ("书架免费吗？", "如果纸张免费，该怎么分？","书架免费，书架另收押金。",
                     "书架免费，仅限首日。","上次说“书架免费”。","投影仪不免费。", "书架免费试用七天。"):
            self.assertEqual(supplied_items(text),[])

    def test_free_service_conflict_does_not_depend_on_which_member_speaks(self):
        q="小区旧书交换会有40人，场地免费。物料预算300元，怎么安排？请给出分项金额，留出机动金，100字以内。"
        reply="场地费100元，物料150元，留50元机动。需确认场地是否含基础布置，避免超支。"
        self.assertEqual(free_terms(q),["场地"])
        self.assertIn("场地费100元",contradictions(q,reply)[0])
        self.assertEqual(cross_check(q,reply)["calculation"],"100 + 150 + 50 = 300 元")
        self.assertEqual(len(contradictions("场地费为0元，免运费。","场地：45元，配送费2.5元。")),2)
        for phrase in ("场地免费吗？","假设场地免费，算一下。","场地不免费。","对方说「场地免费」。"):
            self.assertEqual(contradictions(phrase,reply),[])
        for answer in ("场地费0元，物料100元。","无需场地费100元。","场地费100元应去掉。","活动室装饰100元。"):
            self.assertEqual(contradictions(q,answer),[])

    def test_old_wording_and_qualified_terms_are_not_current_facts(self):
        for q in ("材料对照（所选字面差异）\n基准 第 1 行：包餐，场地免费。\n对照 第 1 行：包餐，场地300元。",
                  "场地免费，仅限第一天，第二天需支付300元。", "场地免费。更正：场地费300元。",
                  "场地免费。场租300元。", "方案甲，场地免费。方案乙，另收300元。", "免运费，条件为买满300元。"):
            with self.subTest(q=q):
                self.assertEqual(free_terms(q),[])
                self.assertEqual(contradictions(q, "场地费300元，运费20元。"),[])
        self.assertIsNone(cross_check("物料预算300元，请分项，预留另计。","物料300元，预留50元。"))
        self.assertIsNone(cross_check("物料预算300元，请分项。","物料300元，预留50元，另算。"))

    def test_decimal_yuan(self):
        for request, transcript, amount, attention in (
                ("新人预算300元，如何安排？","预算300元，建议：宣传单50元，展架30元，垃圾袋20元，胶带20元，机动金210元。",330,True),
                ("布置预算为300元","宣传单50元，展架30元，布置费100元，机动金120元。",300,False),
                ("总额30元","机器：15元，材料：10元",25,False)):
            value = cross_check(request,transcript)
            self.assertIsNotNone(value)
            self.assertEqual(value["calculation"].split(" = ")[1], f"{amount} 元")
            self.assertEqual(value["attention"],attention)


        # Exercise the same decimal boundary for all three supported cap wordings.
        for phrase in ("费用不超过", "费用上限", "预算为"):
            with self.subTest(cap=phrase):
                value = cross_check(f"{phrase}0.30元", "胶水0.10元，纸0.20元。")
                self.assertEqual(value["calculation"], "0.1 + 0.2 = 0.3 元")
                self.assertFalse(value["attention"])

    def test_compared_plans_are_never_one_bill(self):
        question = "活动预算300元"
        first = "宣传单50元、展架30元、垃圾袋20元、胶带20元，机动金210元"
        second = "宣传单50元、展架30元、贴纸20元、饮用水80元、机动金120元"
        self.assertIsNone(cross_check(question, first+"；"+second, synthesis=True))
        self.assertIsNone(cross_check(question, "户部建议"+first+"；中书二席建议"+second))
        self.assertIsNone(cross_check(question, first+"，调整至180元"))
        self.assertIsNone(cross_check("预算1000元，帮我比较两种报价", "甲方材料400元、工费500元，乙方材料300元、工费400元"))
        self.assertIsNone(cross_check("预算1000元，选哪款合适？", "基础款800元，升级款950元。"))
        self.assertIsNone(cross_check("预算1000元", "基础版800元，专业版950元。"))
        self.assertIsNone(cross_check("预算1000元，推荐两款手机，买其中一款", "小米900元，荣耀800元"))
        self.assertIsNone(cross_check("预算1000元，什么手机好", "小米900元，荣耀800元"))
        self.assertIsNone(cross_check("预算1000元", "材料400元、工费500元。材料300元、工费400元"))
        self.assertIn("超出 300 元预算 30 元", cross_check(question, first)["note"])
        self.assertFalse(cross_check(question, second)["attention"])

    def test_only_explicit_final_bill_in_synthesis(self):
        question="小区旧书交换会有40人，场地免费。物料预算300元，怎么安排？请给出分项金额，留出机动金，100字以内。"
        before="户部与中书二席物料预算有冲突。户部列签到簿10元，中书二席列签到册10元，应统一。机动金户部200元，中书二席170元，需核对。"
        tail="最终方案：宣传单50元，横幅20元，签到册10元，装饰品50元，机动金130元。"
        result=cross_check(question,before+tail,synthesis=True)
        self.assertEqual(result["calculation"],"50 + 20 + 10 + 50 + 130 = 260 元")
        self.assertIn("少 40 元",result["note"])
        self.assertTrue(result["attention"])
        self.assertEqual(result["scope"],"final")
        for invalid in (before,tail+tail,tail+"另一份方案：书架300元。","最终方案：A款100元或B款80元，物料100元。",
                        "备选方案：礼品100元，宣传20元。","最终方案：横幅20元，买单价50元，材料100元。",
                        "最终方案：物料100元，胶水30元，其他待核。"):
            self.assertIsNone(cross_check(question,invalid,synthesis=True))

    def test_one_materials_allocation_without_comparison(self):
        q = "小区旧书交换会有40人，场地免费。物料预算300元，怎么安排？请给出分项金额，留出机动金，100字以内。"
        reply = "物料预算300元。分项：宣传单50元，横幅20元，签到册10元，装饰带30元，机动金220元。场地免费，不计入成本。"
        result = cross_check(q, reply, synthesis=True)
        self.assertEqual(result["calculation"], "50 + 20 + 10 + 30 + 220 = 330 元")
        self.assertIn("超出 300 元预算 30 元", result["note"])
        self.assertTrue(result["attention"])
        self.assertEqual(result["scope"], "final")
        balanced = "物料预算300元，分项金额：纸张99.50元、笔200.50元，合计300元。"
        result = cross_check(q, balanced, synthesis=True)
        self.assertEqual(result["calculation"], "99.5 + 200.5 = 300 元")
        self.assertFalse(result["attention"])
        for invalid in ("户部建议纸张100元。"+reply, reply+reply, reply+"另计50元。",
                        reply.replace("场地免费", "人工免费"), reply.replace("场地免费", "如果场地免费"),
                        reply.replace("物料预算300", "物料预算330"), reply.replace("物料预算", "宣传预算"),
                        reply.replace("横幅", "改为横幅"), reply.replace("横幅", "场地费"),
                        reply.replace("横幅", "户部列横幅"), reply.replace("横幅", "中书建议横幅"), reply.replace("横幅", "小计"),
                        reply.replace("横幅", "单价"), reply.replace("横幅", "宣传单")):
            with self.subTest(invalid=invalid):
                self.assertIsNone(cross_check(q, invalid, synthesis=True))
        for changed in ("假设场地免费", "场地免费，另收押金", "场地免费，比较两种方案", "场地待定"):
            self.assertIsNone(cross_check(q.replace("场地免费", changed),reply,synthesis=True))

    def test_included_items_are_a_partial_list_not_a_second_budget(self):
        q = "场地免费。物料预算300元，怎么安排？请给出分项金额。"
        reply = "场地0元，物料300元含宣传单50元、横幅30元、饮用水100元、机动金50元。"
        result = cross_check(q,reply)
        self.assertEqual(result["calculation"], "50 + 30 + 100 + 50 = 230 元")
        self.assertIn("是否列全", result["note"])
        self.assertTrue(result["attention"])
        self.assertNotIn("scope", result)
        self.assertIsNone(cross_check(q,reply,synthesis=True))
        for invalid in (reply.replace("0元", "5元"), reply.replace("物料300", "物料200"),
                        reply.replace("含宣传单", "含税价"), reply.replace("物料", "器材"),
                        reply.replace("横幅", "横幅含配送"), reply.replace("横幅", "若购买横幅"),
                        reply+"也可买纸80元。", reply+"预留另计。"):
            with self.subTest(invalid=invalid):
                self.assertIsNone(cross_check(q,invalid))

    def test_repricing_and_estimates_do_not_balance_a_spending_plan(self):
        q = "物料预算300元，怎么安排？请给出分项金额。"
        for items in ("户部估算印刷费180元，礼部估算印刷费120元", "印刷费原定180元、现定120元",
                      "原价纸张180元，现价纸张120元", "初定印刷费180元，改定印刷费120元"):
            for prefix, lead in (("物料300元含",False), ("物料预算300元。分项：",True),
                                 ("最终方案：",True), ("",False)):
                with self.subTest(items=items,prefix=prefix):
                    self.assertIsNone(cross_check(q,prefix+items+"。",synthesis=lead))
        final = "户部估算印刷费180元，礼部估算印刷费120元。最终方案：印刷费120元，材料180元。"
        self.assertEqual(cross_check(q,final,synthesis=True)["calculation"],"120 + 180 = 300 元")

    def test_first_amount_after_explicit_materials_budget_counts_once(self):
        question="场地免费。物料预算300元，怎么安排？请给出分项金额。"
        bill="物料预算300元，含宣传单50元、横幅20元、签到簿10元、笔10元、垃圾袋20元、胶带10元、机动金200元。场地免费，无需额外支出。"
        check=cross_check(question,bill)
        self.assertEqual(check["calculation"],"50 + 20 + 10 + 10 + 20 + 10 + 200 = 320 元")
        self.assertTrue(check["attention"])
        self.assertIn("超出 300 元预算 20 元",check["note"])
        self.assertIsNone(cross_check(question,"物料预算300元，含税价50元、其他20元。"))
        nested=cross_check(question,"物料200元，含配送50元、备用100元。")
        self.assertIn("另有金额未相加",nested["note"])

    def test_totals_are_not_another_line_item_or_a_new_reserve(self):
        q="预算300元，怎么安排？"
        for summary in (True,False):
            prefix="最终方案：" if summary else ""
            for name in ("总费用","总成本","总开支","总支出","合计","总和","费用合计"):
                reply=prefix+f"交通100元，食宿200元，{name}300元。"
                checked=cross_check(q,reply,synthesis=summary)
                self.assertFalse(checked["attention"])
                self.assertEqual(checked["calculation"],"100 + 200 = 300 元")
            checked=cross_check(q,prefix+"交通100元，食宿200元，总费用200元。",synthesis=summary)
            self.assertTrue(checked["attention"])
            self.assertIn("与回复写的 200 元不同",checked["note"])
            self.assertIsNone(cross_check(q,"预留金另计。"+prefix+"交通100元，食宿200元，预留50元。",synthesis=summary))

    def test_ambiguous_money_does_not_pass(self):
        for question, response in (("预算1000元","方案A：材料400元，工费500元。方案B：材料300元，工费400元"),
                                   ("预算1000元","房租800元，优惠300元，设备400元"),
                                   ("单人预算100元","甲80元，乙90元")):
            self.assertIsNone(cross_check(question,response))
        self.assertIsNone(cross_check("分别报价？","甲15元、乙30元"))
        self.assertIsNone(cross_check("预算30元，另有补贴10元","纸15元，笔25元"))
        for transcript in ("单价5元，3组共15元", "油费约10元，材料20元", "A 1,000元，B 2,000元",
                           "方案一：15元，方案二：25元", "胶带20元/卷，纸杯10元/包"):
            self.assertIsNone(cross_check("预算30元",transcript))
        warn = cross_check("预算30元","胶带10元，纸20元，还有一笔每人1元。")
        self.assertTrue(warn["attention"])
        self.assertIn("未相加",warn["note"])
