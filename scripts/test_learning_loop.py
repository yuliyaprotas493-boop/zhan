#!/usr/bin/env python3
"""learning_loop.py 隔离测试：python3 scripts/test_learning_loop.py

全在临时目录跑（--store/--repo-root 指向隔离区），不碰生产候选区与记忆。
覆盖：去重/自审拒/未审拒回填/驳回留理由/幂等/超限归档/回归新失败拦截/扫描草稿。
"""
import hashlib
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parent / "learning_loop.py"


class LearningLoopTest(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.TemporaryDirectory()
        self.root = Path(self.td.name)
        self.store = self.root / "store"
        (self.root / "evidence.md").write_text("证据\n", encoding="utf-8")

    def tearDown(self):
        self.td.cleanup()

    def run_cli(self, *argv):
        p = subprocess.run(
            [sys.executable, str(SCRIPT), "--store", str(self.store),
             "--repo-root", str(self.root), *argv],
            capture_output=True, text=True)
        return p.returncode, p.stdout, p.stderr

    def propose(self, **kw):
        d = {"trigger": "虚报入册", "fact": "无证据报完成", "lesson": "先核证据再报",
             "target": "专业记忆:MEMORY.md", "scope": "全部交付",
             "expiry": "闸门程序化后复审", "author": "gongbu",
             "evidence": ["evidence.md"]}
        d.update(kw)
        code, out, err = self.run_cli("propose", "--data", json.dumps(d, ensure_ascii=False))
        return code, (json.loads(out) if out.strip() else {}), err

    def candidates(self):
        path = self.store / "candidates.jsonl"
        return [json.loads(l) for l in path.read_text(encoding="utf-8").splitlines() if l.strip()]

    def approve(self, cid, reviewer="xingbu"):
        code, _, err = self.run_cli("review", "--id", cid, "--reviewer",
                                    reviewer, "--decision", "pass",
                                    "--reason", "证据成立")
        self.assertEqual(code, 0, err)

    def eval_rows(self):
        path = self.store / "eval_cases.jsonl"
        return [json.loads(l) for l in path.read_text(encoding="utf-8")
                .splitlines() if l.strip()]

    def test_propose_dedup_and_validation(self):
        code, out, _ = self.propose()
        self.assertEqual(code, 0)
        self.assertEqual(out["status"], "pending_review")
        code, out2, _ = self.propose()
        self.assertEqual(code, 0)
        self.assertTrue(out2["duplicate"])
        self.assertEqual(len(self.candidates()), 1)
        code, _, err = self.propose(trigger="不存在的触发", fact="x")
        self.assertEqual(code, 1)
        self.assertIn("枚举", err)
        code, _, err = self.propose(evidence=["missing.md"], fact="y")
        self.assertEqual(code, 1)
        self.assertIn("不存在", err)
        code, _, _ = self.propose(lesson="", fact="z")
        self.assertEqual(code, 1)

    def test_review_apply_gates_and_idempotent(self):
        _, out, _ = self.propose()
        cid = out["id"]
        code, _, err = self.run_cli("apply", "--id", cid)
        self.assertEqual(code, 1, "未审不得回填")
        self.assertFalse((self.root / "MEMORY.md").exists())
        code, _, err = self.run_cli("review", "--id", cid, "--reviewer", "gongbu",
                                    "--decision", "pass", "--reason", "自审")
        self.assertEqual(code, 1, "自审须拒")
        code, _, _ = self.run_cli("review", "--id", cid, "--reviewer", "xingbu",
                                  "--decision", "pass", "--reason", "证据成立")
        self.assertEqual(code, 0)
        code, _, _ = self.run_cli("apply", "--id", cid)
        self.assertEqual(code, 0)
        mem = (self.root / "MEMORY.md").read_text(encoding="utf-8")
        for needle in ("先核证据再报", "适用范围", "失效条件", f"learning-candidate:{cid}"):
            self.assertIn(needle, mem)
        code, out, _ = self.run_cli("apply", "--id", cid)
        self.assertEqual(code, 0)
        self.assertTrue(json.loads(out)["idempotent"])
        self.assertEqual(
            (self.root / "MEMORY.md").read_text(encoding="utf-8")
            .count(f"learning-candidate:{cid}"), 1)

    def test_reject_keeps_reason_and_blocks_apply(self):
        _, out, _ = self.propose(fact="另一事实", lesson="另一教训")
        cid = out["id"]
        code, _, _ = self.run_cli("review", "--id", cid, "--reviewer", "xingbu",
                                  "--decision", "reject", "--reason", "")
        self.assertEqual(code, 1, "驳回无理由须拒")
        code, _, _ = self.run_cli("review", "--id", cid, "--reviewer", "xingbu",
                                  "--decision", "reject", "--reason", "证据不足")
        self.assertEqual(code, 0)
        rec = [r for r in self.candidates() if r["id"] == cid][0]
        self.assertEqual(rec["status"], "rejected")
        self.assertEqual(rec["review"]["reason"], "证据不足")
        code, _, _ = self.run_cli("apply", "--id", cid)
        self.assertEqual(code, 1, "驳回不得回填")

    def test_over_limit_archives_not_deletes(self):
        big = self.root / "BIG.md"
        lines = ["# 记忆"] + [f"填充{i}" for i in range(196)] + [
            "## 学习条目 2026-01-01 [cand-old]", "- 教训：旧教训保留",
            "<!-- learning-candidate:cand-old fingerprint:x -->", ""]
        big.write_text("\n".join(lines), encoding="utf-8")
        _, out, _ = self.propose(fact="超限事实", lesson="归档不删",
                                 target="专业记忆:BIG.md")
        cid = out["id"]
        self.run_cli("review", "--id", cid, "--reviewer", "xingbu",
                     "--decision", "pass", "--reason", "成立")
        code, out, _ = self.run_cli("apply", "--id", cid)
        self.assertEqual(code, 0)
        text = big.read_text(encoding="utf-8")
        self.assertLessEqual(len(text.splitlines()), 200)
        self.assertIn("归档不删", text)
        self.assertIn("learning-archive", text)
        archive = (self.root / "BIG.md.archive.md").read_text(encoding="utf-8")
        self.assertIn("旧教训保留", archive)

    def test_eval_baseline_new_failure_blocks(self):
        (self.root / "doc.md").write_text("关键词甲\n", encoding="utf-8")
        (self.root / "state.json").write_text('{"a": {"b": 3}}', encoding="utf-8")
        for argv in [
            ("eval-add", "--scenario", "含甲", "--expected", "含甲",
             "--check-type", "file_contains", "--target-file", "doc.md",
             "--pattern", "关键词甲", "--source-event", "虚报X"),
            ("eval-add", "--scenario", "不含乙", "--expected", "不含乙",
             "--check-type", "file_not_contains", "--target-file", "doc.md",
             "--pattern", "关键词乙", "--source-event", "封驳Y"),
            ("eval-add", "--scenario", "b=3", "--expected", "b 为 3",
             "--check-type", "json_field_equals", "--target-file", "state.json",
             "--json-path", "a.b", "--json-value", "3", "--source-event", "故障Z"),
        ]:
            code, _, err = self.run_cli(*argv)
            self.assertEqual(code, 0, err)
        code, out, _ = self.run_cli("eval-run", "--write-baseline",
                                    "--baseline-reviewer", "xingbu",
                                    "--baseline-reason", "首批基线审过")
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(out)["passed"], 3)
        (self.root / "doc.md").write_text("没了\n", encoding="utf-8")
        code, out, _ = self.run_cli("eval-run")
        self.assertEqual(code, 1, "新失败须 exit 1 拦下")
        self.assertEqual(len(json.loads(out)["new_failures"]), 1)
        cases = (self.store / "eval_cases.jsonl").read_text(encoding="utf-8").splitlines()
        self.assertEqual(len([c for c in cases if c.strip()]), 3, "不许删用例凑绿")

    def test_path_traversal_and_seat_aliases(self):
        _, out, _ = self.propose()
        cid = out["id"]
        for who in ("gongbu", "工部", "gongbu-1", "工部一", "nobody-xyz",
                    "learning-scan"):
            code, _, _ = self.run_cli("review", "--id", cid, "--reviewer", who,
                                      "--decision", "pass", "--reason", "x")
            self.assertEqual(code, 1, f"审查席 {who} 须拒")
        code, _, err = self.propose(author="nobody-xyz", fact="杜撰")
        self.assertEqual(code, 1)
        self.assertIn("登记席位", err)
        self.approve(cid, reviewer="刑部")
        outside = self.root.parent / f"{self.root.name}-outside.py"
        outside.write_text("\n".join(f"code{i}" for i in range(250)) + "\n",
                           encoding="utf-8")
        digest = hashlib.sha256(outside.read_bytes()).hexdigest()
        (self.root / "code.py").write_text("x=1\n", encoding="utf-8")
        targets = [str(outside), f"../escape-{self.root.name}.md", "code.py"]
        try:
            (self.root / "link.md").symlink_to(outside)
            targets.append("link.md")
        except OSError:
            pass
        for t in targets:
            code, _, _ = self.run_cli("apply", "--id", cid, "--memory", t)
            self.assertEqual(code, 1, f"apply 目标 {t} 须拒")
        self.assertEqual(hashlib.sha256(outside.read_bytes()).hexdigest(),
                         digest)
        self.assertFalse(Path(str(outside) + ".archive.md").exists())
        self.assertFalse((self.root.parent
                          / f"escape-{self.root.name}.md").exists())
        outside.unlink(missing_ok=True)
        code, _, _ = self.run_cli(
            "eval-add", "--scenario", "仓外", "--expected", "x",
            "--check-type", "file_contains", "--target-file", "/etc/hostname",
            "--pattern", "x", "--source-event", "封驳")
        self.assertEqual(code, 1, "eval 仓外目标须拒")
        # 证据路径变体去重 + --at 限隔离
        for ev in ("./evidence.md", str(self.root / "evidence.md")):
            _, out2, _ = self.propose(evidence=[ev])
            self.assertTrue(out2["duplicate"], ev)
        p = subprocess.run(
            [sys.executable, str(SCRIPT), "--repo-root", str(self.root),
             "propose", "--data", json.dumps(
                 {"trigger": "虚报入册", "fact": "倒签", "lesson": "x",
                  "target": "专业记忆:MEMORY.md", "scope": "s",
                  "expiry": "e", "author": "gongbu",
                  "evidence": ["evidence.md"]}, ensure_ascii=False),
             "--at", "2000-01-01T00:00:00+08:00"],
            capture_output=True, text=True)
        self.assertEqual(p.returncode, 1)
        self.assertIn("隔离", p.stderr)

    def test_apply_bind_target_archive_marker_and_tail(self):
        _, out, _ = self.propose()
        cid = out["id"]
        self.approve(cid)
        self.assertEqual(self.run_cli("apply", "--id", cid)[0], 0)
        code, _, err = self.run_cli("apply", "--id", cid, "--memory",
                                    "OTHER.md")
        self.assertEqual(code, 1)
        self.assertIn("绑定目标", err)
        self.assertFalse((self.root / "OTHER.md").exists())
        # 标记移入归档后重 apply 不回活跃区
        mem = self.root / "MEMORY.md"
        kept = [l for l in mem.read_text(encoding="utf-8").splitlines()
                if cid not in l and "先核证据再报" not in l]
        mem.write_text("\n".join(kept) + "\n", encoding="utf-8")
        (self.root / "MEMORY.md.archive.md").write_text(
            f"# 归档\n\n<!-- learning-candidate:{cid} fingerprint:x -->\n",
            encoding="utf-8")
        code, out, _ = self.run_cli("apply", "--id", cid)
        self.assertEqual(code, 0)
        self.assertTrue(json.loads(out)["archived"])
        self.assertNotIn(cid, mem.read_text(encoding="utf-8"))
        # 归档块尾界：块后人工笔记保留
        big = self.root / "BIG.md"
        big.write_text("\n".join(
            ["# 记忆"] + [f"填充{i}" for i in range(190)] + [
                "## 学习条目 2026-01-01 [cand-old]", "- 教训：旧教训保留",
                "<!-- learning-candidate:cand-old fingerprint:x -->", "",
                "人工笔记保留"]) + "\n", encoding="utf-8")
        _, out, _ = self.propose(fact="超限", lesson="归档不删",
                                 target="专业记忆:BIG.md")
        self.approve(out["id"])
        self.assertEqual(self.run_cli("apply", "--id", out["id"])[0], 0)
        text = big.read_text(encoding="utf-8")
        self.assertIn("人工笔记保留", text)
        self.assertIn("旧教训保留",
                      (self.root / "BIG.md.archive.md")
                      .read_text(encoding="utf-8"))

    def test_baseline_absorb_delete_tamper_bad(self):
        (self.root / "doc.md").write_text("含关键词甲\n", encoding="utf-8")
        (self.root / "doc2.md").write_text("a  b\n", encoding="utf-8")
        for argv in [
            ("eval-add", "--scenario", "含甲", "--expected", "含甲",
             "--check-type", "file_contains", "--target-file", "doc.md",
             "--pattern", "关键词甲", "--source-event", "虚报X",
             "--author", "gongbu-1"),
            ("eval-add", "--scenario", "双空格", "--expected", "双空格",
             "--check-type", "file_contains", "--target-file", "doc2.md",
             "--pattern", "a  b", "--source-event", "封驳W",
             "--author", "gongbu-1"),
        ]:
            self.assertEqual(self.run_cli(*argv)[0], 0)
        self.assertIn(["a  b"], [r["patterns"] for r in self.eval_rows()])
        code, _, _ = self.run_cli("eval-run", "--write-baseline")
        self.assertEqual(code, 1, "无审查信息写基线须拒")
        code, _, _ = self.run_cli("eval-run", "--write-baseline",
                                  "--baseline-reviewer", "gongbu-2",
                                  "--baseline-reason", "同部门自审")
        self.assertEqual(code, 0, "gongbu-2 与作者 gongbu-1 不同席可审")
        (self.root / "doc.md").write_text("没了\n", encoding="utf-8")
        code, out, _ = self.run_cli("eval-run")
        self.assertEqual(code, 1)
        failing = json.loads(out)["new_failures"]
        self.assertEqual(len(failing), 1)
        code, out, err = self.run_cli(
            "eval-run", "--write-baseline", "--baseline-reviewer", "刑部",
            "--baseline-reason", "吸收已知失败")
        self.assertEqual(code, 1, "吸收当次仍报新失败")
        baseline = json.loads((self.store / "eval_baseline.json")
                              .read_text(encoding="utf-8"))
        self.assertEqual(baseline["reviewer_seat"], "xingbu")
        self.assertEqual(baseline["reason"], "吸收已知失败")
        self.assertEqual(baseline["absorbed_failures"], failing)
        self.assertIn(failing[0], err)
        code, out, _ = self.run_cli("eval-run")
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(out)["known_failures"], failing)
        (self.root / "doc.md").write_text("含关键词甲\n", encoding="utf-8")
        cases_path = self.store / "eval_cases.jsonl"
        saved = cases_path.read_text(encoding="utf-8")
        rows = self.eval_rows()
        cases_path.write_text(
            "".join(json.dumps(r, ensure_ascii=False) + "\n"
                    for r in rows[1:]), encoding="utf-8")
        code, out, _ = self.run_cli("eval-run")
        self.assertEqual(code, 1, "删用例须判新失败")
        self.assertEqual(json.loads(out)["deleted_cases"], [rows[0]["id"]])
        cases_path.write_text(saved, encoding="utf-8")
        rows = self.eval_rows()
        rows[0]["patterns"] = ["关键词"]
        rows[0]["pattern"] = "关键词"
        cases_path.write_text(
            "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows),
            encoding="utf-8")
        code, _, err = self.run_cli("eval-run")
        self.assertEqual(code, 1)
        self.assertIn("指纹不符", err)
        cases_path.write_text(saved, encoding="utf-8")
        baseline_path = self.store / "eval_baseline.json"
        saved_base = baseline_path.read_text(encoding="utf-8")
        baseline_path.write_text("{坏", encoding="utf-8")
        code, _, err = self.run_cli("eval-run")
        self.assertEqual(code, 1)
        self.assertIn("eval_baseline.json", err)
        self.assertNotIn("Traceback", err)
        baseline_path.write_text(saved_base, encoding="utf-8")

    def test_eval_run_empty_set_names_deleted_baseline_id(self):
        # 无基线空集：报空集未建，不点名
        code, _, err = self.run_cli("eval-run")
        self.assertEqual(code, 1)
        self.assertIn("评测集为空（未建）", err)
        # 单条用例写基线后手工删空：先读基线按 deleted_cases 点名被删 id
        (self.root / "doc.md").write_text("含关键词甲\n", encoding="utf-8")
        self.assertEqual(self.run_cli(
            "eval-add", "--scenario", "含甲", "--expected", "含甲",
            "--check-type", "file_contains", "--target-file", "doc.md",
            "--pattern", "关键词甲", "--source-event", "虚报X",
            "--author", "gongbu-1")[0], 0)
        deleted_id = self.eval_rows()[0]["id"]
        self.assertEqual(self.run_cli(
            "eval-run", "--write-baseline", "--baseline-reviewer", "xingbu",
            "--baseline-reason", "单条基线审过")[0], 0)
        (self.store / "eval_cases.jsonl").write_text("", encoding="utf-8")
        code, out, err = self.run_cli("eval-run")
        self.assertEqual(code, 1, "删至空集须 exit 1 拦下")
        doc = json.loads(out)
        self.assertEqual(doc["deleted_cases"], [deleted_id])
        self.assertEqual(doc["new_failures"], [deleted_id])
        self.assertIn(deleted_id, err)
        self.assertNotIn("评测集为空（未建）", err)

    def test_eval_import_seed_and_real_seed(self):
        (self.root / "doc.md").write_text("含关键词甲\n", encoding="utf-8")
        (self.root / "state.json").write_text('{"a": {"b": 3}}',
                                             encoding="utf-8")
        seed = {"schema": "console-learning-evals/v1", "cases": [
            {"id": "LEARN-T1", "场景": "含甲", "期望行为": "全含",
             "判定类型": "file_contains", "来源事件": "封驳T1",
             "判定参数": {"path": "doc.md", "contains": ["关键词甲", "含"]}},
            {"id": "LEARN-T2", "场景": "混合", "期望行为": "含甲不含乙",
             "判定类型": "file_contains", "来源事件": "封驳T2",
             "判定参数": {"path": "doc.md", "contains": ["关键词甲"],
                          "not_contains": ["关键词乙"]}},
            {"id": "LEARN-T3", "场景": "b=3", "期望行为": "b 为 3",
             "判定类型": "json_field_equals", "来源事件": "故障T3",
             "判定参数": {"path": "state.json", "field": "a.b",
                          "equals": 3}},
        ]}
        (self.root / "seed.json").write_text(
            json.dumps(seed, ensure_ascii=False), encoding="utf-8")
        code, out, err = self.run_cli("eval-import", "--file", "seed.json")
        self.assertEqual(code, 0, err)
        report = json.loads(out)
        self.assertEqual((report["seed_cases"], report["expanded_cases"],
                          report["imported_count"]), (3, 4, 4))
        code, out, _ = self.run_cli("eval-import", "--file", "seed.json")
        self.assertEqual(json.loads(out)["duplicate_count"], 4)
        code, out, _ = self.run_cli("eval-run")
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(out)["passed"], 4)
        # 真种子隔离导入（store 隔离、仓库根为真仓库）：15 条全过
        # （含 LEARN-014 refill 侧 batch_gate、LEARN-015 claim 侧未知拒绝锚点，2026-12-20 新增）
        real_root = SCRIPT.parent.parent
        real_store = self.root / "real-store"
        def real_cli(*argv):
            p = subprocess.run(
                [sys.executable, str(SCRIPT), "--store", str(real_store),
                 "--repo-root", str(real_root), *argv],
                capture_output=True, text=True)
            return p.returncode, p.stdout, p.stderr
        code, out, err = real_cli(
            "eval-import", "--file",
            "backend/examples/learning-evals.example.json")
        self.assertEqual(code, 0, err)
        report = json.loads(out)
        self.assertEqual(report["seed_cases"], 15)
        self.assertEqual(report["imported_count"], 15)
        self.assertGreaterEqual(report["patterns_total"], 13)
        code, out, err = real_cli("eval-run")
        self.assertEqual(code, 0, err + out)
        self.assertEqual(json.loads(out)["passed"], 15)

    def test_concurrent_dual_store_apply_same_memory(self):
        cids = []
        stores = []
        for i, author in enumerate(("gongbu-1", "bingbu-1")):
            store = self.root / f"store{i}"
            stores.append(store)
            d = {"trigger": "虚报入册", "fact": f"事实{i}",
                 "lesson": f"教训{i}", "target": "专业记忆:MEMORY.md",
                 "scope": "全部交付", "expiry": "复审", "author": author,
                 "evidence": ["evidence.md"]}
            for argv in (("propose", "--data",
                          json.dumps(d, ensure_ascii=False)),):
                p = subprocess.run(
                    [sys.executable, str(SCRIPT), "--store", str(store),
                     "--repo-root", str(self.root), *argv],
                    capture_output=True, text=True)
                self.assertEqual(p.returncode, 0, p.stderr)
                cid = json.loads(p.stdout)["id"]
            cids.append(cid)
            p = subprocess.run(
                [sys.executable, str(SCRIPT), "--store", str(store),
                 "--repo-root", str(self.root), "review", "--id", cid,
                 "--reviewer", "xingbu", "--decision", "pass",
                 "--reason", "成立"], capture_output=True, text=True)
            self.assertEqual(p.returncode, 0, p.stderr)
        procs = [subprocess.Popen(
            [sys.executable, str(SCRIPT), "--store", str(store),
             "--repo-root", str(self.root), "apply", "--id", cid],
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
            for store, cid in zip(stores, cids)]
        for p in procs:
            _out, err = p.communicate(timeout=60)
            self.assertEqual(p.returncode, 0, err)
        mem = (self.root / "MEMORY.md").read_text(encoding="utf-8")
        for cid in cids:
            self.assertIn(f"learning-candidate:{cid}", mem)


    def test_scan_drafts_pending_only(self):
        (self.root / "docs").mkdir()
        (self.root / "docs" / "虚报册.md").write_text(
            "# 虚报册\n\n## 册子\n\n- 2026-12-19 [工部] 示例条目，闭环。\n",
            encoding="utf-8")
        rc = self.root / "receipts"
        rc.mkdir()
        (rc / "v.json").write_text(json.dumps(
            {"kind": "gate_violation", "task_id": "T", "errors": ["缺审查"]},
            ensure_ascii=False), encoding="utf-8")
        code, out, err = self.run_cli("scan", "--false-report", "docs/虚报册.md",
                                      "--receipts", "receipts")
        self.assertEqual(code, 0, err)
        self.assertEqual(len(json.loads(out)["created_pending"]), 2)
        self.assertTrue(all(r["status"] == "pending_review" for r in self.candidates()))
        self.assertFalse((self.root / "MEMORY.md").exists(), "scan 不得落盘记忆")
        code, out, _ = self.run_cli("scan", "--false-report", "docs/虚报册.md",
                                    "--receipts", "receipts")
        self.assertEqual(len(json.loads(out)["created_pending"]), 0, "重扫去重")

    def test_routine_unreviewed_not_applied_and_eval_failure(self):
        _, out, _ = self.propose(fact="未审事实", lesson="未审不得回填")
        pending_id = out["id"]
        _, out, _ = self.propose(fact="已审事实", lesson="已审例程回填")
        approved_id = out["id"]
        self.approve(approved_id)
        (self.root / "doc.md").write_text("关键词甲\n", encoding="utf-8")
        self.assertEqual(self.run_cli(
            "eval-add", "--scenario", "含甲", "--expected", "含甲",
            "--check-type", "file_contains", "--target-file", "doc.md",
            "--pattern", "关键词甲", "--source-event", "封驳R",
            "--author", "libu-li")[0], 0)
        code, out, err = self.run_cli("routine", "--seat", "gongbu-1")
        self.assertEqual(code, 1, "非吏部席不得代跑例程")
        code, out, err = self.run_cli("routine", "--caller", "test")
        self.assertEqual(code, 0, err)
        rout = json.loads(out)
        self.assertEqual([a["id"] for a in rout["applied_now"]],
                         [approved_id])
        self.assertIn(pending_id,
                      [p["id"] for p in rout["pending_review"]])
        mem = (self.root / "MEMORY.md").read_text(encoding="utf-8")
        self.assertIn("已审例程回填", mem)
        self.assertNotIn("未审不得回填", mem)
        self.assertIn("待他席审查吸收", rout["baseline_status"],
                      "无基线须明标待审，例程不自批")
        self.assertFalse((self.store / "eval_baseline.json").exists(),
                         "routine 永不自动写基线")
        # 基线由他席写后改坏锚点：routine 全跑新失败 exit 1
        self.assertEqual(self.run_cli(
            "eval-run", "--write-baseline", "--baseline-reviewer", "xingbu",
            "--baseline-reason", "基线审过")[0], 0)
        (self.root / "doc.md").write_text("没了\n", encoding="utf-8")
        code, out, _ = self.run_cli("routine", "--caller", "test")
        self.assertEqual(code, 1, "基线新失败 routine 须 exit 1")
        self.assertTrue(json.loads(out)["eval"]["new_failures"])

    def test_execution_trigger_idempotent_failure_and_switch(self):
        sys.path.insert(0, str(SCRIPT.parent))
        import execution_loop as el
        import execution_loop_completion_hooks as hooks
        from datetime import datetime, timedelta, timezone
        from shutil import copyfile
        from unittest.mock import patch

        # 自动触发只传 --store，扫描根取自脚本位置。用临时源码和一条合成记录隔离默认输入。
        scripts = self.root / "scripts"
        scripts.mkdir()
        for name in ("learning_loop.py", "seat_bindings.py", "seat_payload.py"):
            copyfile(SCRIPT.parent / name, scripts / name)
        (self.root / "docs").mkdir()
        (self.root / "docs/虚报册.md").write_text(
            "## 册子\n- 隔离示例：缺少验证日志\n", encoding="utf-8")
        self.enterContext(patch.object(hooks, "HERE", scripts))
        self.enterContext(patch.object(hooks, "REPO", self.root))

        now = datetime.now(timezone.utc).astimezone()
        ledger = self.root / "commitments.json"
        store = self.root / "learn-store"
        evidence = self.root / "evidence.md"

        def seed(cid):
            el.add_item(ledger, {
                "id": cid, "目标": "接线自测", "授权来源": "自测",
                "根目标及版本": "v1", "范围/保留项": "隔离",
                "预算": "订阅内", "验收": "过", "负责席": "工部",
                "审查席": "刑部", "状态": "待派", "下一动作": "审",
                "巡检时间": el.fmt_time(now + timedelta(hours=1)),
                "证据路径": str(evidence)}, now)
            def to_review(doc):
                item = el.find_item(doc, cid)
                item["状态"] = "待审"
                item["曾在跑"] = True
                return item
            el.mutate_ledger(ledger, to_review)
            receipt = self.root / f"receipt-{cid}.json"
            receipt.write_text(json.dumps(
                {"schema": "console-receipt/v1", "result": "通过",
                 "task_id": cid, "seat": "xingbu"}, ensure_ascii=False),
                encoding="utf-8")
            return receipt

        # 触发：迁完成自动 scan 只产 pending 草稿，来源带任务 id
        r1 = seed("T-LEARN-1")
        item = el.update_status(ledger, "T-LEARN-1", "完成", now,
                                review_receipt=str(r1),
                                learning_store=str(store))
        self.assertEqual(item["状态"], "完成")
        self.assertTrue(item["learning_scan"]["ok"], item["learning_scan"])
        cands = [json.loads(l) for l in
                 (store / "candidates.jsonl").read_text(
                     encoding="utf-8").splitlines() if l.strip()]
        self.assertTrue(cands)
        self.assertEqual([c["fact"] for c in cands], ["虚报册条目：隔离示例：缺少验证日志"])
        self.assertTrue(all(c["status"] == "pending_review" for c in cands))
        self.assertTrue(any("trigger:execution:T-LEARN-1→完成"
                            in c.get("source", "") for c in cands))
        self.assertTrue((store / "learning-triggers.jsonl").is_file())
        # 幂等：再迁一件完成，重复触发不重复候选
        r2 = seed("T-LEARN-2")
        item = el.update_status(ledger, "T-LEARN-2", "完成", now,
                                review_receipt=str(r2),
                                learning_store=str(store))
        self.assertEqual(item["learning_scan"]["created_pending"], [])
        self.assertEqual(len([l for l in (store / "candidates.jsonl")
                              .read_text(encoding="utf-8").splitlines()
                              if l.strip()]), len(cands))
        # 失败不阻断：store 指文件 scan 必失败，迁移仍完成+报警留痕
        bad_store = self.root / "bad-store"
        bad_store.write_text("不是目录\n", encoding="utf-8")
        r3 = seed("T-LEARN-3")
        item = el.update_status(ledger, "T-LEARN-3", "完成", now,
                                review_receipt=str(r3),
                                learning_store=str(bad_store))
        self.assertEqual(item["状态"], "完成", "scan 失败不得阻断迁移")
        self.assertFalse(item["learning_scan"]["ok"])
        alarm = Path(item["learning_scan"]["alarm"])
        self.assertTrue(alarm.is_file(), "失败须留痕报警")
        self.assertIn("T-LEARN-3", alarm.read_text(encoding="utf-8"))
        # 开关可关：关后不触发、不写 store
        r4 = seed("T-LEARN-4")
        off_store = self.root / "off-store"
        item = el.update_status(ledger, "T-LEARN-4", "完成", now,
                                review_receipt=str(r4),
                                learning_store=str(off_store),
                                no_learning_scan=True)
        self.assertFalse(item["learning_scan"]["triggered"])
        self.assertTrue(item["learning_scan"]["disabled"])
        self.assertFalse(off_store.exists())


if __name__ == "__main__":
    unittest.main(verbosity=2)
