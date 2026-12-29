"""Stage G organization runner: plan -> admit -> real seats -> handoff -> acceptance -> review -> reorganize.

Reuses genorg (ownership, handoff, lifecycle), miniswe_adapter (mini-swe-agent in bwrap, budget proxy and
ledger) and host_acceptance (deterministic acceptance bound to candidateRevision). One unified budget.
"""
from __future__ import annotations

import json
import os
import shutil
import sys
import time
import uuid
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1]
REPO = BACKEND.parent
if str(BACKEND) not in sys.path:
    sys.path.insert(0, str(BACKEND))

from miniswe_adapter.host_acceptance import accept  # noqa: E402
from stage_e.evidence_progress import candidate_revision  # noqa: E402

from .scan import CandidateScans
from .artifacts import ArtifactStore, diff_trees, tree_hashes  # noqa: E402
from .budget import UnifiedBudget  # noqa: E402
from .org_planner import OrgPlanner, extract_json, topo_order  # noqa: E402
from .registry import build_registry, model_family, review_independence  # noqa: E402
from .seat_exec import run_seat  # noqa: E402
from .codex_exec import run_codex_seat  # noqa: E402

AUTHORITY = ["bing.1", "gong.1", "xing.1", "menxia.1"]
IGNORE = shutil.ignore_patterns(".git", "__pycache__", "target", "node_modules")


def _write(path: Path, data) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1, default=str), encoding="utf-8")
    os.replace(tmp, path)


def project_context(src: Path) -> str:
    names = []
    for p in sorted(Path(src).rglob("*")):
        rel = p.relative_to(src)
        if any(x in (".git", "__pycache__", "node_modules", "target") for x in rel.parts):
            continue
        if p.is_file():
            names.append(rel.as_posix())
        if len(names) >= 600:
            break
    hints = [n for n in names if "snapshot_loop" in n or "log_bound" in n or "context_guard" in n]
    return "Repository files (partial listing):\n" + "\n".join(names) + \
        "\nFiles likely relevant by name:\n" + "\n".join(hints)


class OrgRun:
    def __init__(self, root: Path, spec: dict, *, seat_runner=run_seat, registry: dict | None = None):
        self.root = Path(root)
        self.spec = spec
        self.org_id = spec.get("orgId") or ("org-" + uuid.uuid4().hex[:10])
        self.dir = self.root / self.org_id
        self.dir.mkdir(parents=True, exist_ok=True)
        self.seat_runner = seat_runner
        self.registry = registry
        self.state = {"contract": "stage-g.org-run/1", "orgId": self.org_id, "arm": spec.get("arm", "genorg"),
                      "goal": spec["goal"], "status": "created", "createdAt": int(time.time()),
                      "plans": [], "seats": [], "handoffs": [], "reorganizations": [], "reviews": [],
                      "acceptance": [], "genorg": [], "errors": []}
        self.store = ArtifactStore(self.dir)
        self.used_ids: set[str] = set()
        self.state["reviewRequired"] = self.review_required = bool(spec.get("reviewRequired", False))
        self.current_review = None

    def save(self) -> None:
        self.state["updatedAt"] = int(time.time())
        _write(self.dir / "org.json", self.state)

    def _genorg(self):
        from genorg.organization import GenerativeOrganization
        g = GenerativeOrganization(self.dir / "genorg-state")
        g.configure(resources=[{"id": "miniswe-bwrap", "kind": "local-process", "sourceId": "local",
                                "paid": False, "capabilities": ["python", "files", "review"], "memoryMb": 200}])
        g.set_workspace_root(self.dir)
        g.open_goal(self.org_id[:60], 1, {"authoritySeats": AUTHORITY,
                                          "allowedActions": ["implement", "research", "build", "verify", "review"],
                                          "writeScopes": ["candidate", "seats"], "forbiddenPaths": ["candidate/.git"]})
        return g

    def _admit_genorg(self, g, seats: list[dict], gen: int) -> dict:
        stations = [{"key": s["seat_id"], "authoritySeat": "bing.1", "actions": ["implement"],
                     "owns": [f"seats/{s['seat_id']}"], "responsibility": s["responsibility"][:300]} for s in seats]
        for s in seats:
            (self.dir / "seats" / s["seat_id"]).mkdir(parents=True, exist_ok=True)
        res = g.apply_proposal(self.org_id[:60], {"proposalId": f"p-{gen}", "stations": stations}, proposer="model")
        self.state["genorg"].append({"proposal": f"p-{gen}", "result": res})
        return res

    def _seat_task(self, seat: dict, plan: dict, incoming: list[dict]) -> str:
        parts = [self.spec["goal"], "",
                 f"You are seat '{seat['seat_id']}' with role '{seat['role']}'.",
                 "Responsibility: " + seat["responsibility"],
                 "Focus strictly on your assigned responsibility; leave other seat work to them.",
                 "Handoff contract: " + (seat.get("handoff_contract") or "(none stated)"),
                 "Organization mode chosen by the planner: " + str(plan.get("mode")),
                 "Work only inside the current directory (an isolated candidate copy). No network.",
                 "This candidate copy has no .git directory. Do not run git commands.",
                 "Implement your assigned responsibility promptly; do not spend the seat budget on broad exploration.",
                 "Keep changes minimal and respect repository size gates (new files <= 400 lines)."]
        if incoming:
            parts += ["", "Handoff from previous seats (shared artifacts with SHA-256):"]
            parts += [json.dumps(h, ensure_ascii=False)[:3000] for h in incoming[-6:]]
        if self.state["reorganizations"]:
            parts += ["", "This is a reorganized attempt. Failure evidence from earlier attempts:",
                      json.dumps(self.state["reorganizations"][-1].get("failureEvidence"), ensure_ascii=False,
                                 default=str)[:3000],
                      "Valid artifacts already produced are preserved in the candidate; do not undo them."]
        parts += ["", "When done, submit with COMPLETE_TASK_AND_SUBMIT_FINAL_OUTPUT and summarize changes."]
        return "\n".join(parts)

    def _run_plan(self, g, plan: dict, gen: int, budget: UnifiedBudget, candidate: Path) -> dict:
        admitted = self._admit_genorg(g, plan["seats"], gen)
        accepted = isinstance(admitted, dict) and admitted.get("ok") is True
        ids = admitted.get("stations") if accepted else {}
        ids = ids if isinstance(ids, dict) else {}
        stations = [ids.get(s["seat_id"]) for s in plan["seats"]]
        mapped = (bool(stations) and all(isinstance(x, str) and x.strip() for x in stations)
                  and len(set(stations)) == len(stations))
        completed: set[str] = set()
        incoming: list[dict] = []
        results = []
        reserve = int(self.review_required or bool(plan.get("reviewer")))
        scans = CandidateScans(candidate, controlled=self.spec.get("controlledLocalScans") is True)
        ordered = topo_order(plan["seats"])
        for idx, seat in enumerate(ordered):
            sid = seat["seat_id"]
            self.used_ids.add(sid)
            rec = {"seatId": sid, "generation": gen, "role": seat["role"], "responsibility": seat["responsibility"],
                   "model": seat["model"], "modelFamily": seat["model_family"], "dependsOn": seat["depends_on"],
                   "budgetShare": seat["budget_share"], "genorgStation": ids.get(sid)}
            reason = None
            if not accepted:
                reason = "proposal_rejected"
            elif not mapped:
                reason = "invalid_station_mapping"
            elif not completed.issuperset(seat["depends_on"]):
                reason = "unmet_dependencies"
            elif budget.remaining_steps() - reserve <= 0:
                reason = "step_budget_exhausted_or_reserved_for_review"
            else:
                activation = rec["activation"] = g.activate(ids[sid])
                if not (isinstance(activation, dict) and activation.get("ok") is True
                        and activation.get("state") == "active" and activation.get("station") == ids[sid]):
                    reason = "station_not_active"
            self.state["seats"].append(rec)
            results.append(rec)
            if reason:
                rec.update(status="skipped", reason=reason)
                continue
            before = scans.snapshot()
            left_seats = len(ordered) - idx - 1
            avail_steps = max(1, budget.remaining_steps() - reserve - left_seats)
            steps = max(2, min(avail_steps, max(2, round(budget.max_steps * seat["budget_share"])))) if len(ordered) > 1 else avail_steps
            share = seat.get("token_share") or budget.max_total_tokens
            runner = self.seat_runner
            if runner is run_seat and seat.get("executor") == "codex-cli":
                runner = run_codex_seat
            rec["executor"] = "codex-cli" if runner is run_codex_seat else (
                "mini-swe-agent" if runner is run_seat else "test-double")
            seat_cap = max(1, min(int(share), budget.remaining_tokens())) if len(ordered) > 1 else budget.remaining_tokens()
            budget.set_seat_cap(seat_cap)
            try:
                out = runner(self.dir / "seat-runs" / f"{gen}-{sid}", candidate,
                             self._seat_task(seat, plan, incoming), model=seat["model"],
                             shared_proxy_base=budget.base_url, max_steps=steps,
                             max_tokens=seat_cap)
            finally:
                budget.clear_seat_cap()
            changes = diff_trees(before, scans.snapshot())
            calls = budget.record_seat_calls(sid, "worker", self.dir / "seat-runs" / f"{gen}-{sid}", seat["model"])
            arts = self.store.capture_changes(candidate, changes, seat_id=sid,
                                              provenance={"generation": gen, "exitStatus": out.get("exitStatus")})
            failed = out.get("returncode") not in (0,) or bool(out.get("timedOut")) or bool(out.get("stalled"))
            rec.update(status="stalled" if out.get("stalled") else ("failed" if failed else "ended"), exitStatus=out.get("exitStatus"), stalled=bool(out.get("stalled")),
                       returncode=out.get("returncode"), timedOut=out.get("timedOut"), wallSec=out.get("wallSec"),
                       modelCalls=len([c for c in calls if c.get("forwarded")]),
                       tokens=sum(c["totalTokens"] for c in calls if isinstance(c.get("totalTokens"), int)),
                       changes=changes, artifacts=[a["sha256"] for a in arts],
                       stderrTail=(out.get("stderrTail") if failed else None))
            end = rec["genorgEnd"] = (g.fail(ids[sid], f"executor rc={out.get('returncode')}") if failed
                                      else g.complete(ids[sid], str(out.get("exitStatus"))))
            if not failed and isinstance(end, dict) and end.get("ok") is True and end.get("state") == "done" \
                    and end.get("station") == ids[sid]:
                completed.add(sid)
            elif not failed:
                rec.update(status="failed", reason="completion_rejected")
            if sid not in completed:
                self.save()
                continue
            handoff = {"generation": gen, "fromSeat": sid, "executor": rec["executor"], "model": seat["model"],
                       "exitStatus": out.get("exitStatus"), "changes": changes,
                       "summary": (out.get("summary") or "")[:1200],
                       "artifacts": [{"name": a["name"], "sha256": a["sha256"]} for a in arts],
                       "handoffContract": seat.get("handoff_contract")}
            self.store.put_bytes(f"handoff-{gen}-{sid}.json", json.dumps(handoff, ensure_ascii=False, indent=1).encode(),
                                 seat_id=sid, kind="handoff", provenance={"generation": gen})
            incoming.append(handoff)
            self.state["handoffs"].append(handoff)
            self.save()
        if scans.controlled: scans.verify()
        return {"seats": results, "genorgAdmitted": accepted and mapped, "genorgResult": admitted}

    def _acceptance(self, candidate: Path, base: Path) -> dict:
        res = accept(base, candidate, self.spec.get("acceptanceChecks") or [], REPO / "docs" / "size-ratchet.json")
        self.state["acceptance"].append(res)
        self.store.put_bytes(f"acceptance-{len(self.state['acceptance'])}.json",
                             json.dumps(res, ensure_ascii=False, indent=1).encode(), seat_id="host",
                             kind="host_acceptance", provenance={"candidateRevision": res.get("candidateRevision")})
        return res

    def _cross_family_reviewer(self, plan: dict) -> dict | None:
        """Prefer a verified cross-family alternative when the planner did not choose one."""
        workers = list(dict.fromkeys(s["model"] for s in self.state["seats"] + plan["seats"]))
        reviewer = plan.get("reviewer")
        if reviewer and review_independence(workers, reviewer["model"]) == "cross_family":
            return reviewer | {"selectedBy": "planner"}
        wf = {model_family(w) for w in workers}
        verified = [m for m in (self.registry or {}).get("models", []) if m.get("status") == "available"
                    and m.get("model_family") not in wf and m.get("model_family") != "unknown"]
        if verified:
            pick = sorted(verified, key=lambda m: m["id"])[0]
            return {"model": pick["id"], "model_family": pick["model_family"], "selectedBy": "host_cross_family_policy",
                    "plannerReviewer": (reviewer or {}).get("model")}
        return (reviewer | {"selectedBy": "planner"}) if reviewer else None

    def _review(self, plan: dict, budget: UnifiedBudget, candidate: Path, base: Path, acc: dict) -> dict | None:
        reviewer = self._cross_family_reviewer(plan)
        if not reviewer:
            return None
        workers = list(dict.fromkeys(s["model"] for s in self.state["seats"] + plan["seats"]))
        if self.review_required and (review_independence(workers, reviewer["model"]) != "cross_family"
                                     or acc.get("candidateRevision") != candidate_revision(candidate)):
            return None
        from .scan import review_material
        changes, diffs = review_material(base, candidate, self.review_required)
        if diffs is None:
            return None
        prompt = {"goal": self.spec["goal"], "changes": changes, "candidateRevision": acc["candidateRevision"],
                  "hostAcceptance": {"passed": acc.get("passed"), "functional": acc.get("functional"),
                                     "gatePassed": (acc.get("sizeAndSafetyGate") or {}).get("passed")},
                  "changedFileContents": diffs,
                  "instruction": "Independently review whether the candidate satisfies the goal. Return JSON "
                                 "{\"verdict\": \"pass\"|\"fail\", \"reasons\": [..]}."}
        res = budget.chat("reviewer", reviewer["model"], [
            {"role": "system", "content": "You are an independent reviewer. Judge only from evidence."},
            {"role": "user", "content": json.dumps(prompt, ensure_ascii=False)}], max_tokens=1500)
        try:
            verdict = (json.loads if self.review_required else extract_json)(res.get("content")) if res.get("ok") else None
        except (ValueError, TypeError):
            verdict = None
        rec = {"reviewerModel": reviewer["model"], "reviewerSelectedBy": reviewer.get("selectedBy"),
               "plannerReviewer": reviewer.get("plannerReviewer"), "workerModels": workers,
               "independence": review_independence(workers, reviewer["model"]),
               "ok": res.get("ok"), "error": res.get("error"), "verdict": verdict,
               "responseModel": res.get("responseModel"), "receipt": res.get("receipt"),
               "candidateRevision": acc.get("candidateRevision"),
               "note": "independent review required" if self.review_required else "advisory review"}
        self.state["reviews"].append(rec)
        return rec

    def execute(self) -> dict:
        t0 = time.monotonic()
        spec = self.spec
        src = Path(spec["sourceDir"]).resolve()
        base, candidate = self.dir / "base", self.dir / "candidate"
        for d in (base, candidate):
            if d.exists():
                shutil.rmtree(d)
        shutil.copytree(src, base, ignore=IGNORE, symlinks=False)
        shutil.copytree(src, candidate, ignore=IGNORE, symlinks=False)
        budget = UnifiedBudget(self.dir, max_total_tokens=int(spec.get("maxTotalTokens", 250000)),
                               max_steps=int(spec.get("maxSteps", 16)),
                               upstream=spec.get("upstream") or "https://api.openai-next.com/v1")
        g = None
        try:
            registry = self.registry or build_registry(live_probe=True)
            self.registry = registry
            self.state["registrySummary"] = {"models": len(registry.get("models", [])),
                                             "families": registry.get("modelFamiliesObserved"),
                                             "gaps": registry.get("missing_gaps")}
            planner = OrgPlanner(budget, registry, spec.get("plannerModel", "deepseek-v4.1-flash-1214"))
            g = self._genorg()
            arm = spec.get("arm", "genorg")
            if arm == "solo":
                model = spec.get("soloModel", "deepseek-v4.1-flash-1214")
                plan = {"mode": "solo", "rationale": "benchmark arm B: single strong agent, no planner call",
                        "seats": [{"seat_id": "solo", "role": "single strong agent", "responsibility": spec["goal"],
                                   "model": model, "model_family": model_family(model),
                                   "workspace_scope": ["candidate"], "depends_on": [], "handoff_contract": "",
                                   "budget_share": 1.0, "token_share": budget.max_total_tokens}],
                        "reviewer": None}
                self.state["plans"].append({"generation": 0, "source": "fixed_benchmark_arm", "plan": plan})
            else:
                planned = planner.plan(spec["goal"], project_context(src),
                                       {"maxTotalTokens": budget.max_total_tokens, "maxSteps": budget.max_steps})
                self.state["plans"].append({"generation": 0, "source": "model", **planned})
                self.save()
                if not planned["admission"]["ok"]:
                    self.state["status"] = "plan_rejected"
                    self.state["errors"].append({"planErrors": planned["admission"]["errors"],
                                                 "plannerError": planned.get("error")})
                    plan = None
                else:
                    plan = planned["admission"]["plan"]
            gen = 0
            while plan is not None:
                self.current_review = None
                run = self._run_plan(g, plan, gen, budget, candidate)
                if not run["genorgAdmitted"] or any(s["status"] != "ended" for s in run["seats"]):
                    self.state["status"] = "execution_blocked"
                    break
                acc = self._acceptance(candidate, base)
                review = self.current_review = self._review(plan, budget, candidate, base, acc) if arm != "solo" else None
                self.save()
                if acc.get("passed") or arm == "solo" or gen >= int(spec.get("maxReorganizations", 1)) \
                        or budget.remaining_steps() <= 1:
                    break
                evidence = {"acceptancePassed": acc.get("passed"),
                            "functional": [{"id": f.get("id"), "passed": f.get("passed"),
                                            "outputTail": (f.get("outputTail") or "")[-600:]}
                                           for f in acc.get("functional", [])],
                            "gate": acc.get("sizeAndSafetyGate"),
                            "seats": [{k: s.get(k) for k in ("seatId", "status", "exitStatus", "returncode", "changes")}
                                      for s in run["seats"]],
                            "review": (review or {}).get("verdict")}
                preserved = [{"name": a["name"], "sha256": a["sha256"], "producerSeat": a["producerSeat"]}
                             for a in self.store.list() if a.get("kind") == "candidate_change"]
                re = planner.reorganize(spec["goal"], plan, preserved, evidence,
                                        {"remainingTokens": budget.remaining_tokens(),
                                         "remainingSteps": budget.remaining_steps()})
                entry = {"afterGeneration": gen, "preservedValidArtifacts": preserved, "failureEvidence": evidence,
                         "decision": re["decision"], "admission": re["admission"], "error": re.get("error")}
                self.state["reorganizations"].append(entry)
                self.save()
                if not re["admission"]["ok"]:
                    break
                new_plan = re["admission"]["plan"]
                clash = [s["seat_id"] for s in new_plan["seats"] if s["seat_id"] in self.used_ids]
                if clash:
                    entry["admission"] = {"ok": False, "errors": [f"reused_seat_ids:{clash}"]}
                    break
                plan = new_plan
                gen += 1
        except Exception as e:  # noqa: BLE001
            self.state["status"] = "error"
            self.state["errors"].append(type(e).__name__ + ": " + str(e)[:500])
        except BaseException:
            budget.close()
            raise
        # Do not retry finalization through the execution error handler.
        return self._finish(budget, candidate, base, t0, g)

    def _finish(self, budget, candidate, base, t0, g) -> dict:
        acc = self.state["acceptance"][-1] if self.state["acceptance"] else None
        from performance.lifecycle import DrainError
        try:
            budget.close()
            summary = budget.summary()
            try:
                budget.verify_closed(summary)
            except DrainError:
                if self.state["status"] in ("created", "running"):
                    self.state["status"] = "error"
                self.state["errors"].append("budget reconciliation required")
            self.state["budget"] = summary
        except Exception:
            # No trustworthy summary. Preserve the original failure and ledger for recovery.
            self.state.pop("budget", None)
            self.state.update(status="error", passed=False)
            self.state["errors"].append("budget reconciliation required")
            self.save()
            raise
        try:
            self.state["artifacts"] = self.store.list()
            self.state["artifactIntegrity"] = self.store.verify()
        except (OSError, ValueError) as exc:
            self.state["artifactIntegrity"] = {"ok": False, "error": type(exc).__name__}
        self.state["finalChanges"] = diff_trees(tree_hashes(base), tree_hashes(candidate))
        revision = self.state["candidateRevision"] = candidate_revision(candidate)
        review = self.current_review or {}
        receipt, verdict = review.get("receipt"), review.get("verdict")
        reviewed = (review.get("ok") is True and review.get("candidateRevision") == revision
                    and review.get("independence") == "cross_family"
                    and isinstance(verdict, dict) and verdict.get("verdict") == "pass"
                    and isinstance(receipt, dict) and receipt.get("role") == "reviewer"
                    and receipt.get("forwarded") is True and receipt.get("httpStatus") == 200
                    and receipt.get("model") == review.get("reviewerModel")
                    and model_family(review.get("responseModel") or "") == model_family(review["reviewerModel"]))
        self.state["reviewPassed"] = reviewed
        self.state["passed"] = bool(self.state["status"] in ("created", "running") and acc and acc.get("passed") is True
                                    and acc.get("candidateRevision") == revision
                                    and self.state["artifactIntegrity"].get("ok") is True
                                    and (not self.review_required or reviewed))
        if self.state["status"] in ("created", "running"):
            self.state["status"] = "accepted" if self.state["passed"] else "not_accepted"
        self.state["wallSec"] = round(time.monotonic() - t0, 1)
        if g is not None:
            try:
                self.state["genorgSnapshot"] = g.snapshot(self.org_id[:60])
            except Exception as e:  # noqa: BLE001
                self.state["genorgSnapshot"] = {"error": type(e).__name__}
        self.save()
        return self.state


def run_org(root: Path, spec: dict, **kw) -> dict:
    return OrgRun(root, spec, **kw).execute()
