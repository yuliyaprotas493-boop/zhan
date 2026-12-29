"""Run with python3 -IB check.py [repository]. No app imports or services."""
import ast
import re
import subprocess
import sys
import unicodedata


def candidate(file, names):
    path = "backend/stage_e/" + file + ".py"
    lines = subprocess.check_output([
        "git", "-C", sys.argv[1] if len(sys.argv) > 1 else "/opt/zhan-history/site-11",
        "diff", "--no-color", "-U2000", "8c979723..1f52f537", "--", path
    ], text=True).split("\n")
    start = next(i for i, line in enumerate(lines) if line.startswith("@@ -1,"))
    source = "\n".join(line[1:] for line in lines[start+1:] if line.startswith((" ", "+")))
    nodes = ast.parse(source).body
    selected = [n for n in nodes if (
        isinstance(n, (ast.FunctionDef, ast.ClassDef)) and n.name in names
        or isinstance(n, ast.Assign) and getattr(n.targets[0], "id", None) in names)]
    assert len(selected) == len(names)
    scope = dict(re=re, unicodedata=unicodedata, normalize=unicodedata.normalize)
    exec(compile(ast.Module(body=selected, type_ignores=[]), path, "exec"), scope)
    return scope


rules = candidate("text_scope", {"_need", "NotApplicable", "EXAMPLE", "_QUOTED", "_REQUEST",
                                "parse_rule", "is_rule", "wording"})
privacy = candidate("deliberations", {"_norm", "_PRIVATE", "_private_request"})["_private_request"]
before, after = "只做规定文字的统一替换时", "想把几个文件里的同一段文字全部换成另一段时"
for left, right in ((before, after), ("文  章", "文  字"), ("🔎" * 96, "查找")):
    rule = rules["wording"](dict(before=left, after=right))
    assert rules["parse_rule"](rule) == (left, right)
    assert not privacy(dict(kind="revise", text=rule))
print("3 literal pairs round-tripped")
for text in ("帮我把安装说明里拗口的叫法换掉，其他内容不动。", "把“旧称”改成“新称”，但只改第一行"):
    assert not rules["is_rule"](text)
print("2 free-text instructions were not inferred as rules")
for pair in (dict(before="旧", after="新", exceptLine=1), dict(before="旧", after="新”但只改一处"),
             dict(before="旧", after="新\n词"), dict(before="旧", after="新" * 97)):
    try:
        rules["wording"](pair)
    except rules["NotApplicable"]:
        continue
    raise AssertionError("unexpected acceptance")
print("4 malformed pairs rejected")
for term in ("请保密", "隐藏预览", "保密"):
    rule = rules["wording"](dict(before="旧称", after=term))
    print(term, "as free text / quoted literal", privacy(dict(kind="create", text=term)),
          privacy(dict(kind="create", text=rule)))
