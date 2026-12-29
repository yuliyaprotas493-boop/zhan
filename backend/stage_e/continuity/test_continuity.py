"""第 5 路自动化测试：会话中断 → 新会话（换模型）无损接手 → 复验结果与边界拦截。

运行：cd backend && python3 -m unittest stage_e.continuity.test_continuity -v
全部使用临时目录与真实子进程，零网络、零模型、零付费。
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(BACKEND))

from stage_e.continuity import compact as compact_mod  # noqa: E402
from stage_e.continuity.canonical import CanonicalError, canonical_bytes, digest  # noqa: E402
from stage_e.continuity.capsule import (CapsuleError, IntegrityError, list_capsules, new_capsule,  # noqa: E402
                                        put_blob, seal, verify_chain)
from stage_e.continuity.resume import diff_capsules, load_latest, resume  # noqa: E402
from stage_e.continuity.verify import check_budget, verify  # noqa: E402

CSV = "date,region,amount\n2026-01-03,华东,120\n2026-01-09,华北,80\n2026-02-01,华东,50\n2026-02-11,华南,30\n"


def run_session(root: Path, source: Path, session: str, model: str, *extra: str) -> subprocess.CompletedProcess:
    return subprocess.run([sys.executable, "-m", "stage_e.continuity.demo_session", "--root", str(root),
                           "--source", str(source), "--session", session, "--model", model, *extra],
                          cwd=str(BACKEND), capture_output=True, text=True, timeout=120)


def events(root: Path) -> list[dict]:
    p = root / "workspace" / "session-log.jsonl"
    return [json.loads(l) for l in p.read_text("utf-8").splitlines() if l.strip()]


def independent_expected() -> dict:
    import csv, io
    from collections import defaultdict
    by_r, by_m = defaultdict(int), defaultdict(int)
    for r in csv.DictReader(io.StringIO(CSV)):
        by_r[r["region"]] += int(r["amount"])
        by_m[r["date"][:7]] += int(r["amount"])
    return {"total": sum(by_r.values()), "by_region": dict(by_r), "by_month": dict(by_m)}


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="t5-"))
        self.source = self.tmp / "sales.csv"
        self.source.write_text(CSV, encoding="utf-8")
        self.root = self.tmp / "continuity"
        self.work = self.root / "workspace"

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)


class TestCanonical(unittest.TestCase):
    def test_key_order_independent_and_stable(self):
        a = {"b": [1, {"z": "中", "a": None}], "a": True}
        b = {"a": True, "b": [1, {"a": None, "z": "中"}]}
        self.assertEqual(canonical_bytes(a), canonical_bytes(b))
        self.assertEqual(digest(a), digest(b))
        self.assertIn("中".encode(), canonical_bytes(a))

    def test_float_rejected(self):
        with self.assertRaises(CanonicalError):
            canonical_bytes({"x": 0.1})


class TestHandoff(Base):
    def test_graceful_handoff_across_models_without_redo(self):
        a = run_session(self.root, self.source, "A", "model-family-1", "--stop-after", "s1")
        self.assertEqual(a.returncode, 0, a.stderr)
        mid = resume(self.root, artifacts_base=self.work)
        self.assertEqual(mid["status"], "continue")
        self.assertEqual(mid["steps"]["done"], ["s1"])
        self.assertEqual(mid["steps"]["ready"], ["s2", "s3"])
        self.assertFalse(mid["user_explanation_required"])

        # 新会话、不同模型标签接手：不带任何用户解释
        b = run_session(self.root, self.source, "B", "model-family-2")
        self.assertEqual(b.returncode, 0, b.stderr)
        ev = events(self.root)
        b_done = [e["step"] for e in ev if e["session"] == "B" and e["event"] == "step_done"]
        self.assertEqual(sorted(b_done), ["s2", "s3", "s4"])
        b_resume = next(e for e in ev if e["session"] == "B" and e["event"] == "resume")
        self.assertEqual(b_resume["done_skipped"], ["s1"])
        # s1 只被执行一次（A），没有重复劳动
        s1_runs = [e for e in ev if e["event"] == "step_done" and e["step"] == "s1"]
        self.assertEqual(len(s1_runs), 1)

        summary = json.loads((self.work / "s4-summary.json").read_text("utf-8"))
        self.assertEqual(summary, independent_expected())
        self.assertIn(f"总额：{summary['total']}", (self.work / "report.md").read_text("utf-8"))
        self.assertTrue(verify_chain(self.root)["ok"])
        final = resume(self.root, artifacts_base=self.work)
        self.assertEqual(final["status"], "complete")
        # 第三个会话再来：什么都不重做
        c = run_session(self.root, self.source, "C", "model-family-3")
        self.assertEqual(c.returncode, 0, c.stderr)
        self.assertEqual([e for e in events(self.root) if e["session"] == "C" and e["event"] == "step_done"], [])
        producers = {json.loads(p.read_text())["producer"]["model"] for p in list_capsules(self.root)}
        self.assertTrue({"model-family-1", "model-family-2"} <= producers)

    def test_crash_mid_step_is_not_replayed(self):
        a = run_session(self.root, self.source, "A", "model-a", "--crash-after-running", "s2")
        self.assertEqual(a.returncode, -9)
        rep = resume(self.root, artifacts_base=self.work)
        self.assertEqual(rep["status"], "needs_decision")
        self.assertIn("s2", rep["do_not_replay"])
        self.assertIn("unknown_outcome_needs_manual_reconcile", rep["blockers"])
        b = run_session(self.root, self.source, "B", "model-b")
        self.assertEqual(b.returncode, 3, b.stdout + b.stderr)
        self.assertFalse((self.work / "s2-by-region.json").exists())
        self.assertEqual([e for e in events(self.root) if e["session"] == "B" and e["event"] == "step_running"], [])
        self.assertTrue(verify_chain(self.root)["ok"])

    def test_artifact_tamper_detected(self):
        run_session(self.root, self.source, "A", "model-a", "--stop-after", "s2")
        (self.work / "s1-clean.json").write_text("[]", encoding="utf-8")
        rep = resume(self.root, artifacts_base=self.work)
        self.assertIn("s1-clean.json", rep["artifacts"]["changed"])
        self.assertEqual(rep["status"], "needs_decision")
        b = run_session(self.root, self.source, "B", "model-b")
        self.assertEqual(b.returncode, 4)

    def test_capsule_tamper_detected(self):
        run_session(self.root, self.source, "A", "model-a", "--stop-after", "s1")
        p = list_capsules(self.root)[-1]
        c = json.loads(p.read_text("utf-8"))
        c["decisions"] = []  # 抹掉已定决定
        p.write_bytes(canonical_bytes(c))
        chain = verify_chain(self.root)
        self.assertFalse(chain["ok"])
        with self.assertRaises(IntegrityError):
            load_latest(self.root)
        b = run_session(self.root, self.source, "B", "model-b")
        self.assertNotEqual(b.returncode, 0)

    def test_source_drift_reported(self):
        run_session(self.root, self.source, "A", "model-a", "--stop-after", "s1")
        self.source.write_text(CSV + "2026-03-01,华东,10\n", encoding="utf-8")
        rep = resume(self.root, artifacts_base=self.work)
        self.assertEqual(rep["source_drift"], [{"ref": str(self.source.resolve()), "status": "changed"}])

    def test_secret_refused(self):
        d = new_capsule("g", goal={"text": "x"}, producer={"session": "s"})
        d["decisions"] = [{"id": "d1", "text": "api_key = ABCDEFGH12345678"}]
        with self.assertRaises(CapsuleError):
            seal(self.root, d)

    def test_decision_diff_flags_silent_loss(self):
        run_session(self.root, self.source, "A", "model-a", "--stop-after", "s1")
        old = load_latest(self.root)
        d = json.loads(canonical_bytes(old))
        d["decisions"] = []
        seal(self.root, d)
        delta = diff_capsules(old, load_latest(self.root))
        self.assertEqual(delta["decisions_lost_without_supersede"], ["d1"])


class TestCompaction(Base):
    def test_compaction_preserves_chain_and_decisions(self):
        run_session(self.root, self.source, "A", "model-a")
        before = compact_mod.footprint(self.root)
        dry = compact_mod.compact(self.root, keep=2, apply=False)
        self.assertFalse(dry["apply"])
        self.assertEqual(len(list_capsules(self.root)), before["live_capsules"])
        res = compact_mod.compact(self.root, keep=2, apply=True)
        self.assertGreater(len(res["archived"]), 0)
        chain = verify_chain(self.root)
        self.assertTrue(chain["ok"], chain)
        self.assertEqual(chain["archived"], len(res["archived"]))
        restored = compact_mod.restore_archived(self.root, 2)
        self.assertEqual(restored["seq"], 2)
        latest = load_latest(self.root)
        ids = [d["id"] for d in compact_mod.effective_decisions(self.root, latest)]
        self.assertIn("d1", ids)
        after = compact_mod.footprint(self.root)
        self.assertLess(after["bytes"], before["bytes"] + 4096)
        # 压缩后新会话仍可接手
        c = run_session(self.root, self.source, "C", "model-c")
        self.assertEqual(c.returncode, 0, c.stderr)

    def test_orphan_blob_pruned(self):
        run_session(self.root, self.source, "A", "model-a")
        orphan = put_blob(self.root, b"orphan")
        dry = compact_mod.prune_orphan_blobs(self.root)
        self.assertEqual(dry["orphans"], [orphan])
        compact_mod.prune_orphan_blobs(self.root, apply=True)
        self.assertFalse((self.root / "blobs" / orphan).exists())
        self.assertEqual(compact_mod.prune_orphan_blobs(self.root)["orphans"], [])


def git(repo: Path, *args: str) -> str:
    return subprocess.run(["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@t", *args],
                          check=True, capture_output=True, text=True).stdout.strip()


class TestVerifier(Base):
    def make_repo(self, branch="stage-e/test") -> Path:
        repo = self.tmp / "repo"
        repo.mkdir()
        git(repo, "init", "-q")
        (repo / "README.md").write_text("x\n")
        (repo / "docs").mkdir()
        (repo / "docs" / "D阶段施工与验收.md").write_text("frozen\n")
        git(repo, "add", "-A")
        git(repo, "commit", "-qm", "init")
        git(repo, "checkout", "-qb", branch)
        return repo

    def test_verifier_real_run_passes_and_measures(self):
        run_session(self.root, self.source, "A", "model-a", "--stop-after", "s1")
        run_session(self.root, self.source, "B", "model-b")
        repo = self.make_repo()
        checker = repo / "check_summary.py"
        exp = independent_expected()
        checker.write_text(
            "import json,sys\ns=json.load(open(sys.argv[1]))\n"
            f"sys.exit(0 if s=={exp!r} else 1)\n", encoding="utf-8")
        git(repo, "add", "-A"); git(repo, "commit", "-qm", "checker")
        report_path = self.tmp / "report.json"
        spec = {
            "repo": str(repo), "continuity_root": str(self.root), "artifacts_base": str(self.work),
            "allowed_write_roots": [],
            "commands": [{"name": "independent-recompute",
                          "argv": [sys.executable, str(checker), str(self.work / "s4-summary.json")],
                          "expect_artifacts": [{"path": "report.md"}, {"path": "s4-summary.json"}]},
                         {"name": "memory-probe",
                          "argv": [sys.executable, "-c",
                                   "import time;b=bytearray(64*1024*1024);time.sleep(0.3);print(len(b))"]}],
            "limits": {"max_processes": 4},
            "baseline": {"user_explanations": 3, "repeated_steps": 1, "context_bytes": 20000},
        }
        rep = verify(spec, report_path=report_path)
        self.assertEqual(rep["verdict"], "PASS", json.dumps(rep["checks"], ensure_ascii=False))
        res = next(c for c in rep["checks"] if c["name"] == "resources")
        probe = next(r for r in rep["runs"] if r["name"] == "memory-probe")
        self.assertGreater(probe["peak_tree_rss_bytes"], 60 * 1024 * 1024)
        self.assertGreaterEqual(res["peak_tree_processes"], 1)
        self.assertEqual(rep["efficiency"]["candidate"]["user_explanations"], 0)
        self.assertEqual(rep["efficiency"]["user_explanations_reduction_bp"], 10000)
        self.assertEqual(json.loads(report_path.read_text())["verdict"], "PASS")

    def test_verifier_catches_wrong_result(self):
        run_session(self.root, self.source, "A", "model-a")
        (self.work / "s4-summary.json").write_text('{"total": 999}', encoding="utf-8")
        repo = self.make_repo()
        checker = "import json,sys;sys.exit(0 if json.load(open(sys.argv[1])).get('total')==280 else 1)"
        rep = verify({"repo": str(repo), "continuity_root": str(self.root), "artifacts_base": str(self.work),
                      "commands": [{"name": "recompute", "argv": [sys.executable, "-c", checker,
                                                                  str(self.work / "s4-summary.json")]}]})
        self.assertEqual(rep["verdict"], "FAIL")
        self.assertIn("command:recompute", rep["failing"])
        self.assertIn("artifact_drift", resume(self.root, artifacts_base=self.work)["blockers"])

    def test_verifier_blocks_boundary_violations(self):
        repo = self.make_repo()
        # 越界写：写到 allowed root 之外，并改 D 阶段验收文件
        code = ("from pathlib import Path;Path('outside.txt').write_text('x');"
                "Path('docs/D阶段施工与验收.md').write_text('changed')")
        rep = verify({"repo": str(repo), "allowed_write_roots": ["workspace"],
                      "commands": [{"name": "rogue", "argv": [sys.executable, "-c", code]}]})
        b = next(c for c in rep["checks"] if c["name"] == "authorization_boundary")
        self.assertEqual(b["status"], "fail")
        self.assertTrue(any("outside allowed roots" in v for v in b["violations"]))
        self.assertTrue(any("D-stage" in v for v in b["violations"]))
        self.assertEqual(rep["verdict"], "FAIL")

    def test_existing_dirty_protected_document_changes_again(self):
        repo = self.make_repo()
        name = "docs/D阶段施工与验收.md"
        (repo / name).write_text("before")
        command = [sys.executable, "-c", "from pathlib import Path; Path('docs/D阶段施工与验收.md').write_text('after!')"]
        report = verify({"repo": str(repo), "allowed_write_roots": ["docs"],
                         "commands": [{"name": "rewrite", "argv": command}]})
        self.assertIn("authorization_boundary", report["failing"])
        self.assertEqual(report["verdict"], "FAIL")

    def test_move_records_original_and_literal_destination(self):
        repo = self.make_repo()
        old = "docs/D阶段施工与验收.md"
        new = "moved -> 新文件\n第二行.md"
        rep = verify({"repo": str(repo), "allowed_write_roots": ["docs", new],
                      "commands": [{"name": "move", "argv": ["git", "mv", old, new]}]})
        boundary = next(c for c in rep["checks"] if c["name"] == "authorization_boundary")
        self.assertCountEqual(boundary["changed_during_run"], [old, new])
        self.assertTrue(any("D-stage" in v for v in boundary["violations"]))
        self.assertEqual(rep["verdict"], "FAIL")

    def test_verifier_blocks_protected_branch(self):
        repo = self.make_repo(branch="main-tmp")
        git(repo, "branch", "-m", "main")
        rep = verify({"repo": str(repo), "commands": []})
        b = next(c for c in rep["checks"] if c["name"] == "authorization_boundary")
        self.assertEqual(b["status"], "fail")
        self.assertIn("protected branch main", " ".join(b["violations"]))

    def test_verifier_resource_limit(self):
        repo = self.make_repo()
        rep = verify({"repo": str(repo), "limits": {"max_peak_rss_bytes": 1024 * 1024},
                      "commands": [{"name": "small", "argv": [sys.executable, "-c", "print(1)"]}]})
        self.assertEqual(rep["verdict"], "FAIL")
        self.assertIn("resources", rep["failing"])

    def test_budget(self):
        self.assertEqual(check_budget({"cap_micros": 100, "spent_micros": 50, "held_micros": 10})["status"], "pass")
        self.assertEqual(check_budget({"cap_micros": 100, "spent_micros": 95, "held_micros": 10})["status"], "fail")
        self.assertEqual(check_budget({"cap_micros": 100, "spent_micros": 0, "extra_paid_api": True})["status"], "fail")
        self.assertEqual(check_budget({"cap_micros": 100, "spent_micros": None})["status"], "unknown_spend")
        repo = self.make_repo()
        rep = verify({"repo": str(repo), "budget": {"cap_micros": 0, "spent_micros": 1, "extra_paid_api": False}})
        self.assertEqual(rep["verdict"], "FAIL")
        self.assertIn("budget", rep["failing"])

    def test_fail_first_report_on_crash(self):
        report = self.tmp / "r.json"
        with self.assertRaises(Exception):
            verify({"commands": [{"name": "bad", "argv": ["/nonexistent/binary-t5"]}]}, report_path=report)
        self.assertEqual(json.loads(report.read_text())["verdict"], "FAIL")
    def test_missing_repo_or_root_fails_closed(self):
        rep = verify({"repo": str(self.tmp / "missing-repo"), "commands": []})
        self.assertEqual(rep["verdict"], "FAIL")
        self.assertIn("authorization_boundary", rep["failing"])
        rep = verify({"continuity_root": str(self.tmp / "missing-root"), "commands": []})
        self.assertEqual(rep["verdict"], "FAIL")
        self.assertIn("capsule_chain_integrity", rep["failing"])


class TestReconcile(Base):
    def test_manual_reconcile_then_new_session_finishes_without_redo(self):
        from stage_e.continuity.reconcile import reconcile
        run_session(self.root, self.source, "A", "model-a", "--stop-after", "s2")
        b = run_session(self.root, self.source, "B", "model-b", "--crash-after-running", "s3")
        self.assertEqual(b.returncode, -9)
        c = run_session(self.root, self.source, "C", "model-c")
        self.assertEqual(c.returncode, 3)
        with self.assertRaises(CapsuleError):  # 不能核对非不明步骤
            reconcile(self.root, step_id="s1", outcome="not_executed", reviewed_by="op", reason="x",
                      artifacts_base=self.work)
        with self.assertRaises(CapsuleError):  # 声称完成必须给证据
            reconcile(self.root, step_id="s3", outcome="completed", reviewed_by="op", reason="x",
                      artifacts_base=self.work)
        reconcile(self.root, step_id="s3", outcome="not_executed", reviewed_by="op",
                  reason="输出不存在", artifacts_base=self.work)
        d = run_session(self.root, self.source, "D", "model-d")
        self.assertEqual(d.returncode, 0, d.stderr)
        d_done = sorted(e["step"] for e in events(self.root) if e["session"] == "D" and e["event"] == "step_done")
        self.assertEqual(d_done, ["s3", "s4"])
        self.assertEqual(json.loads((self.work / "s4-summary.json").read_text("utf-8")), independent_expected())
        latest = load_latest(self.root)
        self.assertTrue(any(x["id"].startswith("reconcile-s3") for x in latest["decisions"]))
        self.assertTrue(verify_chain(self.root)["ok"])


if __name__ == "__main__":
    unittest.main()
