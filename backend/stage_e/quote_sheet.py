"""只读试算。每月元为整套方案的固定月总额，退出元在所选期限末支付一次，总预算覆盖全期。"""
import csv
import io
import json
import re
from unicodedata import normalize

from . import costs

_COLUMNS = ("方案", "一次性元", "每月元", "退出元", "依据")
_MAX_BYTES = 32 * 1024


def _money(value, field):
    try:
        costs._terms(value)
    except ValueError:
        raise ValueError(f"{field}请填 0 至 999999999.99 的人民币金额，整数部分不加前导零，最多两位小数。") from None


def _rows(sheet):
    if type(sheet) is not str or not sheet:
        raise ValueError("第 1 行缺少表头，请提供 UTF-8 报价表。")
    try:
        if len(sheet) > _MAX_BYTES or len(sheet.encode()) > _MAX_BYTES:
            raise ValueError("报价表超过 32 KiB，请缩短内容。")
    except UnicodeEncodeError:
        raise ValueError("报价表含无效字符，请使用 UTF-8 文本。") from None
    lines = io.StringIO(sheet.removeprefix("\ufeff"), newline=None)
    header = lines.readline()
    separators = [s for s in (",", "，", "\t") if s in header]
    if len(separators) != 1:
        raise ValueError("第 1 行表头请统一使用英文逗号、中文逗号或制表符分隔。")
    sep, = separators
    # csv.reader accepts stray quotes in unquoted fields. Require complete
    # quoting per cell and a single physical line, as costs forbids newlines.
    cell = rf'(?:"(?:[^"]|"")*"|[^{sep}"]*)'
    row = re.compile(rf'{cell}(?:{sep}{cell})*')
    lines.seek(0)
    for number, line in enumerate(lines, 1):
        if number > 33:
            raise ValueError("第 34 行方案超出上限，最多比较 32 个方案。")
        line = line.removesuffix("\n")
        if '"' in line and not row.fullmatch(line):
            raise ValueError(f"第 {number} 行的字段引号不完整，请用双引号包住整格，格内双引号写两次。")
        try:
            values = next(csv.reader([line], delimiter=sep, strict=True))
        except csv.Error:
            raise ValueError(f"第 {number} 行的字段格式有误，请检查分隔符和双引号。") from None
        if number == 1:
            if len(values) != 5 or set(values) != set(_COLUMNS):
                raise ValueError("第 1 行表头必须且只能各有一列方案、一次性元、每月元、退出元、依据。")
            columns = values
        elif len(values) != 5:
            raise ValueError(f"第 {number} 行应有 5 个字段，请检查缺列、多列或分隔符。")
        else:
            yield number, dict(zip(columns, values))


def preview(body):
    """Return only costs.evaluate output. No project, report or review state is created."""
    if type(body) is not dict or body.keys() != {"sheet", "budget", "start", "end"}:
        raise ValueError("试算只接受报价表、总预算、最短月数和最长月数四个字段。")
    start, end, budget = body["start"], body["end"], body["budget"]
    if type(start) is not int or not 1 <= start <= 120:
        raise ValueError("最短月数必须是 1 至 120 的整数。")
    if type(end) is not int or not start <= end <= 120:
        raise ValueError("最长月数必须是整数，不小于最短月数且不超过 120。")
    if type(budget) is not str:
        raise ValueError("总预算请用人民币金额字符串填写。")
    _money(budget, "总预算")
    limits = dict(最短月数=start, 最长月数=end, 总预算元=budget)
    files = {"预算.json": json.dumps(limits).encode()}
    names = {}
    for number, fields in _rows(body["sheet"]):
        for column, value in fields.items():
            field = f"第 {number} 行「{column}」"
            if column in ("方案", "依据"):
                limit = 48 if column == "方案" else 120
                try:
                    costs._label(value, limit)
                except ValueError:
                    raise ValueError(f"{field}请填 1 至 {limit} 个字符，去除首尾空白和控制字符。") from None
            else:
                _money(value, field)
        name = " ".join(normalize("NFKC", fields["方案"]).casefold().split())
        if name in names:
            raise ValueError(f"第 {number} 行「方案」与第 {names[name]} 行重复，请使用不同名称。")
        names[name] = number
        files[f"{number}.json"] = json.dumps(fields, ensure_ascii=False).encode()
    if len(names) < 2:
        raise ValueError(f"第 {len(names)+2} 行缺少方案，至少需要两个方案。")
    return costs.evaluate(costs.parse(files))
