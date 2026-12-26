#!/usr/bin/env python3
"""Run or resume upstream mini-swe-agent 3.1.0 under the thin host adapter.

Usage: runner.py <run_dir> <candidate_dir> <task_file> [--resume]
Config via env: MINISWE_E_GOAL_ID, MINISWE_D_GOAL_ID, MINISWE_D_CONFIG, MINISWE_MAX_TOKENS, MINISWE_MAX_STEPS,
MINISWE_API_BASE (default https://api.openai-next.com/v1), STAGE_E_TEST_API_KEY (host only)."""
from __future__ import annotations

import json
import os
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
os.environ.setdefault("MSWEA_SILENT_STARTUP", "1")

from minisweagent.agents.default import DefaultAgent  # noqa: E402
from minisweagent.config import builtin_config_dir, get_config_from_spec  # noqa: E402
from minisweagent.exceptions import InterruptAgentFlow  # noqa: E402
from minisweagent.models.litellm_model import LitellmModel  # noqa: E402

from miniswe_adapter.budget_proxy import PLACEHOLDER_KEY
from performance.lifecycle import LifecycleProxy as BudgetProxy, require_clear  # noqa: E402
from miniswe_adapter.host_control import GatedModel, HostControl, atomic_write_json  # noqa: E402
from miniswe_adapter.sandbox_env import BwrapCandidateEnvironment  # noqa: E402


def _redact(o):
    """Never persist credentials: drop api_key fields from serialized model config."""
    if isinstance(o, dict):
        for k in list(o):
            if k in ("api_key", "apiKey") and o[k]:
                o[k] = "<redacted>"
            else:
                _redact(o[k])
    elif isinstance(o, list):
        for v in o:
            _redact(v)


class AtomicCheckpointAgent(DefaultAgent):
    """Upstream DefaultAgent with only save() made atomic and mirrored for host resume."""

    def save(self, path, *extra):
        data = self.serialize(*extra)
        _redact(data)
        if path:
            Path(path).parent.mkdir(parents=True, exist_ok=True)
            atomic_write_json(Path(path), data)
        return data


def continue_from_checkpoint(agent: DefaultAgent, data: dict) -> dict:
    """Restore saved messages/counters and continue the upstream step loop without re-running completed steps."""
    agent.messages = list(data.get("messages") or [])
    stats = (data.get("info") or {}).get("model_stats") or {}
    agent.n_calls = int(stats.get("api_calls") or 0)
    agent.cost = float(stats.get("instance_cost") or 0.0)
    agent.extra_template_vars |= {"task": (data.get("info") or {}).get("task", "")}
    if agent.messages and agent.messages[-1].get("role") == "exit" \
            and (agent.messages[-1].get("extra") or {}).get("exit_status") == "GateStopped":
        # a host gate pause (authority/budget) is resumable once the host allows continuation again
        agent.messages.pop()
    msgs = agent.messages
    if msgs and msgs[-1].get("role") == "assistant":
        # crashed after the model reply was saved but before its actions' observations were saved
        try:
            agent.execute_actions(msgs[-1])
        except InterruptAgentFlow as e:
            agent.add_messages(*e.messages)
        finally:
            agent.save(agent.config.output_path)
    while not (agent.messages and agent.messages[-1].get("role") == "exit"):
        try:
            agent.step()
            agent.n_consecutive_format_errors = 0
        except InterruptAgentFlow as e:
            agent.add_messages(*e.messages)
        finally:
            agent.save(agent.config.output_path)
    return agent.messages[-1].get("extra", {})


def build(run_dir: Path, candidate: Path):
    control = HostControl(run_dir, e_goal_id=os.environ.get("MINISWE_E_GOAL_ID", "miniswe-" + run_dir.name),
                          d_goal_id=os.environ.get("MINISWE_D_GOAL_ID") or None,
                          d_config=os.environ.get("MINISWE_D_CONFIG") or None,
                          max_total_tokens=int(os.environ.get("MINISWE_MAX_TOKENS", "300000")),
                          max_steps=int(os.environ.get("MINISWE_MAX_STEPS", "18")),
                          pause_after_calls=int(os.environ.get("MINISWE_PAUSE_AFTER_CALLS", "0") or 0))
    control.state["requireKnownCost"] = os.environ.get("MINISWE_REQUIRE_KNOWN_COST") == "1" or bool(os.environ.get("MINISWE_COST_CAP_USD"))
    control.state["costCapUsd"] = float(os.environ["MINISWE_COST_CAP_USD"]) if os.environ.get("MINISWE_COST_CAP_USD") else None
    control.save_state()
    cfg = get_config_from_spec(builtin_config_dir / "mini.yaml")
    upstream = os.environ.get("MINISWE_API_BASE", "https://api.openai-next.com/v1")
    key_env = os.environ.get("MINISWE_KEY_ENV", "STAGE_E_TEST_API_KEY")
    cost_cap = os.environ.get("MINISWE_COST_CAP_USD")
    proxy = BudgetProxy(control, upstream, lambda: os.environ.get(key_env, ""),
                        cost_cap_usd=float(cost_cap) if cost_cap else None,
                        require_known_cost=os.environ.get("MINISWE_REQUIRE_KNOWN_COST") == "1").start()
    try:
        control.proxy = proxy
        # mini-swe-agent / litellm only receive a non-secret placeholder; the proxy injects the real key in memory.
        inner = LitellmModel(model_name="openai/deepseek-v4.1-flash-1214", cost_tracking="ignore_errors",
                             context_window=128000,
                             model_kwargs={"api_base": proxy.base_url, "api_key": PLACEHOLDER_KEY,
                                           "max_tokens": 8192, "drop_params": False,
                                           "extra_headers": {"User-Agent": "curl/8.5.0"},
                                           "extra_body": {"thinking": {"type": "disabled"}}})
        model = GatedModel(inner, control)
        env = BwrapCandidateEnvironment(candidate, gate=control.gate, on_action=control.record_action)
        agent_cfg = dict(cfg.get("agent", {}))
        agent_cfg.update(step_limit=0, cost_limit=0, mode="yolo", output_path=run_dir / "trajectory.json")
        agent = AtomicCheckpointAgent(model, env, **agent_cfg)
        return control, agent
    except BaseException:
        proxy.stop()
        raise


def main() -> None:
    run_dir, candidate, task_file = Path(sys.argv[1]).resolve(), Path(sys.argv[2]).resolve(), Path(sys.argv[3])
    resume = "--resume" in sys.argv[4:]
    pause_after = int(os.environ.get("MINISWE_PAUSE_AFTER_CALLS", "0") or 0)
    run_dir.mkdir(parents=True, exist_ok=True)
    control, agent = build(run_dir, candidate)
    try:
        task = task_file.read_text(encoding="utf-8")
        control.state["sessions"].append({"pid": os.getpid(), "resume": resume, "at": int(time.time())})
        control.save_state()
        t0 = time.monotonic()
        traj = run_dir / "trajectory.json"
        if resume and traj.exists():
            result = continue_from_checkpoint(agent, json.loads(traj.read_text(encoding="utf-8")))
        else:
            agent.extra_template_vars |= {}
            result = agent.run(task)
    finally:
        control.proxy.stop()
    require_clear(control.proxy)
    info = {"pid": os.getpid(), "resume": resume, "exitStatus": result.get("exit_status"),
            "wallSec": round(time.monotonic() - t0, 1), "usage": control.usage(),
            "sandboxActions": control.state["sandboxActions"], "stops": control.state["stops"]}
    atomic_write_json(run_dir / f"session-{os.getpid()}.json", info)
    print(json.dumps(info, ensure_ascii=False))


if __name__ == "__main__":
    main()
