"""Run explicitly in the patched checkout. Stub only the external model/agent."""
import os
from pathlib import Path
import runpy
import sys
import tempfile
import threading
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from performance.lifecycle import LifecycleProxy
from stage_g import budget


@unittest.skipUnless(budget.BudgetProxy is LifecycleProxy, "requires lifecycle.patch")
class Wiring(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)

    def test_shared_init_failure(self):
        threads = set(threading.enumerate())
        fds = len(os.listdir("/proc/self/fd"))
        with patch.object(budget.UnifiedBudget,"_count_steps",side_effect=OSError):
            with self.assertRaises(OSError):
                budget.UnifiedBudget(self.root,max_total_tokens=100,max_steps=1)
        self.assertEqual(set(threading.enumerate()),threads)
        self.assertEqual(len(os.listdir("/proc/self/fd")),fds)

    def test_runner_start_build_execution_and_failure(self):
        found = []
        class Agent:
            def __init__(self,*args,**kw):
                self.extra_template_vars = {}
            def run(self,task):
                raise InterruptedError
        def model(**kw):
            if fail:
                raise ValueError
            return SimpleNamespace(config={})
        modules = {
            "minisweagent.agents.default":SimpleNamespace(DefaultAgent=Agent),
            "minisweagent.config":SimpleNamespace(builtin_config_dir=self.root,get_config_from_spec=lambda _:{}),
            "minisweagent.exceptions":SimpleNamespace(InterruptAgentFlow=RuntimeError,Submitted=Exception),
            "minisweagent.models.litellm_model":SimpleNamespace(LitellmModel=model),
        }
        original = LifecycleProxy.start
        def track(proxy):
            found.append(proxy)
            return original(proxy)
        task = self.root/"task"
        task.write_text("temporary")
        runner = Path(__file__).resolve().parents[1]/"miniswe_adapter/runner.py"
        with patch.dict(sys.modules,modules), patch.object(LifecycleProxy,"start",track), \
                patch.dict(os.environ,{"MINISWE_API_BASE":"http://127.0.0.1:1/v1"}):
            for fail in [True,False]:
                argv = [str(runner),str(self.root/str(fail)),str(self.root),str(task)]
                with patch.object(sys,"argv",argv),self.assertRaises(ValueError if fail else InterruptedError):
                    runpy.run_path(str(runner),run_name="__main__")
                p = found[-1]
                self.assertFalse(p.thread.is_alive())
                self.assertFalse(p.ledger._conns)
                self.assertEqual(p.server.fileno(),-1)
        self.assertEqual(len(found),2)

    def test_unresolved_hold_blocks_otherwise_passing_finish(self):
        import json
        from stage_g.org_runner import OrgRun, candidate_revision
        src = self.root/"src"
        src.mkdir()
        run = OrgRun(self.root/"runs",dict(goal="test",sourceDir=str(src)))
        left,right = run.dir/"base",run.dir/"candidate"
        left.mkdir()
        right.mkdir()
        run.state["acceptance"].append(dict(passed=True,candidateRevision=candidate_revision(right)))
        b = budget.UnifiedBudget(run.dir,max_total_tokens=50000,max_steps=5,
                                 upstream="http://127.0.0.1:1/v1")
        try:
            ok,info = b.proxy.reserve({"max_tokens":11},invocation="held")
            self.assertTrue(ok)
            state = run._finish(b,right,left,0,None)
        finally:
            b.close()
        self.assertFalse(state["passed"])
        self.assertFalse(json.loads((run.dir/"org.json").read_text())["passed"])
        self.assertIn("budget reconciliation required",state["errors"])
        self.assertEqual(state["budget"]["pendingTokens"],info["reservedTokens"])
        self.assertEqual(b.proxy.forwarded,0)
