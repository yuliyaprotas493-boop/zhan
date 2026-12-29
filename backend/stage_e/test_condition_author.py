"""Pure grammar and renderer checks. These inputs are not model or delivery evidence."""
from unittest import TestCase

from .condition_author import parse, render, formulas


class Branches(TestCase):
    def test_preserves_source_semantics(self):
        for field, test, bound in (("[...form.bio]",">",91),("bio","<=",3)):
            original = f'{{{field}.length {test} {bound} && <span role="alert">限制</span>}}'
            target = parse(original,"bio")
            self.assertEqual(target["value"],field+".length")
            pos, neg, *_ = formulas(target)
            result = render(target,dict(met=dict(prefix="差值",value=pos,suffix="个"),
                                       other=dict(prefix="余量",value=neg,suffix="枚")))
            self.assertTrue(result.startswith(original.split(" &&")[0]+' ? <span role="alert">差值'))
            self.assertIn(pos,result)
            self.assertIn(neg,result)
            self.assertIn(' : <span role="status">余量',result)

    def test_ambiguous_or_executable_source_is_outside_this_edit(self):
        for src in ("{input.length > 89 && <p>错</p>}", "{bio.length > limit && <p>错</p>}",
                    "{bio.length > 4 && <p onClick={remove}>错</p>}",
                    "{tracker(bio).length > 4 && <p>错</p>}", "{bio.length > 4 && <p>{message}</p>}"):
            self.assertIsNone(parse(src,"bio"))

    def test_renderer_does_not_allow_other_expressions_or_markup(self):
        rule = parse("{bio.length < 7 && <small>短</small>}","bio")
        branch = dict(prefix="已填",value="bio.length",suffix="次")
        for patch in [dict(prefix="</small>"), dict(value="external()"), dict(prefix="还有5"), dict(prefix="{x}")]:
            self.assertRaises(ValueError,render,rule,dict(met=branch,other=dict(branch,**patch)))
        self.assertRaises(ValueError,render,rule,dict(met=branch))


class Measures(TestCase):
    """Test mathematical choices and the call boundary without generating any response."""

    def test_display_legend_and_side_cannot_disagree(self):
        from .condition_author import _legend,_measures
        for op,check,name,formula in [
            (">=","<","剩余","27 - topic.length"), (">=",">=","超出","topic.length - 27"),
            ("<","<","还差","27 - topic.length"), ("<",">=","高出下限","topic.length - 27"),
        ]:
            rule = parse(f"{{topic.length {op} 27 && <small>限制</small>}}","topic")
            legend = _legend(rule,check)
            self.assertEqual(_measures(rule,check)[legend[name]],formula)
            self.assertEqual(_measures(rule,check)[legend["当前总量"]],"topic.length")

    def test_magnitude_direction_and_equality_follow_source(self):
        from .condition_author import _measured

        high = dict(label="多出", measure="高于界限的差量", unit="项")
        low = dict(label="还差", measure="低于界限的差量", unit="项")
        for op in (">", ">=", "<", "<="):
            row = f'{{[...draft.tags].length {op} 27 && <small role="alert">核对数量</small>}}'
            rule = parse(row, "tags")
            above = op.startswith(">")
            data = dict(met=high, other=low) if above else dict(met=low, other=high)
            actual = _measured(rule, data)
            excess = "多出 {[...draft.tags].length - 27} 项"
            short = "还差 {27 - [...draft.tags].length} 项"
            self.assertEqual(actual, f'{{[...draft.tags].length {op} 27 ? '
                             f'<small role="alert">{excess if above else short}</small> : '
                             f'<small role="status">{short if above else excess}</small>}}')
            self.assertRaises(ValueError, _measured, rule, dict(met=data["other"], other=data["met"]))

    def test_distinct_measures_and_percentage_denominator(self):
        from .condition_author import _measured

        rule = parse("{rows.length <= 53 && <span>状态</span>}", "rows")
        total = dict(label="已收集", measure="当前总量", unit="份")
        limit = dict(label="上限", measure="界限本身", unit="份")
        percentage = dict(label="进度", measure="当前总量占界限的百分比", unit="")
        result = _measured(rule, dict(met=total, other=limit))
        self.assertIn("已收集 {rows.length} 份", result)
        self.assertIn("上限 {53} 份", result)
        result = _measured(rule, dict(met=percentage, other=limit))
        self.assertIn("进度 {rows.length * 100 / 53} %", result)
        zero = parse("{rows.length > 0 && <span>状态</span>}", "rows")
        self.assertRaises(ValueError, _measured, zero, dict(met=percentage, other=total))

    def test_user_terms_are_escaped_and_never_become_code(self):
        from .condition_author import _measured

        rule = parse("{deck.length > 5 && <p>提示</p>}", "deck")
        side = dict(label="A&B", measure="当前总量", unit="张")
        self.assertIn("A&amp;B", _measured(rule, dict(met=side, other=side)))
        for change in (dict(label="<em>"), dict(measure="run()"), dict(label="总数5"), dict(unit="{cost}"),
                       dict(unit="\u202e"), dict(unit="%"), dict(extra=True), dict(measure=[])):
            self.assertRaises(ValueError, _measured, rule, dict(met=side, other=dict(side, **change)))

    def test_one_bounded_request_gives_each_branch_only_applicable_choices(self):
        from .condition_author import compose_measure

        requests = []

        def inspect(*args):
            requests.append(args)
            raise RuntimeError("stop here")

        original = '{slots.length >= 8 && <output className="alert">提示</output>}'
        brief = "上次未通过 只核对不成立时的提示"
        with self.assertRaisesRegex(RuntimeError, "stop here"):
            compose_measure(inspect, brief, "2:12", original, "slots")
        (system, user, schema, limit), = requests
        self.assertIn(brief, user)
        self.assertIn("met 当前量 >= 界限 8", user)
        self.assertIn("other 当前量 < 界限 8", user)
        self.assertIn("另一边保留", system)
        self.assertLessEqual(limit, 320)
        sides = schema["properties"]["edits"]["properties"]
        self.assertEqual(sides.keys(), {"met", "other"})
        for side, relation in (("met", "高于"), ("other", "低于")):
            choices = sides[side]["properties"]["measure"]["enum"]
            self.assertEqual(choices, [relation+"界限的差量", "当前总量", "界限本身", "当前总量占界限的百分比"])
        for unsafe in (original.replace("className", "onClick"), original.replace("8", "08"),
                       original.replace("8", "８"), original.replace("slots", "missing")):
            self.assertRaises(ValueError, compose_measure, inspect, brief, "2:12", unsafe, "slots")
        self.assertEqual(len(requests), 1)
