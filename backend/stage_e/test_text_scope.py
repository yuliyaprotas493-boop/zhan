"""Owner-facing constraints are evaluated before creating an order."""
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest

from batch2_protocol import digest
from verification import text_audit
from . import engineering, text_scope as scope, work_order

ASK='把“旧”改成“新”'
NOTES=dict(understanding="按原件改词",rationale="只改命中文字",acceptance=["文件未增减"])


class TextScope(unittest.TestCase):
    def test_matches_and_after_return(self):
        files={"a.MD":"旧和旧\r\n".encode(),"b.json":'{"汉字":["旧",0.5e10,null]}'.encode(),
               "c.rst":b"unmodified", "d.markdown":b""}
        order=scope.plan('  请 将 所有文件中的 “旧” 统一 替换为 "新" 。 ',files)
        self.assertEqual(order.preview(),dict(before="旧",after="新",matches={"a.MD":2,"b.json":1}))
        outputs={"candidate/"+k:sha256(files[k].decode().replace("旧","新").encode()).hexdigest()
                 for k in order.matches}
        with self.assertRaisesRegex(scope.NotApplicable,"退回"):
            scope.plan(ASK,files,previous=digest(outputs))
        self.assertEqual(scope.plan('把“旧”改为“改”',files,previous=digest(outputs)).matches,order.matches)
        self.assertEqual(scope.instruction(ASK,{"afterReturn":{"reason":"new"}}),"new")

    def test_preserve_original_utterance(self):
        for text in ("不要"+ASK,ASK+"，再发邮件", "如果通过就"+ASK,ASK+"\n",ASK.replace("旧","新"),
                     ASK.replace("新"," 新"), "把“abc”改成“”",ASK.replace("旧","a\u200bbc"),
                     '把“旧”改成“新”\u2028',ASK.replace("旧","旧"*97),ASK.replace("旧","old\\n")):
            with self.subTest(text=text),self.assertRaises(scope.NotApplicable):
                scope.parse_rule(text)
        self.assertEqual(scope.parse_rule('请把「a.*」改成“花$1”'),("a.*","花$1"))

    def test_ambiguous_json_is_never_partially_accepted(self):
        for value in ('{"旧":"旧"}','"\\u65e7"','{"k":"旧","k":"new"}','["旧",1e400]',
                      '["旧",NaN]', '["旧","\\ud800"]','["旧",]','{"\\u65e7":"v"}'):
            with self.subTest(value=value),self.assertRaises(scope.NotApplicable):
                scope.plan(ASK,{"ok.md":"旧".encode(),"B.JSON":value.encode()})
        for old in ("1","u","0061","null",":"):
            with self.subTest(old=old),self.assertRaises(scope.NotApplicable):
                scope.plan('把“'+old+'”改成“2”',{"a.json":b'{"k":[1,null,"\\u0061"]}'})

    def test_only_limited_batch(self):
        for files in ({"a.js":b"x"},{"a.txt":b"x"*4097},{"a.txt":b"y"},{"a.txt":b"\xff"},
                      {str(i)+".md":b"x" for i in range(5)},{"x"*230+".md":b"x"},
                      {"a.txt":b"x"+b"a"*(2**21-1)},{"a.txt":b"x\rfoo"}):
            with self.assertRaises(scope.NotApplicable):
                scope.plan('把“x”改成“yy”',files)
        self.assertEqual(scope.plan('把“x”改成“yy”',{"x.txt":b"x"*4096}).matches,{"x.txt":4096})
        with self.assertRaises(scope.NotApplicable):
            scope.admit(SimpleNamespace(wb=SimpleNamespace()),ASK)

    def test_escape_spelling_is_not_an_editable_character(self):
        text="把“1”改成“2”"
        for original in (b'{"x":"\\u0031"}',b'{"x":"1\\u0031"}'):
            with self.assertRaises(scope.NotApplicable):
                scope.plan(text,{"a.json":original})
        # Literal 1 following an escaped backslash is a plain value character.
        raw=b'{"x":"\\\\u0031"}'
        self.assertEqual(scope.plan(text,{"a.json":raw}).matches,{"a.json":1})

    def test_complete_artifact_path_and_all_unmodified_materials(self):
        allowed="a"*208+".txt"
        self.assertEqual(scope.plan('把“a”改成“b”',{allowed:b"a"}).matches,{allowed:1})
        for files in ({"a"+allowed:b"a"},{"a.txt":b"a","b.rst":b"x\fy"}):
            with self.assertRaises(scope.NotApplicable):
                scope.plan('把“a”改成“b”',files)

    def test_encoded_receipt_budget_before_registration(self):
        # Two 2 MiB files can require more than 16 MiB to sign after quoting.
        for token,accepted in [(b'"',False),(b"\\",False),(b" ",True)]:
            raw=b"x"+token*((2<<20)-2)+b"x"
            files={"a.txt":raw,"b.txt":raw}
            if accepted:
                self.assertEqual(scope.plan('把“x”改成“y”',files).matches,{"a.txt":2,"b.txt":2})
            else:
                with self.assertRaisesRegex(scope.NotApplicable,"16 MiB"):
                    scope.plan('把“x”改成“y”',files)

    def test_only_enrolled_role_can_read_private_key(self):
        with TemporaryDirectory(dir="/tmp") as folder:
            both={}
            for role,(name,family) in scope.PROGRAMS.items():
                home=Path(folder)/role
                with self.assertRaises(ValueError):
                    engineering.create(home,role,name,family)
                self.assertFalse(home.exists())
                person=engineering.create(home,role,name,family,service=True)
                self.assertTrue(scope.program(person,role))
                with self.assertRaises(ValueError):
                    engineering.Operator(home,role)
                both[role]=engineering.Operator(home,role,service=True).person
            self.assertTrue(scope.local(**both))
            plain=engineering.create(Path(folder)/"plain","engineer","supply","gpt")
            with self.assertRaises(ValueError):
                work_order.separate(plain,both["reviewer"])
            with self.assertRaises(ValueError):
                work_order.separate(dict(both["engineer"],instance="engineer-x"),both["reviewer"])
            with self.assertRaises(ValueError):
                engineering.Operator(Path(folder)/"plain","engineer",service=True)
            self.assertEqual(plain,engineering.Operator(Path(folder)/"plain","engineer").person)

    def test_admitted_report_is_independently_reproducible(self):
        for old,new,value in [("x","XX","x x"), ("a","aa","a\\n\\t a"),
                              ("羊","大羊","羊羊"), ("yy","xx","yyy"),("x","y","\\u0061x")]:
            text=f'把“{old}”改成“{new}”'
            files={"guide.json":('["'+value+'"]').encode()}
            order=scope.plan(text,files)
            outputs={k:v.replace(old.encode(),new.encode()) for k,v in files.items()}
            self.assertEqual(order.matches,text_audit.audit(text,files,outputs)["matches"])
