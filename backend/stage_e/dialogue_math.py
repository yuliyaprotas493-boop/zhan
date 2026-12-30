"""Read-only checks for explicit, standalone numeric equalities in local prose."""
from decimal import Decimal
from fractions import Fraction
import re

# Favour abstention. No prose slicing around arbitrary numbers, executable
# syntax, variables, inferred units, percentages, powers or implicit products.
_NUMBER = r"(?:0|[1-9][0-9]{0,11})(?:\.[0-9]{1,4})?"
_PART = re.compile(_NUMBER + r"|[()+*/-]")
_CLAIM = re.compile(
    r"(?:[*•] )?(?:(?:算式|等式|计算(?:过程|式)?|结余|余额|合计|总额|(?:总)?(?:支出|费用|花费|成本)(?:算式)?)"
    r"[ \t]*[:：][ \t]*)?([0-9() \t+*/.\-]{3,144})=[ \t]*(-?"+_NUMBER+r")[ \t]*(元)?[。！]?$")
_NORMAL = str.maketrans("×÷（）－−＋＝", "*/()--+=")


def _expression(tokens):
    """A bounded numeric grammar with exact, ordinary operation precedence."""
    pos = 0
    def atom():
        nonlocal pos
        current = tokens[pos]
        pos += 1
        if current != "(":
            return Fraction(current)
        value = add()
        if tokens[pos] != ")":
            raise ValueError
        pos += 1
        return value

    def multiply():
        nonlocal pos
        value = atom()
        while pos < len(tokens) and tokens[pos] in ("*", "/"):
            op = tokens[pos]
            pos += 1
            right = atom()
            value = value*right if op=="*" else value/right
        return value

    def add():
        nonlocal pos
        value = multiply()
        while pos < len(tokens) and tokens[pos] in ("+", "-"):
            op = tokens[pos]
            pos += 1
            right = multiply()
            value = value+right if op=="+" else value-right
        return value

    result = add()
    if pos!=len(tokens):
        raise ValueError
    return result


def discrepancies(text):
    """Explain up to three definite arithmetic conflicts. No finding isn't approval."""
    if not isinstance(text,str) or len(text)>65536 or not ("=" in text or "＝" in text):
        return []
    result = []
    for line in text.splitlines():
        if len(line)>220:
            continue
        match = _CLAIM.fullmatch(line.strip().translate(_NORMAL))
        if not match:
            if "元" in line and ("×" in line or "*" in line):
                from .dialogue_totals import price_equation, display
                expr = price_equation(line)
                if expr and expr[0]-expr[1]*expr[2] != expr[4]:
                    cap,count,price,_,stated=expr
                    result.append(f"按算式复算，{display(cap)} − {display(count)} × {display(price)} "
                                  f"应为 {display(cap-count*price)} 元，原答写的是 {display(stated)} 元。")
                    if len(result)==3:
                        break
            continue
        left, right, unit = match.groups()
        tokens = _PART.findall(left)
        if not 3<=len(tokens)<=31 or "".join(tokens)!="".join(left.split()):
            continue
        try:
            value = _expression(tokens)
        except (ValueError,IndexError,ZeroDivisionError):
            continue
        # Never flag a rounded quotient, or render an unbounded integer.
        precision = len(right.partition(".")[2])
        if abs(value)>=10**16 or abs(value-Fraction(right))*2*10**precision<=1 or (
                "/" in tokens and 10**precision % value.denominator) or 10000 % value.denominator:
            continue
        correct = format(Decimal(value.numerator)/value.denominator,"f")
        suffix = unit or ""
        result.append(f"按算式复算，{left.strip()} 应为 {correct}{suffix}，原答写的是 {right}{suffix}。")
        if len(result)==3:
            break
    return result
