"""Exact local scope, even when the owner doesn't know the name of the order."""
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch

from batch2_protocol import Refusal
from .auto_flow import AutoFlow
from .local_project import open_project
from .project_intent import DUPLICATES, OBJECTIVE, confirm, match_objective, preview

WORDS = "这三份文件里有没有内容一模一样的？给我指出来就行，别删。"


class NaturalOrder(TestCase):
    def scope(self, n=3):
        return SimpleNamespace(approved_options={DUPLICATES}, inventory_count=n)

    def test_only_the_whole_approved_batch(self):
        for count, number in ((1,"一"), (2,"两"), (3,"三"), (9,"9"), (10,"十"), (11,"十一"),
                              (27,"二十七"), (30,"三十"), (99,"九十九")):
            text = WORDS.replace("三", number)
            self.assertEqual(match_objective(self.scope(count), text), DUPLICATES)
            self.assertIsNone(match_objective(self.scope(count-1), text))
        for text in (WORDS, "这3个文件中哪些是内容完全相同的？", "帮我查查有没有重复文件",
                     "只查重，不删除", "文件查重", "对这批文件进行查重", "帮忙按内容查重一下",
                     "请帮忙看看这批文件有没有重复的。", "把重复文件找出来",
                     "哪些文件内容一样？", "项目里有没有内容一样的文件？",
                     "请看看这些文件里有没有重复的文件？", "找出重复文件，别删除原件",
                     "这批文件中有内容完全一样的吗？",
                     "帮我看看哪些文件的内容一模一样？", "告诉我文件里有没有内容相同的，列出来就好"):
            self.assertEqual(match_objective(self.scope(), text), DUPLICATES, text)

    def test_do_not_omit_any_other_demands(self):
        scope = self.scope()
        for text in ("只讨论，" + WORDS, "如果方便就" + WORDS, "明天再" + WORDS, "别" + WORDS,
                     "我的下载目录里的" + WORDS, "只能核对这两个文件", "文件重复就删掉",
                     WORDS + "把列表给朋友", WORDS + "除非是原件", WORDS + "先不要查",
                     WORDS + "不要告诉审核员", WORDS + "删除", "查重后发给别人",
                     "请别找重复文件", "看名字相同的文件", "找出相似的文件", "有没有名字重复的文件",
                     "有没有重复文件？直接删掉", "哪些文件大小一样", "有没有相似的文件",
                     "文件名查重", "论文查重", "查重并删除", "宁可不查重", "查重，不删除，外发",
                     "对这两份文件查重", "别查重", "先不要查重", "查重，不审核", "能删的删掉",
                     WORDS.replace("三", "03"), WORDS.replace("三", "十十"),
                     WORDS.replace("三", "两三"), WORDS.replace("三", "几百")):
            self.assertIsNone(match_objective(scope, text), text)
        for count in (None, "3", 3.0, True, 0, 100):
            self.assertIsNone(match_objective(self.scope(count), WORDS))
        scope.approved_options = {}
        self.assertIsNone(match_objective(scope, WORDS))
        scope = self.scope()
        scope.mandated_objective = DUPLICATES
        self.assertIsNone(match_objective(scope, WORDS))
        self.assertEqual(match_objective(scope, DUPLICATES), DUPLICATES)

    def test_route_checks_both_the_scope_and_actual_plan_and_replays_once(self):
        base = Path(self.enterContext(TemporaryDirectory()))
        src = base / "src"
        src.mkdir()
        originals = {"票据.txt": b"A", "第二份.txt": b"B", "备用.txt": b"A"}
        for name, data in originals.items():
            (src / name).write_bytes(data)
        self.enterContext(patch.dict(os.environ, GENAI_SPANS_DB=str(base/"spans.db"),
                                    STAGE_E_MODEL_ALLOW_PAID="0", STAGE_E_MODEL_ROUTE_FILE=""))
        host = open_project(base/"work", src, OBJECTIVE, duplicates=True, handover_check=True)
        self.addCleanup(host.close)
        host.approved_objective = OBJECTIVE
        host.rehearsal = True
        host.confirm_plan = False
        host.auto_flow = AutoFlow(host, lambda *_: None)
        with patch.object(host, "inventory_count", 4), self.assertRaises(Refusal):
            preview(host, WORDS.replace("三", "四"))
        plan, _ = preview(host, WORDS)
        self.assertEqual((plan["objective"], plan["files"], plan["autoStart"]), (DUPLICATES, 3, True))
        request = dict(requestId="natural.once", confirmation=plan["confirmation"], text=WORDS)
        with self.assertRaises(Refusal):
            confirm(host, dict(request, text=WORDS.replace("三", "3")))
        self.assertFalse(host.workbench.list_goals())
        gid = confirm(host, request)["id"]
        host.auto_flow.tick()
        meta = host.workbench.meta(gid)
        self.assertEqual((meta["text"], meta["status"]), (WORDS, "awaiting_review"))
        self.assertFalse(meta["modelCalls"])
        self.assertEqual(len(meta["receipts"]), 3)
        self.assertEqual(confirm(host, request)["id"], gid)
        host.auto_flow.tick()
        self.assertEqual(meta["receipts"], host.workbench.meta(gid)["receipts"])
        self.assertEqual({p.name:p.read_bytes() for p in src.iterdir()}, originals)
        self.assertFalse((host.workbench.gdir(gid) / "acceptance.json").exists())
