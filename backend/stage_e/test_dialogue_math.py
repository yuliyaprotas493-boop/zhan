from unittest import TestCase
from .dialogue_math import discrepancies
from .dialogue_totals import cross_check


class MathChecks(TestCase):
    def test_real_disagreement_keeps_only_the_bad_line(self):
        lines="算式：120 - (3 * 25 + 25) = 30\n总支出：3 * 25 + 25 = 100\n结余：120 - 100 = 20\n未超支"
        self.assertEqual(discrepancies(lines), ["按算式复算，120 - (3 * 25 + 25) 应为 20，原答写的是 30。"])
        self.assertIn("应为 45 元",discrepancies("120元 - (3本 × 25元/本) = 30元")[0])

    def test_precedence_and_decimal(self):
        for line in ["1+2×3=7", "支出：0.1 + 0.2 = 0.30元", "100－（3＋4）×5＝65", "1/8=0.125",
                     "2*(1-3)=-4", "1.01*2.01=2.03元", "10÷3=3.33"]:
            self.assertFalse(discrepancies(line),line)
        for line in ["2+3*4=20","0.10+0.2=0.4","结余：5.9－（2×2.1）＝1.8元","(2-6)/2=2"]:
            self.assertEqual(len(discrepancies(line)),1,line)
        self.assertEqual(len(discrepancies("7*8=55\n"*5)),3)

    def test_abstains_on_ambiguity_or_invalid_syntax(self):
        q = "预算为120元，买3本每本25元的书后，还剩多少钱？给出算式。"
        for line in ["1件/2元=2", "120元-3箱×25元/本=10元", "一百二十.00-3×25=30元","120-3×二十五.00=30元",
                     "8.9^2=3","2/0=0","(8*2=0","1/3=10","1 0+1=4","1,200-30=70","1*2=0.7=1.7",
                     "1+3=8？", "约3+8=9", "- 1 + 2 = 1", "－ 1 + 2 = 1", "0.1+0.20=.3", "2+"*90+"3=4"]:
            self.assertFalse(discrepancies(line),line)
            self.assertIsNone(cross_check(q,line),line)
