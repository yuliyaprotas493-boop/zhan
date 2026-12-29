"""In-memory-only quote previews. No signing material or workspace is required."""
from copy import deepcopy
import csv
import io
import json
from unittest import TestCase
from unittest.mock import patch

from . import costs
from .quote_sheet import preview


HEADER = "方案,一次性元,每月元,退出元,依据"
A = '甲,0,50.1,5,"报价,含""税"""'
B = "乙,240,10.10,5,询价"
BODY = dict(sheet="\n".join((HEADER, A, B)), budget="900.00", start=3, end=12)


class QuoteSheet(TestCase):
    def rejected(self, message, **changes):
        with self.assertRaisesRegex(ValueError, message) as caught:
            preview(dict(BODY, **changes))
        self.assertNotIn("私密", str(caught.exception))

    def test_same_result_as_existing_engine_and_no_effects(self):
        files = {"预算": dict(最短月数=3, 最长月数=12, 总预算元="900.00"),
                 "1": dict(方案="甲", 一次性元="0", 每月元="50.1", 退出元="5", 依据='报价,含"税"'),
                 "2": dict(方案="乙", 一次性元="240", 每月元="10.10", 退出元="5", 依据="询价")}
        expected = costs.evaluate(costs.parse({k+".json": json.dumps(v).encode() for k, v in files.items()}))
        original = deepcopy(BODY)
        with patch("builtins.open", side_effect=AssertionError), patch.object(costs, "render", side_effect=AssertionError):
            result = preview(BODY)
        self.assertEqual(BODY, original)
        self.assertEqual(result, expected)
        opts = {row["name"]: row for row in result["options"]}
        self.assertEqual(opts["甲"]["lastFen"], 12*5010 + 500)
        self.assertEqual(opts["乙"]["firstFen"], 24000 + 3*1010 + 500)
        self.assertEqual(result["bands"][1], {"from": 6, "through": 6, "best": ["乙", "甲"]})

    def test_csv_tsv_bom_crlf_and_arbitrary_column_order(self):
        for delim in (",", "，", "\t"):
            output = io.StringIO()
            writer = csv.writer(output, delimiter=delim, quoting=csv.QUOTE_ALL)
            for fields in csv.reader(BODY["sheet"].splitlines()):
                writer.writerow(fields[::-1])
            self.assertEqual(preview(dict(BODY, sheet="\ufeff"+output.getvalue())), preview(BODY))

    def test_numeric_limits(self):
        data = HEADER + "\na,0,0,0,依据\nb,999999999.99,0.01,1.1,依据"
        result = preview(dict(BODY, sheet=data, start=120, end=120, budget="0"))
        self.assertEqual(result["options"][1]["lastFen"], 100000000229)
        for bad in (True, None, 1, 0.1, "1e2", "1.123", "1.", "01", "-1", "1000000000", "私密"):
            self.rejected("总预算", budget=bad)
        for bad in (True, 0, "1", 121, None, 1.5):
            self.rejected("最短月数", start=bad)
            self.rejected("最长月数", end=bad)
        self.rejected("最长月数", end=2)

    def test_strict_request_and_limits(self):
        for bad in (None, [], {}, dict(BODY, extra="私密")):
            with self.assertRaises(ValueError):
                preview(bad)
        for bad in ("", None, [], 1, "\ud800", "私密"*6000):
            self.rejected("表", sheet=bad)
        rows = [HEADER] + [f"{i},1,2,3,依据" for i in range(33)]
        self.rejected("第 3 行.*方案", sheet="\n".join(rows[:2]))
        self.assertEqual(len(preview(dict(BODY, sheet="\n".join(rows[:-1])))["options"]), 32)
        self.rejected("第 34 行.*方案", sheet="\n".join(rows))

    def test_header_and_row_width(self):
        for header in ("方案,方案,每月元,退出元,依据", "私密,一次性元,每月元,退出元,依据",
                       HEADER + ",依据", HEADER.replace(",", ";"), HEADER.replace(",", "\t", 1)):
            self.rejected("第 1 行.*表头", sheet="\n".join((header, A, B)))
        for row in ("", "甲,0,1,2", "私密,1,2,3,4,5", '甲,0,1,2,"未闭合', '甲,0,1,2,私"密'):
            self.rejected("第 2 行.*字段", sheet="\n".join((HEADER, row, B)))

    def test_named_field_and_no_data_echo(self):
        for column, bad in zip(HEADER.split(","), ("私密"*25, "私密", "0.001", "-1", "私密"*61)):
            fields = B.split(",")
            fields[HEADER.split(",").index(column)] = bad
            self.rejected("第 3 行.*"+column, sheet="\n".join((HEADER, A, ",".join(fields))))
        for bad in ("", " 私密", "私密\x00", "私密\u200b", "私密\u2028"):
            self.rejected("第 3 行.*依据", sheet="\n".join((HEADER, A, "乙,0,1,2,"+bad)))
        self.rejected("第 3 行.*方案.*第 2 行", sheet="\n".join((HEADER, "Ａ  B,0,1,2,X", "a b,0,1,2,Y")))
