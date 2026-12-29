"""Personal wording uses the real discussion journal. No project, order or approval."""
from unittest import TestCase

from . import test_idea_authority_qa as qa, text_scope


WORDS=dict(before="旧称",after="新称")


class WordingRules(TestCase):
    def test_exact_round_trip_or_refuse(self):
        for source in ("旧称","💡"*96,"项  目","e\u0301",'a「b',r"c:\temp", " 内容",
                       "甲\n乙", "条件\u202e", '"a"', "相同", "A"*97, 42, None, "", True):
            with self.subTest(value=source):
                fields=dict(before=source,after="相同")
                if source in ("旧称","💡"*96,"项  目","e\u0301"):
                    self.assertEqual(text_scope.parse_rule(text_scope.wording(fields)),(source,"相同"))
                else:
                    self.assertRaises(text_scope.NotApplicable,text_scope.wording,fields)
        for bad in ([], None, dict(before="少一栏"), dict(WORDS,file="one.txt")):
            self.assertRaises(text_scope.NotApplicable,text_scope.wording,bad)

    def test_a_desk_without_text_programs_refuses_the_shortcut(self):
        p=qa.FollowUps()
        self.addCleanup(p.doCleanups)
        p.setUp()
        self.assertNotIn("commission",p.call(qa.DESK)["projectShelf"])
        before=p.call(qa.IDEAS)
        p.call(qa.IDEAS,dict(requestId="no-programs",wording=WORDS),status=409)
        self.assertEqual(p.call(qa.IDEAS),before)
